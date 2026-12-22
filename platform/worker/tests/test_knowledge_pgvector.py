"""Knowledge ingest and search on a real PostgreSQL with pgvector, through the knowledge connection pool.

Runs when UAP_TEST_KNOWLEDGE_DSN points at a disposable database with the `vector` extension (the python-postgres CI
job uses the delivery image pgvector/pgvector). Embeddings are a TEST_ONLY keyword counter, object storage is an
in-memory fake and Core re-authorization is stubbed: what is real here is the SQL, the vectors, the access filter,
the transactions and the pool.
"""
import asyncio
import os
import uuid

import psycopg
import pytest

from uap_worker import knowledge
from uap_worker.common import WorkerError

DSN = os.getenv('UAP_TEST_KNOWLEDGE_DSN', '')
pytestmark = pytest.mark.skipif(not DSN, reason='needs UAP_TEST_KNOWLEDGE_DSN (PostgreSQL with pgvector)')

TEST_ONLY_MODEL = 'test-only-keyword-embedding'
WORDS = ('loan', 'deposit', 'card')


async def keyword_embed_test_only(texts):
    """TEST_ONLY: one dimension per keyword plus a constant, so cosine similarity follows the keywords."""
    return [[float(text.lower().count(word)) for word in WORDS] + [0.1] for text in texts], TEST_ONLY_MODEL


class MemoryStore:
    def __init__(self):
        self.objects = {}

    def put_object(self, Bucket, Key, Body, **kwargs):
        self.objects[(Bucket, Key)] = Body


@pytest.fixture
def env(monkeypatch):
    for key, value in {'UAP_KNOWLEDGE_DSN': DSN, 'UAP_EMBEDDING_BASE_URL': 'http://embedding.invalid', 'UAP_EMBEDDING_MODEL': TEST_ONLY_MODEL,
                       'UAP_S3_BUCKET': 'knowledge-test', 'UAP_S3_ACCESS_KEY': 'a', 'UAP_S3_SECRET_KEY': 's', 'UAP_KNOWLEDGE_DB_POOL_SIZE': '2'}.items():
        monkeypatch.setenv(key, value)
    store = MemoryStore()

    async def reauthorize(context):
        return {'policyRevision': 7}
    monkeypatch.setattr(knowledge, 'embed', keyword_embed_test_only)
    monkeypatch.setattr(knowledge, 'object_store', lambda: store)
    monkeypatch.setattr(knowledge, 'reauthorize', reauthorize)
    with psycopg.connect(DSN) as db:  # a fresh schema per test; the pool creates the tables on first use
        db.execute('DROP TABLE IF EXISTS uap_knowledge_chunks')
        db.execute('DROP TABLE IF EXISTS uap_knowledge_documents')
    knowledge._initialized.clear()
    return store


def who(subject, roles=('BUSINESS_USER',), tenant='tenant-a'):
    return {'tenantId': tenant, 'subject': subject, 'roles': list(roles)}


async def ingest(context, document, text, dataset='policies', acl=None):
    body = {'context': context, 'datasetId': dataset, 'documentId': document, 'text': text, 'name': document + '.txt'}
    if acl is not None:
        body['allowedSubjects'] = acl
    return await knowledge.ingest(body)


async def search(context, query, **extra):
    return await knowledge.search({'context': context, 'query': query, **extra})


def documents(result):
    return [row['documentId'] for row in result['results']]


async def test_ingest_and_search_with_subject_access(env):
    alice, bob, admin = who('alice'), who('bob'), who('admin', ('ADMIN',))
    indexed = await ingest(alice, 'alice-loan', 'Loan terms: a loan needs a guarantor. Loan rates are fixed.')
    assert indexed['status'] == 'INDEXED' and indexed['embeddingModel'] == TEST_ONLY_MODEL and indexed['chunkCount'] == 1
    assert ('knowledge-test', indexed['originalKey']) in env.objects and ('knowledge-test', indexed['evidenceKey']) in env.objects
    await ingest(bob, 'bob-deposit', 'Deposit accounts: a deposit earns interest.')
    await ingest(admin, 'all-card', 'Card rules for everyone: card limits and card fees.', acl=['*'])

    result = await search(alice, 'loan')
    assert documents(result)[0] == 'alice-loan' and 'bob-deposit' not in documents(result)
    assert set(documents(result)) == {'alice-loan', 'all-card'}  # own document plus the tenant-wide one
    assert result['policyRevision'] == 7 and result['embeddingDimensions'] == len(WORDS) + 1
    assert set(documents(await search(bob, 'deposit'))) == {'bob-deposit', 'all-card'}
    assert documents(await search(who('alice', tenant='tenant-b'), 'loan')) == []  # other tenant sees nothing
    assert documents(await search(alice, 'card', minScore=0.9)) == ['all-card']


async def test_dataset_filter_and_reindex_replace_chunks(env):
    alice = who('alice')
    await ingest(alice, 'doc', 'loan ' * 10, dataset='a')
    await ingest(alice, 'doc', 'deposit ' * 10, dataset='b')
    assert documents(await search(alice, 'loan', datasetIds=['b'])) == ['doc']
    assert [r['datasetId'] for r in (await search(alice, 'loan', datasetIds=['a']))['results']] == ['a']
    replaced = await ingest(alice, 'doc', 'card only', dataset='a')
    [hit] = (await search(alice, 'card', datasetIds=['a']))['results']
    assert hit['text'] == 'card only' and hit['sourceDigest'] == replaced['sourceDigest']
    with psycopg.connect(DSN) as db:
        assert db.execute("SELECT count(*) FROM uap_knowledge_chunks WHERE dataset_id='a'").fetchone()[0] == 1


async def test_overwrite_by_another_subject_is_denied_and_rolled_back(env):
    alice, bob = who('alice'), who('bob')
    await ingest(alice, 'shared-id', 'loan guidance from alice')
    with pytest.raises(WorkerError) as denied:
        await ingest(bob, 'shared-id', 'deposit text from bob')
    assert denied.value.code == 'KNOWLEDGE_DOCUMENT_DENIED'
    [hit] = (await search(alice, 'loan'))['results']
    assert hit['text'] == 'loan guidance from alice'  # nothing of bob's write was committed
    await ingest(who('admin', ('ADMIN',)), 'shared-id', 'loan guidance revised by admin', acl=['alice'])
    assert (await search(alice, 'loan'))['results'][0]['text'] == 'loan guidance revised by admin'


async def test_concurrent_requests_share_the_pool(env):
    alice = who('alice')
    await ingest(alice, 'base', 'loan deposit card')
    tag = uuid.uuid4().hex[:8]
    writes = [ingest(alice, f'doc-{tag}-{i}', f'loan text {i}') for i in range(6)]
    reads = [search(alice, 'loan') for _ in range(10)]
    results = await asyncio.wait_for(asyncio.gather(*writes, *reads), timeout=60)
    assert all(r['status'] == 'INDEXED' for r in results[:6]) and all(r['results'] for r in results[6:])
    pools = [p for p in knowledge.state_db.async_pools() if p.name == 'uap-knowledge']
    assert len(pools) == 1 and pools[0].get_stats()['pool_size'] <= 2  # 16 concurrent requests, at most 2 connections
    assert len(documents(await search(alice, 'loan', topK=50))) == 7
