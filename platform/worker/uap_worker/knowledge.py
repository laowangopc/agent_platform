"""PostgreSQL/pgvector retrieval and immutable S3 source evidence; no synthetic embeddings."""
from __future__ import annotations

import asyncio
import json
import math
import os
import re
import weakref
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import httpx
import psycopg
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row

from . import state_db
from .authorization import reauthorize
from .common import WorkerError, canonical, digest, redact
from .documents import MAX_BYTES, extract


def configuration() -> dict:
    keys = ('UAP_KNOWLEDGE_DSN', 'UAP_EMBEDDING_BASE_URL', 'UAP_EMBEDDING_MODEL', 'UAP_S3_BUCKET', 'UAP_S3_ACCESS_KEY', 'UAP_S3_SECRET_KEY')
    if not all(os.getenv(k) for k in keys):
        raise WorkerError('KNOWLEDGE_NOT_CONFIGURED', 'Knowledge ingestion requires PostgreSQL/pgvector, an embedding gateway, and S3 credentials; no local or synthetic fallback', 503)
    return {k: os.environ[k] for k in keys}


def identifier(value: str, label: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}', value):
        raise WorkerError('KNOWLEDGE_ID_INVALID', f'{label} must be a stable ASCII identifier', 422)
    return value


async def embed(texts: list[str]) -> tuple[list[list[float]], str]:
    base, model = os.getenv('UAP_EMBEDDING_BASE_URL', '').rstrip('/'), os.getenv('UAP_EMBEDDING_MODEL', '')
    if not base.startswith(('http://', 'https://')) or not model:
        raise WorkerError('EMBEDDING_NOT_CONFIGURED', 'A real OpenAI-compatible embedding gateway and model are required', 503)
    headers = {}
    if os.getenv('UAP_EMBEDDING_API_KEY'):
        headers['Authorization'] = f"Bearer {os.environ['UAP_EMBEDDING_API_KEY']}"
    vectors = []
    async with httpx.AsyncClient(timeout=60, trust_env=False, follow_redirects=False) as client:
        for offset in range(0, len(texts), 32):
            batch = texts[offset:offset + 32]
            payload = {'model': model, 'input': batch, 'encoding_format': 'float'}
            configured_dimension = os.getenv('UAP_EMBEDDING_DIMENSIONS')
            if configured_dimension:
                payload['dimensions'] = int(configured_dimension)
            try:
                response = await client.post(f'{base}/embeddings', json=payload, headers=headers)
                response.raise_for_status()
                raw = response.json()
                entries = sorted(raw['data'], key=lambda x: x['index'])
                if [x['index'] for x in entries] != list(range(len(batch))):
                    raise ValueError('invalid embedding indexes')
                for item in entries:
                    vector = item['embedding']
                    if not isinstance(vector, list) or not 1 <= len(vector) <= 16000 or any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) for x in vector) or not any(x != 0 for x in vector):
                        raise ValueError('invalid embedding vector')
                    if vectors and len(vectors[0]) != len(vector):
                        raise ValueError('embedding dimension changed')
                    if configured_dimension and len(vector) != int(configured_dimension):
                        raise ValueError('embedding dimension mismatch')
                    vectors.append(vector)
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                raise WorkerError('EMBEDDING_FAILED', 'Embedding gateway failed or returned invalid vectors; no hash/random embedding fallback', 502) from exc
    return vectors, model


_initialized: weakref.WeakSet = weakref.WeakSet()  # pools whose tables have been created in a committed transaction


@asynccontextmanager
async def database():
    """One transaction on a pooled knowledge-database connection (commit on success, rollback on error).

    The pool (UAP_KNOWLEDGE_DB_POOL_SIZE, default 4, per process) replaces a new connection per request; the tables are
    created once per pool instead of on every request. Failing to get a connection is KNOWLEDGE_DATABASE_UNAVAILABLE.
    """
    config = configuration()
    conninfo = make_conninfo(config['UAP_KNOWLEDGE_DSN'], password=os.getenv('UAP_KNOWLEDGE_DB_PASSWORD') or None, connect_timeout=5)
    acquired = False
    try:
        pool = await state_db.async_pool('uap-knowledge', conninfo, state_db.pool_size('UAP_KNOWLEDGE_DB_POOL_SIZE', 4), row_factory=dict_row)
        async with pool.connection() as db:
            acquired = True
            fresh = pool not in _initialized
            if fresh:
                await initialize(db)
            yield db
        if fresh:
            _initialized.add(pool)
    except psycopg.Error as exc:
        if acquired:
            raise
        raise WorkerError('KNOWLEDGE_DATABASE_UNAVAILABLE', 'Knowledge database is unavailable', 503) from exc


async def initialize(db) -> None:
    # Extension creation is deployment-owned; the application role needs no superuser privileges.
    await db.execute("CREATE TABLE IF NOT EXISTS uap_knowledge_documents (tenant_id TEXT NOT NULL,dataset_id TEXT NOT NULL,document_id TEXT NOT NULL,source_digest TEXT NOT NULL,name TEXT NOT NULL,metadata JSONB NOT NULL,allowed_subjects TEXT[] NOT NULL,embedding_model TEXT NOT NULL,embedding_dimensions INT NOT NULL,original_key TEXT NOT NULL,evidence_key TEXT NOT NULL,created_at TIMESTAMPTZ NOT NULL,owner_subject TEXT NOT NULL, PRIMARY KEY(tenant_id,dataset_id,document_id))")
    await db.execute("ALTER TABLE uap_knowledge_documents ADD COLUMN IF NOT EXISTS owner_subject TEXT NOT NULL DEFAULT ''")
    await db.execute("CREATE TABLE IF NOT EXISTS uap_knowledge_chunks (tenant_id TEXT NOT NULL,dataset_id TEXT NOT NULL,document_id TEXT NOT NULL,chunk_id TEXT NOT NULL,chunk_index INT NOT NULL,text TEXT NOT NULL,start_offset INT NOT NULL,end_offset INT NOT NULL,embedding vector NOT NULL,embedding_model TEXT NOT NULL,embedding_dimensions INT NOT NULL, PRIMARY KEY(tenant_id,dataset_id,document_id,chunk_id), FOREIGN KEY(tenant_id,dataset_id,document_id) REFERENCES uap_knowledge_documents(tenant_id,dataset_id,document_id) ON DELETE CASCADE)")
    await db.execute('CREATE INDEX IF NOT EXISTS uap_knowledge_acl_lookup ON uap_knowledge_documents(tenant_id,dataset_id)')


def chunks(text: str) -> list[dict]:
    if not text.strip() or len(text.encode('utf-8')) > 4_000_000:
        raise WorkerError('KNOWLEDGE_TEXT_INVALID', 'Knowledge text must be nonempty and at most 4 MB', 413)
    output, position = [], 0
    while position < len(text):
        end = min(position + 1600, len(text))
        if end < len(text):
            boundary = max(text.rfind('\n', position + 800, end), text.rfind('。', position + 800, end))
            if boundary > position:
                end = boundary + 1
        value = text[position:end]
        if value.strip():
            output.append({'text': value, 'start': position, 'end': end})
        if len(output) > 3000:
            raise WorkerError('KNOWLEDGE_CHUNK_LIMIT', 'Document exceeds 3000 chunks', 413)
        if end == len(text):
            break
        position = max(position + 1, end - 160)
    return output


def object_store_ca():
    """A customer's private CA for external S3 (compose.external-s3.yaml); an empty or missing file means the default trust."""
    path = os.getenv('UAP_S3_CA_FILE', '')
    return path if path and os.path.isfile(path) and os.path.getsize(path) > 0 else None


def object_store():
    import boto3
    from botocore.config import Config
    configuration()
    return boto3.client('s3', endpoint_url=os.getenv('UAP_S3_ENDPOINT') or None, verify=object_store_ca(), aws_access_key_id=os.environ['UAP_S3_ACCESS_KEY'], aws_secret_access_key=os.environ['UAP_S3_SECRET_KEY'], region_name=os.getenv('UAP_S3_REGION', 'us-east-1'), config=Config(connect_timeout=5, read_timeout=30, retries={'max_attempts': 2}, s3={'addressing_style': 'path'}))


async def ingest(body: dict, original: bytes | None = None, extracted: dict | None = None) -> dict:
    context = body.get('context', {})
    authorization = await reauthorize(context)
    configuration()
    dataset = identifier(body.get('datasetId'), 'datasetId')
    document = identifier(body.get('documentId'), 'documentId')
    text = (extracted or {}).get('text', body.get('text', ''))
    source = original if original is not None else text.encode('utf-8')
    source_hash = digest(source)
    split = chunks(text)
    acl = body.get('allowedSubjects')
    if acl is None:
        acl = [context['subject']]
    if not isinstance(acl, list) or not acl or any(not isinstance(x, str) or not x or len(x) > 256 for x in acl):
        raise WorkerError('KNOWLEDGE_ACL_INVALID', 'Explicit nonempty subject ACL is required', 422)
    if '*' in acl and 'ADMIN' not in context.get('roles', []):
        raise WorkerError('KNOWLEDGE_ACL_DENIED', 'Only an administrator can publish tenant-wide knowledge', 403)
    if any(x != context['subject'] for x in acl) and 'ADMIN' not in context.get('roles', []):
        raise WorkerError('KNOWLEDGE_ACL_DENIED', 'Only an administrator can grant other subjects knowledge access', 403)
    vectors, model = await embed([x['text'] for x in split])
    await reauthorize(context)
    prefix = f"knowledge/{digest(context['tenantId'])}/{dataset}/{document}/{source_hash}"
    original_key, evidence_key = f'{prefix}/original', f'{prefix}/evidence.json'
    created_at = datetime.now(timezone.utc)
    metadata = redact(body.get('metadata', {}))
    if len(canonical(metadata)) > 32000:
        raise WorkerError('KNOWLEDGE_METADATA_LIMIT', 'Metadata exceeds 32 KB', 413)
    evidence = {'tenantId': context['tenantId'], 'datasetId': dataset, 'documentId': document, 'sourceDigest': source_hash, 'sourceName': str(body.get('name', document))[:512], 'createdAt': created_at.isoformat(), 'embeddingModel': model, 'embeddingDimensions': len(vectors[0]), 'chunkCount': len(split), 'extraction': (extracted or {}).get('metadata', {'format': 'text'}), 'warnings': (extracted or {}).get('warnings', []), 'policyRevision': authorization.get('policyRevision')}
    try:
        store = object_store()
        await asyncio.to_thread(store.put_object, Bucket=os.environ['UAP_S3_BUCKET'], Key=original_key, Body=source, Metadata={'sha256': source_hash}, ContentType='application/octet-stream')
        await asyncio.to_thread(store.put_object, Bucket=os.environ['UAP_S3_BUCKET'], Key=evidence_key, Body=canonical(evidence).encode('utf-8'), ContentType='application/json')
    except Exception as exc:
        raise WorkerError('KNOWLEDGE_STORAGE_FAILED', 'Original/evidence storage failed; no indexed document was committed', 503) from exc
    try:
        async with database() as db:
            lock_key = int(digest([context['tenantId'], dataset, document])[:16], 16) - 2**63
            await db.execute('SELECT pg_advisory_xact_lock(%s)', (lock_key,))
            prior = await (await db.execute('SELECT owner_subject,source_digest FROM uap_knowledge_documents WHERE tenant_id=%s AND dataset_id=%s AND document_id=%s FOR UPDATE', (context['tenantId'], dataset, document))).fetchone()
            if prior and 'ADMIN' not in context.get('roles', []) and context['subject'] != prior['owner_subject']:
                raise WorkerError('KNOWLEDGE_DOCUMENT_DENIED', 'Existing document is not writable by this subject', 403)
            await db.execute('INSERT INTO uap_knowledge_documents (tenant_id,dataset_id,document_id,source_digest,name,metadata,allowed_subjects,embedding_model,embedding_dimensions,original_key,evidence_key,created_at,owner_subject) VALUES(%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(tenant_id,dataset_id,document_id) DO UPDATE SET source_digest=EXCLUDED.source_digest,name=EXCLUDED.name,metadata=EXCLUDED.metadata,allowed_subjects=EXCLUDED.allowed_subjects,embedding_model=EXCLUDED.embedding_model,embedding_dimensions=EXCLUDED.embedding_dimensions,original_key=EXCLUDED.original_key,evidence_key=EXCLUDED.evidence_key,created_at=EXCLUDED.created_at', (context['tenantId'], dataset, document, source_hash, evidence['sourceName'], canonical(metadata), acl, model, len(vectors[0]), original_key, evidence_key, created_at, context['subject']))
            await db.execute('DELETE FROM uap_knowledge_chunks WHERE tenant_id=%s AND dataset_id=%s AND document_id=%s', (context['tenantId'], dataset, document))
            for index, (chunk, vector) in enumerate(zip(split, vectors)):
                chunk_id = digest([source_hash, index, chunk['text']])
                await db.execute('INSERT INTO uap_knowledge_chunks VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s::vector,%s,%s)', (context['tenantId'], dataset, document, chunk_id, index, chunk['text'], chunk['start'], chunk['end'], json.dumps(vector), model, len(vector)))
    except WorkerError:
        raise
    except psycopg.Error as exc:
        raise WorkerError('KNOWLEDGE_INDEX_FAILED', 'Vector indexing failed; stored originals remain available for administrator reconciliation', 503) from exc
    return {'status': 'INDEXED', **evidence, 'originalKey': original_key, 'evidenceKey': evidence_key}


async def ingest_file(body: dict, name: str, payload: bytes) -> dict:
    if len(payload) > MAX_BYTES:
        raise WorkerError('DOCUMENT_SIZE_LIMIT', 'Document exceeds extractor input limit', 413)
    extracted = extract(name, payload)
    return await ingest({**body, 'name': name}, original=payload, extracted=extracted)


async def search(body: dict) -> dict:
    context = body.get('context', {})
    authorization = await reauthorize(context)
    query = body.get('query', '')
    if not isinstance(query, str) or not 1 <= len(query) <= 16000:
        raise WorkerError('KNOWLEDGE_QUERY_INVALID', 'Query must contain 1 to 16000 characters', 422)
    top_k = min(max(int(body.get('topK', 8)), 1), 50)
    min_score = float(body.get('minScore', -1))
    if not math.isfinite(min_score) or not -1 <= min_score <= 1:
        raise WorkerError('KNOWLEDGE_SCORE_INVALID', 'minScore must be between -1 and 1', 422)
    datasets = body.get('datasetIds', [])
    if not isinstance(datasets, list) or len(datasets) > 100:
        raise WorkerError('KNOWLEDGE_DATASET_INVALID', 'datasetIds must contain at most 100 dataset identifiers', 422)
    for value in datasets:
        identifier(value, 'datasetId')
    vectors, model = await embed([query])
    vector = json.dumps(vectors[0])
    try:
        async with database() as db:
            cursor = await db.execute("WITH permitted AS MATERIALIZED (SELECT c.*,d.name,d.source_digest,d.metadata,d.original_key,d.evidence_key,d.created_at FROM uap_knowledge_chunks c JOIN uap_knowledge_documents d USING(tenant_id,dataset_id,document_id) WHERE c.tenant_id=%s AND (%s=ANY(d.allowed_subjects) OR '*'=ANY(d.allowed_subjects)) AND c.embedding_model=%s AND c.embedding_dimensions=%s AND (%s OR c.dataset_id=ANY(%s))) SELECT *,1-(embedding <=> %s::vector) AS score FROM permitted WHERE 1-(embedding <=> %s::vector)>=%s ORDER BY embedding <=> %s::vector LIMIT %s", (context['tenantId'], context['subject'], model, len(vectors[0]), not datasets, datasets, vector, vector, min_score, vector, top_k))
            rows = await cursor.fetchall()
    except psycopg.Error as exc:
        raise WorkerError('KNOWLEDGE_SEARCH_FAILED', 'pgvector search failed; no fabricated search results were returned', 503) from exc
    await reauthorize(context)
    results = [{'citationId': f"knowledge:{row['dataset_id']}:{row['document_id']}:{row['chunk_id']}", 'datasetId': row['dataset_id'], 'documentId': row['document_id'], 'chunkId': row['chunk_id'], 'text': row['text'], 'score': float(row['score']), 'startOffset': row['start_offset'], 'endOffset': row['end_offset'], 'name': row['name'], 'sourceDigest': row['source_digest'], 'sourceTime': row['created_at'].isoformat(), 'metadata': row['metadata'], 'originalKey': row['original_key'], 'evidenceKey': row['evidence_key']} for row in rows]
    return {'queryDigest': digest(query), 'results': results, 'matches': results, 'embeddingModel': model, 'embeddingDimensions': len(vectors[0]), 'policyRevision': authorization.get('policyRevision'), 'limitations': ['Semantic similarity is retrieval evidence, not a rule decision', 'Only matching embedding model/dimension and authorized tenant documents were searched']}
