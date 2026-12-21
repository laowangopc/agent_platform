#!/usr/bin/env python3
"""Linux Docker operations. No implicit pulls, destructive cleanup, or credential output."""
from __future__ import annotations
import argparse
import base64
from datetime import datetime, timezone
import hashlib
import ipaddress
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import shutil
import sqlite3
import ssl
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
WRITERS = ['gateway', 'studio', 'core', 'worker', 'temporal-worker', 'dsh-host', 'semantic', 'keycloak', 'temporal-ui', 'temporal', 'storage-init', 'minio', 'banking-mock']
DATA_VOLUMES = ['semantic-data', 'worker-data', 'dsh-data', 'minio-data']
# Volumes added after the first releases. A bundle archived before a volume existed restores with its own archived Compose files.
LATER_VOLUMES = {'dsh-data'}
LATER_RECOVERY_CHECKS = ('channelDigest', 'agentSessionCount', 'agentSessionDigest', 'agentTurnCount', 'agentTurnDigest',
                         'harnessRunCount', 'harnessEventDigest', 'skillInvocationCount', 'skillStepDigest', 'actionReceiptDigest',
                         'workbenchTenantSchemas')
SECRET_KEYS = ['UAP_POSTGRES_ADMIN_PASSWORD', 'UAP_DATABASE_PASSWORD', 'UAP_KEYCLOAK_DB_PASSWORD', 'UAP_TEMPORAL_DB_PASSWORD', 'UAP_KNOWLEDGE_DB_PASSWORD', 'UAP_SERVICE_TOKEN', 'UAP_DSH_GATEWAY_SECRET', 'UAP_WORKER_DB_PASSWORD', 'UAP_SECRET_KEY', 'UAP_STRATEGY_SIGNING_KEY', 'UAP_KEYCLOAK_ADMIN_PASSWORD', 'UAP_MINIO_PASSWORD', 'UAP_S3_SECRET_KEY', 'UAP_GRAFANA_ADMIN_PASSWORD', 'UAP_OBSERVABILITY_COOKIE_SECRET', 'UAP_OBSERVABILITY_CLIENT_SECRET']
COMPOSE_FILES = ['deploy/compose.yaml', 'deploy/compose.mock.yaml', 'deploy/compose.banking.yaml', 'deploy/compose.pdf.yaml', 'deploy/compose.query.yaml', 'deploy/compose.production.yaml', 'deploy/compose.egress.yaml', 'deploy/compose.external-s3.yaml', 'deploy/compose.observability.yaml', 'deploy/compose.production-observability.yaml', 'deploy/compose.recovery.yaml', 'deploy/compose.multi-host.yaml', 'deploy/compose.worker-host.yaml']
TLS_KEYS = ['UAP_STUDIO_TLS_CERT_FILE', 'UAP_STUDIO_TLS_KEY_FILE', 'UAP_IDENTITY_TLS_CERT_FILE', 'UAP_IDENTITY_TLS_KEY_FILE']
# The --observability overlay's configuration (ADR 0007), shipped with every bundle.
OBSERVABILITY_FILES = ('collector.yaml', 'forward-none.yaml', 'forward-otlp.yaml', 'jaeger.yaml', 'prometheus.yml', 'alerts.yml',
                       'alertmanager-entrypoint.sh', 'grafana/provisioning/datasources/uap.yaml', 'grafana/provisioning/dashboards/uap.yaml',
                       'grafana/dashboards/uap-overview.json', 'grafana/dashboards/uap-runs-models.json', 'grafana/dashboards/uap-tools.json')
CONFIG_DEPLOY_FILES = {'.env.example', 'README.md', 'compose.yaml', 'compose.mock.yaml', 'compose.banking.yaml', 'compose.recovery.yaml', 'compose.pdf.yaml', 'compose.query.yaml', 'compose.production.yaml', 'compose.egress.yaml', 'compose.external-s3.yaml', 'compose.observability.yaml', 'compose.production-observability.yaml', 'compose.multi-host.yaml', 'compose.worker-host.yaml', 'cluster-gateway-entrypoint.sh', 'cluster-gateway.main.conf.template', 'cluster-gateway.worker-host.conf.template', 'postgres/cluster-hba.conf', 'postgres/cluster-entrypoint.sh', 'capabilities.json', 'nginx.conf', 'nginx.production.conf.template', 'nginx.observability-locations.conf', 'nginx.observability-internal.conf', 'studio-entrypoint.sh', 'tls-entrypoint.sh', 'keycloak/uap-realm.json', 'keycloak/observability-client.sh', 'postgres/10-init.sh', 'minio/init.sh', 'opa/policy.rego', 'fetch-superagent.mjs', 'no-build-ca.pem', 'secret-env.sh'} | {'observability/' + name for name in OBSERVABILITY_FILES} | {'Dockerfile.' + kind + suffix for kind in ('core', 'semantic', 'worker', 'worker.pdf', 'worker.query', 'studio', 'dsh', 'objectstore', 'banking-mock') for suffix in ('', '.dockerignore')}
CONFIG_SCRIPT_FILES = {'deploy_tool.py', 'generate-env.py', 'create-admin.py', 'delivery-drill.py', 'oidc_signin.py', 'rights-review-template.py', 'license-inventory.py', 'release_common.py', 'ed25519_stdlib.py', 'release-evaluate.py', 'release-gate.py', 'capacity-check.py', 'capacity-identities.py', 'common.sh', 'offline-export.sh', 'offline-import.sh', 'backup.sh', 'restore.sh', 'upgrade-check.sh', 'upgrade.sh', 'rollback.sh'}
# Bundles are operable on their own: an offline host runs ./uapctl from the bundle root without a source checkout.
CONFIG_ROOT_FILES = {'uapctl', 'VERSION'}

def fail(message):
    raise RuntimeError(message)

def is_link(path):
    return path.is_symlink() or (hasattr(path, 'is_junction') and path.is_junction())

def run(argv, *, output=False, env=None, stdin=None, stdout=None):
    result = subprocess.run([str(x) for x in argv], input=stdin, stdout=stdout or subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    if result.returncode:
        # Docker/Compose output may contain expanded configuration; do not echo it.
        fail('Command failed: ' + str(argv[0]) + ' ' + str(argv[1]) + ' (exit ' + str(result.returncode) + '); no credentials printed')
    return result.stdout.decode('utf-8').strip() if output else result

def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()

def safe_path(root, relative):
    path = PurePosixPath(relative)
    if not relative or path.is_absolute() or '..' in path.parts or '\\' in relative or ':' in relative:
        fail('Unsafe manifest path')
    target = root.joinpath(*path.parts)
    if not target.resolve().is_relative_to(root.resolve()):
        fail('Manifest path escapes bundle')
    current = root
    for part in path.parts:
        current = current / part
        if is_link(current):
            fail('Symlinks are not accepted in bundles')
    return target

def new_output(value):
    raw = Path(value).expanduser().absolute()
    current = raw.parent
    while current != current.parent:
        if is_link(current):
            fail('Output parent must not be a symlink')
        current = current.parent
    if raw.exists() or is_link(raw):
        fail('Output must be a new directory')
    raw.mkdir(parents=True, mode=0o700)
    return raw.resolve()

# Credentials reach containers as Docker secret files (bind-mounted, read-only), never as container environment.
# The environment file stays the single source of truth; the files are derived from it on every invocation.
SECRET_FILE_KEYS = SECRET_KEYS + ['UAP_MODEL_API_KEY', 'UAP_EMBEDDING_API_KEY', 'BANKING_MOCK_TOKEN', 'UAP_ALERT_WEBHOOK_URL']

def materialize_secrets(env_path, values):
    """Write <env>.secrets/<NAME> for every credential; the directory (0700) keeps other host users out."""
    directory = Path(str(env_path) + '.secrets')
    if is_link(directory) or (directory.exists() and not directory.is_dir()):
        fail('The secrets directory next to the environment file must be a plain directory')
    directory.mkdir(mode=0o700, exist_ok=True)
    os.chmod(directory, 0o700)
    for key in SECRET_FILE_KEYS:
        value = values.get(key, '')
        target = directory / key
        if is_link(target):
            fail('Secret files must not be links')
        if target.is_file() and target.read_text(encoding='utf-8') == value:
            continue
        temporary = directory / ('.' + key + '.tmp')
        temporary.write_text(value, encoding='utf-8')
        os.chmod(temporary, 0o644)  # readable by the container's own user; the directory protects it on the host
        os.replace(temporary, target)
    os.environ['UAP_SECRETS_DIR'] = str(directory)
    return directory

def env_file(path):
    resolved = Path(path).expanduser().resolve(strict=True)
    values = {}
    for line in resolved.read_text(encoding='utf-8').splitlines():
        if line and not line.lstrip().startswith('#') and '=' in line:
            key, value = line.split('=', 1)
            values[key.strip()] = value.strip()
    for key in SECRET_KEYS:
        value = values.get(key, '')
        if len(value) < 24 or 'GENERATE_' in value:
            fail('Generate a credential file first; missing or placeholder secret: ' + key)
    for key, value in values.items():
        if key in os.environ and os.environ[key] != value:
            fail('Unset the conflicting shell environment override for ' + key + '; validated file values must match Compose interpolation')
    # oauth2-proxy accepts a 16/24/32-byte cookie secret; generate-env.py writes 32 hexadecimal characters.
    if not re.fullmatch(r'[0-9a-f]{32}', values['UAP_OBSERVABILITY_COOKIE_SECRET']):
        fail('UAP_OBSERVABILITY_COOKIE_SECRET must be 32 hexadecimal characters (generate-env.py --add-missing)')
    for key in ('UAP_SECRET_KEY', 'UAP_STRATEGY_SIGNING_KEY'):
        try:
            if len(base64.b64decode(values[key], validate=True)) != 32:
                fail(key + ' must be a Base64 encoded 32-byte key')
        except ValueError:
            fail(key + ' must be a Base64 encoded 32-byte key')
    # The Workers verify strategy grants with the public key only; it must match Core's signing seed.
    if values.get('UAP_STRATEGY_VERIFY_KEY', '') != strategy_verify_key(values['UAP_STRATEGY_SIGNING_KEY']):
        fail('UAP_STRATEGY_VERIFY_KEY must be the Ed25519 public key of UAP_STRATEGY_SIGNING_KEY (generate-env.py --add-missing derives it)')
    retired = [item.strip() for item in values.get('UAP_STRATEGY_RETIRED_VERIFY_KEYS', '').split(',') if item.strip()]
    for item in retired:
        try:
            valid = len(base64.b64decode(item, validate=True)) == 32
        except ValueError:
            valid = False
        if not valid:
            fail('UAP_STRATEGY_RETIRED_VERIFY_KEYS entries must be Base64 encoded 32-byte public keys')
    if len(retired) != len(set(retired)) or values['UAP_STRATEGY_VERIFY_KEY'] in retired or len(retired) > 8:
        fail('UAP_STRATEGY_RETIRED_VERIFY_KEYS must hold at most 8 distinct earlier public keys, not the current one')
    return resolved, values

def strategy_verify_key(seed_value):
    import importlib.util  # loaded by path: uapctl imports this module without the scripts directory on sys.path
    spec = importlib.util.spec_from_file_location('ed25519_stdlib', Path(__file__).resolve().parent / 'ed25519_stdlib.py')
    ed25519_stdlib = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ed25519_stdlib)
    return base64.b64encode(ed25519_stdlib.public_key(base64.b64decode(seed_value, validate=True))).decode('ascii')

def validate_external_storage(values):
    """The customer's S3-compatible storage (compose.external-s3.yaml)."""
    endpoint = values.get('UAP_S3_ENDPOINT', '')
    match = re.fullmatch(r'(https?)://([A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\])(?::(\d{1,5}))?/?', endpoint)
    if not match:
        fail('External storage requires UAP_S3_ENDPOINT as scheme://host[:port], without path, credentials or query')
    if match.group(1) != 'https' and values.get('UAP_S3_ALLOW_HTTP') != 'true':
        fail('External storage must use https://; set UAP_S3_ALLOW_HTTP=true only for an isolated, administrator-approved network')
    if match.group(2) in ('minio', 'localhost', '127.0.0.1'):
        fail('External storage cannot point at the built-in or a loopback endpoint')
    if not re.fullmatch(r'[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]', values.get('UAP_S3_BUCKET', 'uap-assets')):
        fail('UAP_S3_BUCKET must be a valid S3 bucket name')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', values.get('UAP_STORAGE_NETWORK', '')):
        fail('External storage requires an administrator-provisioned UAP_STORAGE_NETWORK that reaches the endpoint')
    ca = values.get('UAP_S3_CA_FILE', '')
    if ca and not Path(ca).is_absolute():
        fail('UAP_S3_CA_FILE must be an absolute path to a PEM file')


# PostgreSQL connection budget (phase 3, 2026-12-21): every service on the shared server has an explicit pool. Each
# Worker replica and temporal-worker has three (state, knowledge, Harness checkpoints); the sum plus a small allowance
# for backup and administration must stay inside max_connections. Defaults match compose.yaml.
CONNECTION_BUDGET_DEFAULTS = {'UAP_POSTGRES_MAX_CONNECTIONS': 250, 'UAP_CORE_DB_POOL_SIZE': 10, 'UAP_WORKER_DB_POOL_SIZE': 10,
                              'UAP_KNOWLEDGE_DB_POOL_SIZE': 4, 'UAP_HARNESS_DB_POOL_SIZE': 4,
                              'UAP_TEMPORAL_DB_MAX_CONNS': 20, 'UAP_KEYCLOAK_DB_POOL_MAX_SIZE': 20}
UNPOOLED_CONNECTION_ALLOWANCE = 10


def connection_budget(values):
    sizes = {}
    for key, default in CONNECTION_BUDGET_DEFAULTS.items():
        text = values.get(key, '') or str(default)
        if not re.fullmatch(r'[1-9][0-9]{0,3}', text):
            fail(key + ' must be a positive integer')
        sizes[key] = int(text)
    replicas = int(values.get('UAP_WORKER_REPLICAS', '1') or '1')
    remote = remote_worker_processes(values)
    per_worker = sizes['UAP_WORKER_DB_POOL_SIZE'] + sizes['UAP_KNOWLEDGE_DB_POOL_SIZE'] + sizes['UAP_HARNESS_DB_POOL_SIZE']
    # worker replicas + temporal-worker on this host, plus every Worker process on secondary hosts (--multi-host)
    used = (sizes['UAP_CORE_DB_POOL_SIZE'] + (replicas + 1 + remote) * per_worker
            + 2 * sizes['UAP_TEMPORAL_DB_MAX_CONNS'] + sizes['UAP_KEYCLOAK_DB_POOL_MAX_SIZE'] + UNPOOLED_CONNECTION_ALLOWANCE)
    return used, sizes['UAP_POSTGRES_MAX_CONNECTIONS']


def remote_worker_processes(values):
    text = values.get('UAP_REMOTE_WORKER_PROCESSES', '') or '0'
    if not re.fullmatch(r'[0-9]{1,2}', text) or int(text) > 64:
        fail('UAP_REMOTE_WORKER_PROCESSES must be 0..64 (Worker processes on secondary hosts: 2 per host)')
    return int(text)


def validate_connection_budget(values):
    used, limit = connection_budget(values)
    if used > limit:
        fail(f'Database connection pools need up to {used} connections but UAP_POSTGRES_MAX_CONNECTIONS is {limit}; '
             'raise it or lower the pool sizes')


# Cross-host Workers (2026-12-21, delivery manual §8.3.2). The main host runs the whole platform with compose.multi-host.yaml;
# each secondary host runs only the Worker from compose.worker-host.yaml. Both share worker-data on the customer's NFS
# share and the main host's PostgreSQL. Traffic between hosts is not encrypted; the addresses must be private.
MULTI_HOST = 'deploy/compose.multi-host.yaml'
WORKER_HOST = 'deploy/compose.worker-host.yaml'
CLUSTER_SHARED_KEYS = ('UAP_SERVICE_TOKEN', 'UAP_SECRET_KEY', 'UAP_WORKER_DB_PASSWORD', 'UAP_KNOWLEDGE_DB_PASSWORD', 'UAP_S3_ACCESS_KEY',
                       'UAP_S3_SECRET_KEY', 'UAP_DSH_GATEWAY_SECRET', 'UAP_MODEL_API_KEY', 'UAP_EMBEDDING_API_KEY',
                       'UAP_STRATEGY_VERIFY_KEY', 'UAP_STRATEGY_RETIRED_VERIFY_KEYS', 'UAP_ENVIRONMENT_ID', 'UAP_DATA_MODE',
                       'UAP_SHARED_NFS_SERVER', 'UAP_SHARED_NFS_PATH', 'UAP_CLUSTER_BIND_IP', 'UAP_CLUSTER_TLS_NAME')

RFC1918 = tuple(ipaddress.ip_network(network) for network in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))

def private_ipv4(values, key, purpose):
    try:
        address = ipaddress.ip_address(values.get(key, ''))
    except ValueError:
        fail(key + ' must be ' + purpose + ' (a private IPv4 address)')
    if address.version != 4 or not any(address in network for network in RFC1918):
        fail(key + ' must be ' + purpose + ' (a private IPv4 address: 10/8, 172.16/12 or 192.168/16)')
    return address

# Customer-supplied PEM files: the cluster CA (the same on every host) and this host's own certificate and key, which
# serve as TLS server and client certificate (extended key usage serverAuth and clientAuth). deploy_tool copies them next
# to the secret files, where the containers read them (cluster-*.pem). The CRL file holds
# the current CRL of every CA in the chain; all endpoints check it, so an expired CRL stops cross-host traffic.
CLUSTER_TLS_FILES = {'UAP_CLUSTER_CA_FILE': 'cluster-ca.pem', 'UAP_CLUSTER_TLS_CERT_FILE': 'cluster-cert.pem',
                     'UAP_CLUSTER_TLS_KEY_FILE': 'cluster-key.pem', 'UAP_CLUSTER_CRL_FILE': 'cluster-crl.pem'}

def cluster_file(values, key):
    path = Path(values.get(key, '')).expanduser()
    if not values.get(key) or not path.is_absolute() or not path.is_file() or path.stat().st_size == 0 or is_link(path):
        fail('Cross-host Workers require ' + key + ': an existing, nonempty absolute path to a PEM file (not a link)')
    if path.resolve().is_relative_to(ROOT.resolve()):
        fail(key + ' must stay outside the deployment source and archive trees')
    return path

def cluster_handshake(server, client, name):
    """One TLS handshake in memory: the client checks the server certificate against the CA and the name."""
    server_in, server_out, client_in, client_out = ssl.MemoryBIO(), ssl.MemoryBIO(), ssl.MemoryBIO(), ssl.MemoryBIO()
    server_side = server.wrap_bio(server_in, server_out, server_side=True)
    client_side = client.wrap_bio(client_in, client_out, server_hostname=name)
    done = {'server': False, 'client': False}
    for _ in range(20):
        for label, side in (('client', client_side), ('server', server_side)):
            if not done[label]:
                try:
                    side.do_handshake()
                    done[label] = True
                except ssl.SSLWantReadError:
                    pass
        server_in.write(client_out.read())
        client_in.write(server_out.read())
        if all(done.values()):
            return
    fail('Cluster TLS handshake did not complete')

def verify_cluster_tls(values, names):
    """This host's certificate chains to the cluster CA, is not revoked, matches its key, names this host and serves both directions."""
    ca, certificate, key, crl = (str(cluster_file(values, item)) for item in CLUSTER_TLS_FILES)
    if not Path(key).read_text(encoding='utf-8', errors='replace').lstrip().startswith('-----BEGIN PRIVATE KEY-----'):
        fail('UAP_CLUSTER_TLS_KEY_FILE must be an unencrypted PKCS#8 PEM key (openssl pkcs8 -topk8 -nocrypt -in key.pem)')
    try:
        server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server.minimum_version = ssl.TLSVersion.TLSv1_2
        server.load_cert_chain(certificate, key)
        server.load_verify_locations(ca)
        server.verify_mode = ssl.CERT_REQUIRED  # this host also presents the certificate as a client
        client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        client.load_verify_locations(ca)
        client.load_cert_chain(certificate, key)
        for context in (server, client):
            context.load_verify_locations(crl)
            context.verify_flags |= ssl.VERIFY_CRL_CHECK_CHAIN
        for name in names:
            cluster_handshake(server, client, name)
    except (ssl.SSLError, ssl.CertificateError, OSError) as error:
        fail('Cluster TLS check failed for ' + ', '.join(names) + ': ' + (getattr(error, 'verify_message', '') or error.__class__.__name__ + ' ' + str(error).split(' (_ssl')[0]))
    warn_crl_expiry(crl)

def warn_crl_expiry(path, days=7):
    """An expired CRL already failed the handshake; warn while there is time to replace one (needs the openssl command)."""
    if not shutil.which('openssl'):
        return
    for block in re.findall(r'-----BEGIN X509 CRL-----.+?-----END X509 CRL-----', Path(path).read_text(encoding='utf-8', errors='replace'), re.S):
        result = subprocess.run(['openssl', 'crl', '-noout', '-nextupdate'], input=block + '\n', capture_output=True, text=True, env=dict(os.environ, LC_ALL='C'))
        match = re.fullmatch(r'nextUpdate=(.+) GMT', result.stdout.strip())
        if match:
            expires = datetime.strptime(match.group(1), '%b %d %H:%M:%S %Y').replace(tzinfo=timezone.utc)
            if (expires - datetime.now(timezone.utc)).total_seconds() < days * 86400:
                print('WARNING: a cluster CRL expires at ' + expires.isoformat() + '; replace UAP_CLUSTER_CRL_FILE and run uapctl cluster-refresh on every host before then, or cross-host traffic stops', file=sys.stderr)

def materialize_cluster_tls(values, directory):
    for key, name in CLUSTER_TLS_FILES.items():
        target = Path(directory) / name
        if is_link(target):
            fail('Secret files must not be links')
        content = cluster_file(values, key).read_bytes()
        # Written in place: containers bind-mount the file itself, so a replaced file would stay invisible to them.
        if not target.is_file() or target.read_bytes() != content:
            target.write_bytes(content)
        os.chmod(target, 0o644)  # readable by the container's own user; the 0700 directory protects it on the host

def cluster_refresh(docker, args):
    """Apply the current CRL to the running containers. Docker() has already checked the files and written them."""
    docker.compose(['exec', '-T', 'cluster-gateway', 'nginx', '-t', '-c', '/tmp/cluster-gateway.conf'])
    docker.compose(['exec', '-T', 'cluster-gateway', 'nginx', '-c', '/tmp/cluster-gateway.conf', '-s', 'reload'])
    if docker.multi_host():
        docker.compose(['exec', '-T', 'postgres', 'sh', '/etc/uap/cluster-entrypoint.sh', '--copy-only'])
        docker.compose(['exec', '-T', 'postgres', 'psql', '-U', 'uap_admin', '-d', 'postgres', '-v', 'ON_ERROR_STOP=1', '-qAtc', 'SELECT pg_reload_conf()'])
    print('Cluster TLS files refreshed on this host; new connections use the new CRL. Open gateway connections close within 5 minutes, '
          'open PostgreSQL sessions when the client reconnects. A new certificate, key or CA also needs: uapctl up --force-recreate')

def cluster_fingerprint(values):
    """Digest of the values every host must share; printed by the main host, required on each secondary host."""
    parts = {key: hashlib.sha256(values.get(key, '').encode('utf-8')).hexdigest() for key in CLUSTER_SHARED_KEYS}
    ca = Path(values.get('UAP_CLUSTER_CA_FILE', '')).expanduser()
    parts['UAP_CLUSTER_CA_FILE:content'] = hashlib.sha256(ca.read_bytes()).hexdigest() if values.get('UAP_CLUSTER_CA_FILE') and ca.is_file() else ''
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode('utf-8')).hexdigest()

def validate_cluster(values):
    private_ipv4(values, 'UAP_CLUSTER_BIND_IP', "the main host's private address")
    server = values.get('UAP_SHARED_NFS_SERVER', '')
    try:
        if not any(ipaddress.ip_address(server) in network for network in RFC1918):
            fail('UAP_SHARED_NFS_SERVER must be a private address')
    except ValueError:
        if not re.fullmatch(r'(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*', server):
            fail('Cross-host Workers require UAP_SHARED_NFS_SERVER (the NFS v4.1 server holding worker-data)')
    path = values.get('UAP_SHARED_NFS_PATH', '')
    if not re.fullmatch(r'/[A-Za-z0-9._/-]{1,254}', path) or '..' in path.split('/') or '//' in path:
        fail('Cross-host Workers require UAP_SHARED_NFS_PATH as an absolute export path such as /exports/uap-worker')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', values.get('UAP_CLUSTER_NETWORK', '')):
        fail('Cross-host Workers require an administrator-provisioned UAP_CLUSTER_NETWORK')
    urls = [item.strip() for item in values.get('UAP_REMOTE_WORKER_URLS', '').split(',')]
    if not 1 <= len(urls) <= 16 or len(set(urls)) != len(urls):
        fail('UAP_REMOTE_WORKER_URLS must list 1..16 distinct secondary-host Workers')
    for url in urls:
        match = re.fullmatch(r'https://(\d{1,3}(?:\.\d{1,3}){3}):8443', url)
        if not match:
            fail('UAP_REMOTE_WORKER_URLS entries must be https://<private IPv4 of a secondary host>:8443 (its TLS gateway)')
        private_ipv4({'address': match.group(1)}, 'address', 'a secondary host in UAP_REMOTE_WORKER_URLS')
        if match.group(1) == values['UAP_CLUSTER_BIND_IP']:
            fail('UAP_REMOTE_WORKER_URLS must not name the main host; its own Workers are always included')
    if remote_worker_processes(values) < len(urls):
        fail('UAP_REMOTE_WORKER_PROCESSES must count every secondary-host Worker process (2 per host) for the connection budget')
    if not re.fullmatch(r'(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+', values.get('UAP_CLUSTER_TLS_NAME', '')):
        fail('Cross-host Workers require UAP_CLUSTER_TLS_NAME: the DNS name in the main host certificate, such as uap-main.bank.internal')
    for key in CLUSTER_TLS_FILES:
        cluster_file(values, key)
    expected = values.get('UAP_CLUSTER_FINGERPRINT', '')
    if expected and expected != cluster_fingerprint(values):
        fail('UAP_CLUSTER_FINGERPRINT differs: this environment file does not share the main host\'s keys, NFS share, address and cluster CA')

def validate_worker_host(values):
    """A secondary host: only the Worker, against the main host's services (compose.worker-host.yaml)."""
    validate_cluster(values)
    if not values.get('UAP_CLUSTER_FINGERPRINT'):
        fail('Copy UAP_CLUSTER_FINGERPRINT from the main host (uapctl check --multi-host prints it) into this environment file')
    own = private_ipv4(values, 'UAP_WORKER_HOST_BIND_IP', "this secondary host's private address")
    if str(own) == values['UAP_CLUSTER_BIND_IP']:
        fail('UAP_WORKER_HOST_BIND_IP is the main host address; a secondary host needs its own')
    if 'https://' + str(own) + ':8443' not in [item.strip() for item in values['UAP_REMOTE_WORKER_URLS'].split(',')]:
        fail('Add https://' + str(own) + ':8443 to UAP_REMOTE_WORKER_URLS on the main host (and here), or Core never sends this host requests')
    endpoint = values.get('UAP_WORKER_HOST_S3_ENDPOINT', '')
    if endpoint != 'http://cluster-gateway:9000' and not re.fullmatch(r'https://([A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\])(?::\d{1,5})?/?', endpoint):
        fail('Set UAP_WORKER_HOST_S3_ENDPOINT: http://cluster-gateway:9000 for the built-in MinIO (carried to the main host over TLS), or the customer https:// S3 endpoint')
    verify_cluster_tls(values, [str(own)])

def validate_deployment(values, files, root):
    if files == [WORKER_HOST]:
        validate_environment(values)
        if values.get('UAP_DATA_MODE') != 'live':
            fail('Cross-host Workers run live deployments only; the synthetic banking mock is reachable on the main host alone')
        validate_worker_host(values)
        validate_connection_budget(values)
        return
    if not files or files[0] != COMPOSE_FILES[0] or len(files) != len(set(files)) or any(f not in COMPOSE_FILES for f in files) or WORKER_HOST in files:
        fail('Unsupported or duplicate Compose manifest selection')
    validate_environment(values)
    if MULTI_HOST in files:
        if 'deploy/compose.pdf.yaml' in files or 'deploy/compose.query.yaml' in files:
            fail('Cross-host Workers support the standard Worker image only; --pdf and --governed-query run on a single host')
        if values.get('UAP_DATA_MODE') != 'live':
            fail('Cross-host Workers run live deployments only; the synthetic banking mock is reachable on the main host alone')
        validate_cluster(values)
        verify_cluster_tls(values, [values['UAP_CLUSTER_BIND_IP'], values['UAP_CLUSTER_TLS_NAME']])
    mode = values.get('UAP_DATA_MODE', '')
    if ('deploy/compose.mock.yaml' in files) != (mode == 'mock'):
        fail('Mock overlay is required only in mock environments; it cannot be attached to live')
    if mode == 'mock' and len(values.get('BANKING_MOCK_TOKEN', '')) < 24:
        fail('Mock deployments require a generated BANKING_MOCK_TOKEN')
    if mode == 'live' and any('banking-mock' in values.get(key, '').lower() for key in ('UAP_CONNECTION_ALLOWED_HOSTS', 'UAP_MCP_ALLOWED_HOSTS')):
        fail('Live environments must not allow the banking-mock host')
    if 'deploy/compose.egress.yaml' in files and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', values.get('UAP_EGRESS_NETWORK', '')):
        fail('Explicit egress requires an administrator-provisioned UAP_EGRESS_NETWORK')
    if 'deploy/compose.external-s3.yaml' in files:
        validate_external_storage(values)
    replicas = values.get('UAP_WORKER_REPLICAS', '1')
    if not re.fullmatch(r'[1-8]', replicas):
        fail('UAP_WORKER_REPLICAS must be 1..8 (Worker replicas on this host)')
    validate_connection_budget(values)
    validate_production(values, files, root)

def validate_environment(values):
    mode = values.get('UAP_DATA_MODE', '')
    environment = values.get('UAP_ENVIRONMENT_ID', '')
    if mode not in ('mock', 'live') or values.get('UAP_RELEASE_MODE') != 'strict':
        fail('Release deployments require UAP_RELEASE_MODE=strict and UAP_DATA_MODE=mock or live')
    if not re.fullmatch(r'[a-z][a-z0-9_-]{1,95}', environment) or not re.search(r'(?:^|[-_])' + mode + r'(?:$|[-_])', environment):
        fail('UAP_ENVIRONMENT_ID must be a stable identifier containing its mock/live mode as a complete segment')
    if values.get('UAP_EXTERNAL_WRITES_FROZEN') not in ('true', 'false'):
        fail('Set UAP_EXTERNAL_WRITES_FROZEN explicitly to true or false')

def validate_production(values, files, root):
    if 'deploy/compose.production.yaml' not in files:
        return
    port_text = values.get('UAP_HTTPS_PORT', '443')
    if not port_text.isdigit() or not 1 <= int(port_text) <= 65535:
        fail('Production HTTPS port must be 1..65535')
    hosts = []
    for kind in ('STUDIO', 'IDENTITY'):
        hostname = values.get('UAP_' + kind + '_HOSTNAME', '')
        if len(hostname) > 253 or not re.fullmatch(r'(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', hostname):
            fail('Production requires a valid DNS hostname for ' + kind)
        hosts.append(hostname.lower())
        expected = 'https://' + hostname + ((':' + port_text) if int(port_text) != 443 else '')
        if values.get('UAP_PUBLIC_' + kind + '_URL') != expected:
            fail('Production public URL must equal the HTTPS hostname and selected port for ' + kind)
    if hosts[0] == hosts[1]:
        fail('Production requires independent Studio and identity hostnames')
    subnet = ipaddress.ip_network(values.get('UAP_BACKEND_SUBNET', '172.30.240.0/24'))
    gateway = ipaddress.ip_address(values.get('UAP_GATEWAY_IP', '172.30.240.2'))
    if subnet.version != 4 or gateway not in subnet or gateway in (subnet.network_address, subnet.network_address + 1, subnet.broadcast_address):
        fail('Gateway must be a usable IPv4 address inside the backend subnet')
    try:
        dynamic = ipaddress.ip_network(values.get('UAP_BACKEND_DYNAMIC_RANGE', '172.30.240.128/25'))
    except ValueError:
        fail('UAP_BACKEND_DYNAMIC_RANGE must be an IPv4 network such as 172.30.240.128/25')
    if dynamic.version != 4 or not dynamic.subnet_of(subnet) or gateway in dynamic:
        fail('UAP_BACKEND_DYNAMIC_RANGE must lie inside the backend subnet and must not contain the gateway address')
    ipaddress.ip_address(values.get('UAP_HTTPS_BIND_IP', '127.0.0.1'))
    for key in TLS_KEYS:
        path = Path(values.get(key, '')).expanduser()
        if not path.is_absolute() or not path.is_file() or path.stat().st_size == 0:
            fail('Production requires an existing, nonempty absolute certificate/key path: ' + key)
        if any(path.resolve().is_relative_to(base.resolve()) for base in (ROOT, root)):
            fail('Certificate/key files must stay outside deployment source and archive trees: ' + key)

class Docker:
    def __init__(self, args):
        if getattr(args, 'pdf', False) and getattr(args, 'governed_query', False):
            fail('--pdf and --governed-query each replace the Worker image; select only one')
        self.env_path, self.values = env_file(args.env_file)
        self.secrets_dir = materialize_secrets(self.env_path, self.values)
        self.project = args.project or self.values.get('COMPOSE_PROJECT_NAME', 'uap')
        if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{1,62}', self.project):
            fail('Invalid Compose project name')
        if not re.search(r'(?:^|[-_])' + self.values.get('UAP_DATA_MODE', 'INVALID') + r'(?:$|[-_])', self.project):
            fail('Compose project must contain its mock/live mode as a complete segment; separate projects, volumes, identity and secrets are mandatory')
        self.root = Path(args.deployment_root).resolve(strict=True) if getattr(args, 'deployment_root', None) else ROOT
        self.compose_files = getattr(args, 'compose_files', None) or (['deploy/compose.yaml'] + (['deploy/compose.mock.yaml'] if self.values.get('UAP_DATA_MODE') == 'mock' else []) + (['deploy/compose.banking.yaml'] if getattr(args, 'banking', False) or self.values.get('UAP_DATA_MODE') == 'mock' else []) + (['deploy/compose.pdf.yaml'] if getattr(args, 'pdf', False) else []) + (['deploy/compose.query.yaml'] if getattr(args, 'governed_query', False) else []) + (['deploy/compose.production.yaml'] if getattr(args, 'production', False) else []) + (['deploy/compose.egress.yaml'] if getattr(args, 'egress', False) else []) + (['deploy/compose.external-s3.yaml'] if getattr(args, 'external_s3', False) else []) + (['deploy/compose.observability.yaml'] if getattr(args, 'observability', False) else []) + (['deploy/compose.production-observability.yaml'] if getattr(args, 'observability', False) and getattr(args, 'production', False) else []) + ([MULTI_HOST] if getattr(args, 'multi_host', False) else []) + (['deploy/compose.recovery.yaml'] if getattr(args, 'recovery', False) else []))
        if getattr(args, 'worker_host', False) and not getattr(args, 'compose_files', None):
            if any(getattr(args, flag, False) for flag in ('banking', 'pdf', 'governed_query', 'production', 'egress', 'external_s3', 'observability', 'recovery', 'multi_host')):
                fail('--worker-host takes no other mode flags; a secondary host runs only the standard Worker')
            self.compose_files = [WORKER_HOST]
        validate_deployment(self.values, self.compose_files, self.root)
        if MULTI_HOST in self.compose_files or self.compose_files == [WORKER_HOST]:
            materialize_cluster_tls(self.values, self.secrets_dir)
        self.base = self.compose_base(self.root, self.compose_files)
        run(['docker', 'info', '--format', '{{.ServerVersion}}'])
        run(self.base + ['--profile', 'maintenance', 'config', '--quiet'])
    def compose_base(self, root, files):
        base = ['docker', 'compose', '--project-name', self.project, '--env-file', self.env_path]
        for filename in files:
            if filename not in COMPOSE_FILES:
                fail('Unsupported Compose manifest file')
            base += ['-f', safe_path(root, filename)]
        return base
    def compose(self, args, **kwargs):
        return run(self.base + args, **kwargs)
    def images(self):
        return sorted(set(self.compose(['--profile', 'maintenance', 'config', '--images'], output=True).splitlines()))
    def inspect_images(self):
        records = []
        for ref in self.images():
            info = json.loads(run(['docker', 'image', 'inspect', ref], output=True))[0]
            records.append({'reference': ref, 'id': info['Id'], 'repoDigests': info.get('RepoDigests') or [], 'os': info['Os'], 'architecture': info['Architecture'], 'variant': info.get('Variant', ''), 'size': info['Size']})
        return records
    def container(self, service):
        cid = self.compose(['ps', '--all', '--quiet', service], output=True)
        if not cid or '\n' in cid:
            fail('Expected exactly one container for ' + service)
        return cid
    def volume(self, key):
        names = run(['docker', 'volume', 'ls', '--quiet', '--filter', 'label=com.docker.compose.project=' + self.project, '--filter', 'label=com.docker.compose.volume=' + key], output=True).splitlines()
        if len(names) != 1:
            fail('Expected one persistent volume for ' + key)
        return names[0]
    def tool_image(self):
        info = json.loads(self.compose(['--profile', 'maintenance', 'config', '--format', 'json'], output=True))
        return info['services']['volume-tools']['image']
    def multi_host(self):
        return MULTI_HOST in self.compose_files
    def external_storage(self):
        return 'deploy/compose.external-s3.yaml' in self.compose_files
    def data_volumes(self):
        # With external storage the objects live in the customer's S3; it is backed up and versioned by the customer.
        volumes = [v for v in DATA_VOLUMES if not (v == 'minio-data' and self.external_storage())]
        return volumes + (['banking-mock-data'] if self.values.get('UAP_DATA_MODE') == 'mock' else [])
    def require_frozen(self):
        for service in ('core', 'worker', 'temporal-worker'):
            info = json.loads(run(['docker', 'inspect', self.container(service)], output=True))[0]
            variables = dict(line.split('=', 1) for line in info.get('Config', {}).get('Env', []) if '=' in line)
            if variables.get('UAP_EXTERNAL_WRITES_FROZEN') != 'true':
                fail('External writes must be hard-frozen in every running Core/Worker before maintenance; recreate those services with UAP_EXTERNAL_WRITES_FROZEN=true')
            for key in ('UAP_ENVIRONMENT_ID', 'UAP_DATA_MODE'):
                if variables.get(key) != self.values.get(key):
                    fail('Container environment differs from the selected environment file: ' + service + ' ' + key)

def write_manifest(root, metadata):
    files = {}
    for path in sorted(root.rglob('*')):
        if is_link(path):
            fail('Symlinks are not allowed in an archive')
        if path.is_file() and path != root / 'manifest.json':
            files[path.relative_to(root).as_posix()] = {'sha256': digest(path), 'bytes': path.stat().st_size}
    metadata.update({'formatVersion': 1, 'createdAt': datetime.now(timezone.utc).isoformat(), 'files': files})
    (root / 'manifest.json').write_text(json.dumps(metadata, indent=2) + '\n', encoding='utf-8')
    os.chmod(root / 'manifest.json', 0o600)

def verify_bundle(value, expected=None):
    raw = Path(value).expanduser().absolute()
    if is_link(raw):
        fail('Bundle root must not be a link')
    root = raw.resolve(strict=True)
    if not root.is_dir() or is_link(root / 'manifest.json'):
        fail('Invalid bundle directory')
    data = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
    if data.get('formatVersion') != 1 or (expected and data.get('type') != expected):
        fail('Unsupported manifest type or version')
    actual = set()
    for item in root.rglob('*'):
        if is_link(item):
            fail('Symlinks are not accepted in bundles')
        if item.is_file() and item != root / 'manifest.json':
            actual.add(item.relative_to(root).as_posix())
    if actual != set(data.get('files', {})):
        fail('Bundle files differ from manifest')
    for relative, record in data['files'].items():
        item = safe_path(root, relative)
        if not item.is_file() or item.stat().st_size != record['bytes'] or digest(item) != record['sha256']:
            fail('Checksum or size mismatch: ' + relative)
    return root, data

def check_arch(images):
    system = json.loads(run(['docker', 'info', '--format', '{{json .}}'], output=True))
    aliases = {'x86_64': 'amd64', 'aarch64': 'arm64'}
    arch = aliases.get(system['Architecture'], system['Architecture'])
    for info in images:
        if info['os'] != system['OSType'] or info['architecture'] != arch:
            fail('Image architecture differs from Docker host: ' + info['reference'])

def copy_configs(output, source=ROOT):
    for folder in ('deploy', 'scripts', ''):
        base = source / folder if folder else source
        names = {'deploy': CONFIG_DEPLOY_FILES, 'scripts': CONFIG_SCRIPT_FILES, '': CONFIG_ROOT_FILES}[folder]
        for relative in sorted(names):
            item = safe_path(base, relative)
            if not item.exists():
                continue  # Older verified releases can omit newer optional files.
            if is_link(item) or not item.resolve().is_relative_to(base.resolve()):
                fail('Deployment configuration must not contain links outside its source directory')
            if not item.is_file():
                fail('Expected a regular deployment configuration file')
            destination = output / folder / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, destination)

def copy_inventory(value, output):
    source = Path(value).expanduser().resolve(strict=True)
    if not source.is_dir() or is_link(source):
        fail('License inventory must be a verified regular directory')
    if any(is_link(item) for item in source.rglob('*')):
        fail('License inventories must not contain linked inputs')
    hashes = json.loads(safe_path(source, 'SHA256.json').read_text(encoding='utf-8'))
    if not {'sbom.cdx.json', 'license-inventory.json'}.issubset(hashes):
        fail('Inventory must contain CycloneDX SBOM, license inventory and SHA256.json')
    actual = {p.relative_to(source).as_posix() for p in source.rglob('*') if p.is_file() and p != source / 'SHA256.json'}
    if actual != set(hashes):
        fail('Inventory contents differ from its exact hash manifest')
    for relative, expected in hashes.items():
        item = safe_path(source, relative)
        if digest(item) != expected:
            fail('Inventory checksum mismatch: ' + relative)
    bom = json.loads(safe_path(source, 'sbom.cdx.json').read_text(encoding='utf-8'))
    if bom.get('bomFormat') != 'CycloneDX' or not bom.get('components'):
        fail('Empty or invalid CycloneDX inventory')
    destination = output / 'inventory'
    destination.mkdir(mode=0o700)
    for relative in sorted(actual | {'SHA256.json'}):
        target = safe_path(destination, relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(safe_path(source, relative), target)

def qualification(path, images):
    # Verification of the evidence report is implemented in the same release tool.
    import importlib.util
    spec = importlib.util.spec_from_file_location('uap_release_gate', ROOT / 'scripts' / 'release-gate.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    report = module.verify_report(path)
    ready = module.READY_KEY[report['kind']]  # platform (ADR 0006) or banking-mock profile
    if report.get(ready) is not True:
        fail('Mandatory release gate evidence has not passed (' + ready + ' is false)')
    actual = {record['id'] for record in images}
    if set(report.get('imageIds', [])) != actual:
        fail('Qualification report does not cover the exact exported image IDs')
    return report

def copy_qualification(value, output):
    source = Path(value).resolve(strict=True)
    data = json.loads(source.read_text(encoding='utf-8'))
    destination = output / 'qualification'
    destination.mkdir(mode=0o700)
    for relative in sorted(set(data['files']) | {source.name}):
        item = safe_path(source.parent,relative)
        target = safe_path(destination,relative)
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(item,target)

# Platform-built images get a tag of their own release when a bundle is exported, so the images of two releases can
# coexist on one host and a rollback finds the previous release's images without importing them again.
PLATFORM_IMAGE = re.compile(r'uap/[a-z0-9][a-z0-9._-]*:[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}')
RELEASE_TAG = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}')

def platform_version(root=ROOT):
    path = Path(root) / 'VERSION'
    value = path.read_text(encoding='utf-8').strip() if path.is_file() else ''
    if not re.fullmatch(r'\d+\.\d+\.\d+(?:[.-][0-9A-Za-z.-]+)?', value):
        fail('platform/VERSION must hold a release version such as 1.0.0')
    return value

def release_tag(args, report, root=ROOT):
    """Explicit --release-tag, else <VERSION>-<tested source digest> (release) or <VERSION>-candidate-<UTC time>."""
    if getattr(args, 'release_tag', None):
        tag = args.release_tag
    elif report:
        source = str(report.get('sourceDigest') or '')
        if not re.fullmatch(r'[0-9a-f]{12,64}', source):
            fail('The qualification report carries no source digest to name the release; pass --release-tag')
        tag = platform_version(root) + '-' + source[:12]
    else:
        tag = platform_version(root) + '-candidate-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    if not RELEASE_TAG.fullmatch(tag):
        fail('Release tag may use letters, digits, underscore, period and hyphen (at most 128 characters)')
    return tag

def retag_compose(text, mapping):
    """Replace exact platform image references (JSON or YAML Compose text); nothing else changes."""
    for old, new in mapping.items():
        text = re.sub(r'(?<![\w/.:-])' + re.escape(old) + r'(?![\w.:-])', new, text)
    return text

def export_images(docker, args):
    images = docker.inspect_images()  # Fail before creating output if any image is absent.
    check_arch(images)
    if 'deploy/compose.recovery.yaml' in docker.compose_files:
        fail('Do not export a recovery-only deployment as a release')
    candidate = args.command == 'images-export-candidate'
    report = None if candidate else qualification(args.qualification, images)
    if report and report.get('dataMode') != docker.values.get('UAP_DATA_MODE'):
        fail('Qualification data mode differs from this release')
    tag = release_tag(args, report, docker.root)
    mapping = {r['reference']: r['reference'].rsplit(':', 1)[0] + ':' + tag for r in images if PLATFORM_IMAGE.fullmatch(r['reference'])}
    output = new_output(args.output)
    copy_configs(output, docker.root)
    for old, new in mapping.items():
        run(['docker', 'tag', old, new])
    for compose_file in sorted((output / 'deploy').glob('compose*.yaml')):
        compose_file.write_text(retag_compose(compose_file.read_text(encoding='utf-8'), mapping), encoding='utf-8')
    images = [dict(record, reference=mapping.get(record['reference'], record['reference'])) for record in images]
    bundled = set(run(docker.compose_base(output, docker.compose_files) + ['--profile', 'maintenance', 'config', '--images'], output=True).splitlines())
    if bundled != {record['reference'] for record in images}:
        fail('Bundle Compose images differ from the exported release images')
    copy_inventory(args.inventory, output)
    if report:
        copy_qualification(args.qualification,output)
        if digest(output/'inventory/SHA256.json') != digest(Path(args.qualification).parent/'inventory/SHA256.json'):
            fail('Export inventory differs from the exact qualified inventory')
    run(['docker', 'image', 'save', '--output', output / 'images.tar'] + [r['reference'] for r in images])
    write_manifest(output, {'type': 'uap-offline-candidate-images' if candidate else 'uap-offline-images', 'version': platform_version(docker.root), 'releaseTag': tag, 'classification':'NOT_QUALIFIED_FOR_RELEASE' if candidate else 'QUALIFIED_PLATFORM_RELEASE' if report.get('kind') == 'PLATFORM_RELEASE_QUALIFICATION' else 'QUALIFIED_SYNTHETIC_MOCK_SCOPE', 'releaseGateProfile': None if candidate else report.get('profile', 'banking-mock'), 'releaseEligible':not candidate, 'images': images, 'composeFiles': docker.compose_files, 'dataMode':docker.values['UAP_DATA_MODE'], 'environmentId':docker.values['UAP_ENVIRONMENT_ID'], 'qualificationPath':None if candidate else 'qualification/'+Path(args.qualification).name, 'qualificationSha256':None if candidate else digest(output / 'qualification' / Path(args.qualification).name), 'inventorySha256':digest(output/'inventory/SHA256.json'), 'secretsIncluded': False, 'authenticity': 'Checksums detect corruption only; distribute manifest through a trusted channel'})
    print('Offline candidate created for deferred installation exercises; releaseEligible=false.' if candidate else 'Qualified Mock offline image bundle created. Credentials are excluded; preserve manifest authenticity through the trusted distribution channel.')

def import_images(docker, args):
    candidate = bool(args.candidate)
    root, data = verify_bundle(args.bundle, 'uap-offline-candidate-images' if candidate else 'uap-offline-images')
    validate_deployment(docker.values, data.get('composeFiles', ['deploy/compose.yaml']), root)
    if data.get('dataMode') != docker.values.get('UAP_DATA_MODE'):
        fail('Release mock/live mode differs from the target environment')
    if not (root/'inventory/sbom.cdx.json').is_file() or data.get('inventorySha256') != digest(root/'inventory/SHA256.json'):
        fail('Imported image archive lacks the exact dependency inventory')
    if not candidate:
        report_path = safe_path(root,data.get('qualificationPath','qualification/release-gate.json'))
        if data.get('qualificationSha256') != digest(report_path):
            fail('Release lacks its required qualification evidence')
        qualification(report_path,data['images'])
        if digest(root/'inventory/SHA256.json') != digest(report_path.parent/'inventory/SHA256.json'):
            fail('Released inventory differs from its qualified inventory')
    elif data.get('releaseEligible') is not False:
        fail('Candidate archive must explicitly remain ineligible for release')
    if data.get('inventorySha256') != digest(root/'inventory/SHA256.json'):
        fail('Released inventory differs from its qualified inventory')
    check_arch(data['images'])
    run(['docker', 'image', 'load', '--input', root / 'images.tar'])
    for expected in data['images']:
        found = json.loads(run(['docker', 'image', 'inspect', expected['reference']], output=True))[0]
        if found['Id'] != expected['id'] or found['Architecture'] != expected['architecture'] or found['Os'] != expected['os']:
            fail('Loaded image identity mismatch')
    print('Images imported and IDs verified. Services were not started.')

def archive_volume(image, volume, output, filename):
    run(['docker', 'run', '--rm', '--network', 'none', '--cap-drop', 'ALL', '--cap-add', 'DAC_READ_SEARCH', '--security-opt', 'no-new-privileges:true', '--mount', 'type=volume,src=' + volume + ',dst=/source,readonly', '--mount', 'type=bind,src=' + str(output) + ',dst=/backup', image, 'sh', '-ec', 'umask 077; tar -C /source -czf /backup/' + filename + ' .'])

def require_quiescent_volumes(volumes):
    # Includes manually started containers, not just the known Compose writers.
    for volume in volumes:
        if run(['docker', 'ps', '--quiet', '--filter', 'volume=' + volume], output=True):
            fail('A persistent data volume is still mounted by a running container; stop it before creating a consistent backup')

def worker_sqlite_inventory(path):
    """Verify complete SQLite families from a frozen volume, including SkillPlan WAL.

    All integrity reads occur against disposable copies. Never checkpoint or copy
    an active database while its writer can still mutate the volume.
    """
    databases = []
    with tarfile.open(path, 'r:gz') as archive, tempfile.TemporaryDirectory(prefix='.worker-sqlite-', dir=path.parent) as scratch:
        files = [item for item in archive if item.isfile()]
        entries = {str(PurePosixPath(item.name)): item for item in files}
        if len(entries) != len(files):
            fail('Worker database archive contains duplicate file paths')
        main_files = sorted(name for name in entries if name.endswith(('.sqlite', '.sqlite3', '.db')))
        for name in main_files:
            member = entries[name]
            with archive.extractfile(member) as source:
                if source.read(16) != b'SQLite format 3\x00':
                    fail('Worker database archive contains an invalid SQLite header')
            record = {'path': name, 'sidecars': []}
            local = safe_path(Path(scratch), name)
            local.parent.mkdir(parents=True, exist_ok=True)
            for part in (name, name + '-wal', name + '-shm', name + '-journal'):
                if part not in entries:
                    continue
                target = safe_path(Path(scratch), part)
                with archive.extractfile(entries[part]) as source, target.open('wb') as output:
                    shutil.copyfileobj(source, output)
                os.chmod(target, 0o600)
                metadata = {'path': part, 'sha256': digest(target), 'size': target.stat().st_size}
                if part == name:
                    record.update(sha256=metadata['sha256'], size=metadata['size'])
                else:
                    record['sidecars'].append(metadata)
            try:
                # Disposable family may replay a hot rollback journal or WAL.
                database = sqlite3.connect(local)
                try:
                    if database.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                        fail('Worker SQLite integrity check failed; backup cannot be treated as restorable')
                finally:
                    database.close()
            except sqlite3.DatabaseError as error:
                raise RuntimeError('Worker SQLite family could not be recovered from the frozen archive') from error
            record['integrity'] = 'ok'
            databases.append(record)
        for name in entries:
            if name.endswith(('-wal', '-shm', '-journal')) and name.rsplit('-', 1)[0] not in entries:
                fail('Worker archive contains an orphan SQLite sidecar; preserve the complete database family')
    return {'schemaVersion': '1.0', 'strategy': 'writers-stopped-complete-volume',
            'databases': databases,
            'skillPlanJournal': 'present' if any(PurePosixPath(item['path']).name == 'skill-plans.sqlite3' for item in databases) else 'not_created'}

def database_inventory(docker):
    postgres = docker.container('postgres')
    sql = """SELECT json_build_object(
      'unknownEffects',(SELECT count(*) FROM agent_runs WHERE status='UNKNOWN_EFFECT'),
      'activeJobs',(SELECT count(*) FROM execution_jobs WHERE state='ACTIVE'),
      'uncertainChanges',(SELECT count(*) FROM change_requests WHERE status IN ('EXECUTING','RECONCILIATION_REQUIRED')),
      'pendingChanges',(SELECT count(*) FROM change_requests WHERE status IN ('APPROVED','EXECUTING','RECONCILIATION_REQUIRED')),
      'packageCount',(SELECT count(*) FROM domain_packages),
      'objectCount',(SELECT count(*) FROM business_objects),
      'snapshotCount',(SELECT count(*) FROM data_snapshots),
      'snapshotDigest',(SELECT md5(coalesce(string_agg(id||':'||digest,',' ORDER BY id),'')) FROM data_snapshots),
      'artifactCount',(SELECT count(*) FROM report_artifacts),
      'artifactDigest',(SELECT md5(coalesce(string_agg(id||':'||digest,',' ORDER BY id),'')) FROM report_artifacts),
      'harnessSessionCount',(SELECT count(*) FROM harness_sessions),
      'channelDigest',(SELECT md5(coalesce(string_agg(tenant_id||'/'||id||':'||revision||':'||status,',' ORDER BY tenant_id,id),'')) FROM agent_channels),
      'agentSessionCount',(SELECT count(*) FROM agent_sessions),
      'agentSessionDigest',(SELECT md5(coalesce(string_agg(id||':'||revision,',' ORDER BY id),'')) FROM agent_sessions),
      'agentTurnCount',(SELECT count(*) FROM agent_turns),
      'agentTurnDigest',(SELECT md5(coalesce(string_agg(session_id||'/'||client_turn_id||':'||digest||':'||status,',' ORDER BY session_id,client_turn_id),'')) FROM agent_turns),
      'allRuns',(SELECT count(*) FROM agent_runs));"""
    result = json.loads(run(['docker', 'exec', '-i', postgres, 'psql', '-X', '-q', '-t', '-A', '-U', 'uap_admin', '-d', 'uap', '-v', 'ON_ERROR_STOP=1'], stdin=sql.encode('utf-8'), output=True))
    result.update(worker_state_inventory(postgres))
    return result

WORKER_STATE_SQL = """SELECT json_build_object(
      'workerStateStores',(SELECT count(*) FROM worker_state_imports WHERE store NOT LIKE 'workbench:%'),
      'workbenchTenantSchemas',(SELECT count(*) FROM worker_state_imports WHERE store LIKE 'workbench:%'),
      'harnessRunCount',(SELECT count(*) FROM harness_runs),
      'harnessEventDigest',(SELECT md5(coalesce(string_agg(sequence::text||':'||thread_id||':'||md5(payload),',' ORDER BY sequence),'')) FROM harness_events),
      'skillInvocationCount',(SELECT count(*) FROM skill_invocations),
      'skillStepDigest',(SELECT md5(coalesce(string_agg(invocation_id||'/'||step_id||':'||output_digest,',' ORDER BY invocation_id,step_id),'')) FROM skill_steps),
      'actionReceiptDigest',(SELECT md5(coalesce(string_agg(k||':'||status,',' ORDER BY k),'')) FROM actions));"""

def worker_state_inventory(postgres):
    """Worker state in PostgreSQL (uap_worker); empty for deployments from before it existed."""
    exists = run(['docker', 'exec', '-i', postgres, 'psql', '-X', '-q', '-t', '-A', '-U', 'uap_admin', '-d', 'uap', '-c',
                  "SELECT count(*) FROM pg_database WHERE datname='uap_worker'"], output=True).strip()
    if exists != '1':
        return {}
    tables = run(['docker', 'exec', '-i', postgres, 'psql', '-X', '-q', '-t', '-A', '-U', 'uap_admin', '-d', 'uap_worker', '-c',
                  "SELECT count(*) FROM pg_tables WHERE schemaname='public' AND tablename IN ('worker_state_imports','harness_runs','harness_events','skill_invocations','skill_steps','actions')"],
                 output=True).strip()
    if tables != '6':
        return {}
    return json.loads(run(['docker', 'exec', '-i', postgres, 'psql', '-X', '-q', '-t', '-A', '-U', 'uap_admin', '-d', 'uap_worker', '-v', 'ON_ERROR_STOP=1'],
                          stdin=WORKER_STATE_SQL.encode('utf-8'), output=True))

def require_remote_workers_stopped(postgres):
    """With this host's writers stopped, any session on the Worker databases comes from a secondary host, which can still
    write worker-data on the shared NFS share. Their pools hold a connection while the process runs."""
    count = run(['docker', 'exec', '-i', postgres, 'psql', '-X', '-q', '-t', '-A', '-U', 'uap_admin', '-d', 'uap', '-c',
                 "SELECT count(*) FROM pg_stat_activity WHERE datname IN ('uap_worker','uap_knowledge') AND pid <> pg_backend_pid()"],
                output=True).strip()
    if count != '0':
        fail('Workers on secondary hosts still hold ' + count + ' database sessions; stop them first (uapctl down --worker-host on each secondary host), then back up')

def backup(docker, args):
    images = docker.inspect_images()
    tool = docker.tool_image()
    docker.require_frozen()
    volumes = {key: docker.volume(key) for key in docker.data_volumes() + ['postgres-data']}
    postgres = docker.container('postgres')
    output = new_output(args.output)
    running = docker.compose(['ps', '--status', 'running', '--services'], output=True).splitlines()
    active_writers = [s for s in WRITERS if s in running]
    if active_writers:
        docker.compose(['stop'] + active_writers)
    require_quiescent_volumes([volumes[key] for key in docker.data_volumes()])
    if docker.multi_host():
        require_remote_workers_stopped(postgres)
    inventory = database_inventory(docker)
    (output / 'recovery-state.json').write_text(json.dumps(inventory, indent=2) + '\n', encoding='utf-8')
    # On failure writers deliberately remain stopped; never restart an inconsistent set.
    with (output / 'postgres.sql').open('wb') as stream:
        run(['docker', 'exec', postgres, 'pg_dumpall', '--clean', '--if-exists', '-U', 'uap_admin'], stdout=stream)
    os.chmod(output / 'postgres.sql', 0o600)
    for key in docker.data_volumes():
        archive_volume(tool, volumes[key], output, key + '.tgz')
        validate_tar(output / (key + '.tgz'))
    worker_sqlite = worker_sqlite_inventory(output / 'worker-data.tgz')
    copy_configs(output, docker.root)
    write_manifest(output, {'type': 'uap-backup', 'backupId': output.name, 'project': docker.project, 'images': images, 'composeFiles': docker.compose_files, 'dataVolumes':docker.data_volumes(), 'objectStorage': {'mode': 'external', 'endpoint': docker.values.get('UAP_S3_ENDPOINT'), 'bucket': docker.values.get('UAP_S3_BUCKET', 'uap-assets'), 'included': False, 'note': "Objects are not in this backup. Restore the customer's bucket (versioning) to the same point in time as this database dump."} if docker.external_storage() else {'mode': 'built-in', 'included': True}, 'workerSqlite':worker_sqlite, 'dataMode':docker.values['UAP_DATA_MODE'], 'environmentId':docker.values['UAP_ENVIRONMENT_ID'], 'envSha256': digest(docker.env_path), 'previouslyRunningServices': running, 'writersStopped': True, 'externalWritesFrozen':True, 'reconciliationRequired':bool(inventory['unknownEffects'] or inventory['activeJobs'] or inventory['uncertainChanges']), 'sensitive': 'Database dump includes password hashes and business data. Encrypt and copy off-host.'})
    if docker.external_storage():
        print("External object storage: objects are NOT in this backup. Snapshot or version the customer's bucket at the same point in time.")
    print('Backup completed and writers remain stopped. Encrypt/copy off-host, then explicitly restart the recorded services.')

def validate_tar(path):
    with tarfile.open(path, 'r:gz') as archive:
        for item in archive:
            name = PurePosixPath(item.name)
            if name.is_absolute() or '..' in name.parts or item.issym() or item.islnk() or item.isdev() or '\\' in item.name:
                fail('Unsafe persistent-volume archive entry')

def restore(docker, args):
    root, data = verify_bundle(args.bundle, 'uap-backup')
    docker.root = root
    docker.compose_files = data.get('composeFiles', ['deploy/compose.yaml'])
    if docker.compose_files == [WORKER_HOST]:
        fail('Restore runs on the main host with its backup; a secondary host has no data of its own')
    # A restore always lands in a new project on this host: worker-data is restored into a local volume, never onto the
    # live NFS share. Move it to a new share and add --multi-host again once recovery is accepted.
    docker.compose_files = [name for name in docker.compose_files if name != MULTI_HOST]
    if 'deploy/compose.recovery.yaml' not in docker.compose_files:
        docker.compose_files = docker.compose_files + ['deploy/compose.recovery.yaml']
    validate_deployment(docker.values, docker.compose_files, root)
    docker.base = docker.compose_base(root, docker.compose_files)
    docker.compose(['--profile', 'maintenance', 'config', '--quiet'])
    if args.confirm_backup != data['backupId']:
        fail('Use --confirm-backup with the exact verified backup ID')
    if docker.project == data['project']:
        fail('Restore requires a different, new Compose project')
    if digest(docker.env_path) != data['envSha256']:
        fail('Restore requires the original credential file; use --project to select a new target')
    if data.get('dataMode') != docker.values.get('UAP_DATA_MODE') or data.get('environmentId') != docker.values.get('UAP_ENVIRONMENT_ID') or data.get('externalWritesFrozen') is not True:
        fail('Restore must retain the exact environment identity, source mode and frozen backup boundary')
    data_volumes = docker.data_volumes()
    if data.get('dataVolumes') == [volume for volume in data_volumes if volume not in LATER_VOLUMES]:
        data_volumes = data['dataVolumes']
    if data.get('dataVolumes') != data_volumes:
        fail('Backup persistent volumes differ from this environment; Mock SQLite/WAL must not be omitted')
    if docker.compose(['ps', '--all', '--quiet'], output=True):
        fail('Target project already has containers')
    existing = run(['docker', 'volume', 'ls', '--quiet', '--filter', 'label=com.docker.compose.project=' + docker.project], output=True)
    if existing:
        fail('Target project already has volumes; no overwrite permitted')
    for key in data_volumes:
        validate_tar(root / (key + '.tgz'))
    restored_sqlite = worker_sqlite_inventory(root / 'worker-data.tgz')
    if data.get('workerSqlite') is not None and data['workerSqlite'] != restored_sqlite:
        fail('Worker SQLite database or WAL inventory differs from the exact verified backup')
    check_arch(data['images'])
    for expected in data['images']:
        actual = json.loads(run(['docker', 'image', 'inspect', expected['reference']], output=True))[0]
        if actual['Id'] != expected['id']:
            fail('Restore image differs from the backup; import the matching offline bundle first')
    for key in data_volumes + ['postgres-data']:
        name = docker.project + '_' + key
        if subprocess.run(['docker', 'volume', 'inspect', name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            fail('Target volume name already exists; no overwrite permitted')
    for key in data_volumes + ['postgres-data']:
        run(['docker', 'volume', 'create', '--label', 'com.docker.compose.project=' + docker.project, '--label', 'com.docker.compose.volume=' + key, docker.project + '_' + key])
    config = json.loads(docker.compose(['--profile', 'maintenance', 'config', '--format', 'json'], output=True))
    image = config['services']['postgres']['image']
    temporary = docker.project + '-restore-bootstrap'
    suffix = secrets.token_hex(6)
    bootstrap_role = 'uap_restore_' + suffix
    bootstrap_db = 'uap_restore_control_' + suffix
    child_env = dict(os.environ, POSTGRES_PASSWORD=docker.values['UAP_POSTGRES_ADMIN_PASSWORD'])
    # No init-script bind mount. A new bootstrap role permits clean full-cluster logical restore.
    run(['docker', 'run', '-d', '--name', temporary, '--network', 'none', '-e', 'POSTGRES_USER=' + bootstrap_role, '-e', 'POSTGRES_DB=' + bootstrap_db, '-e', 'POSTGRES_PASSWORD', '--mount', 'type=volume,src=' + docker.project + '_postgres-data,dst=/var/lib/postgresql/data', image], env=child_env)
    import time
    ready = False
    for _ in range(60):
        # TCP only: the image's initialization phase runs a temporary server on the Unix socket and then restarts.
        test = subprocess.run(['docker', 'exec', temporary, 'pg_isready', '-h', '127.0.0.1', '-U', bootstrap_role, '-d', bootstrap_db], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if test.returncode == 0:
            ready = True
            break
        time.sleep(1)
    if not ready:
        subprocess.run(['docker', 'stop', temporary], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        fail('Restore PostgreSQL did not become ready; target data retained for diagnosis')
    with (root / 'postgres.sql').open('rb') as stream:
        result = subprocess.run(['docker', 'exec', '-i', temporary, 'psql', '-U', bootstrap_role, '-d', bootstrap_db, '-v', 'ON_ERROR_STOP=1'], stdin=stream, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if result.returncode:
            subprocess.run(['docker', 'stop', temporary], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            detail = (result.stderr.decode('utf-8', 'replace').strip().splitlines() or ['no error output'])[-1][:300]
            fail('Database restore failed; target remains stopped for diagnosis: ' + detail)
    sql = ('ALTER DATABASE template0 OWNER TO uap_admin; ALTER DATABASE template1 OWNER TO uap_admin; ALTER ROLE ' + bootstrap_role + ' NOLOGIN PASSWORD NULL;').encode('ascii')
    try:
        run(['docker', 'exec', '-i', temporary, 'psql', '-U', 'uap_admin', '-d', 'postgres', '-v', 'ON_ERROR_STOP=1'], stdin=sql)
    finally:
        run(['docker', 'stop', temporary])
    run(['docker', 'rm', temporary])  # Only this script-created, stopped bootstrap container.
    tool = docker.tool_image()
    for key in data_volumes:
        run(['docker', 'run', '--rm', '--network', 'none', '--security-opt', 'no-new-privileges:true', '--mount', 'type=volume,src=' + docker.project + '_' + key + ',dst=/target', '--mount', 'type=bind,src=' + str(root) + ',dst=/backup,readonly', tool, 'sh', '-ec', 'tar -C /target -xzf /backup/' + key + '.tgz'])
    if MULTI_HOST in data.get('composeFiles', []):
        print('Cross-host backup restored as a single-host project: worker-data is in a local volume, not on the NFS share.')
    print('Restore completed into the new project. Services remain stopped. Start only with the archived Compose files AND compose.recovery.yaml; Core and Workers are hard-frozen. Reconcile source effects and validate recovery before removing this overlay or switching traffic. The bootstrap role remains NOLOGIN.')

def recovery_check(docker, args):
    root, data = verify_bundle(args.bundle, 'uap-backup')
    if data.get('environmentId') != docker.values['UAP_ENVIRONMENT_ID'] or data.get('dataMode') != docker.values['UAP_DATA_MODE']:
        fail('Recovery check must target the same logical environment and mode')
    if docker.project == data['project']:
        fail('Recovery validation must use the new restored project')
    docker.require_frozen()
    actual = database_inventory(docker)
    baseline = json.loads((root / 'recovery-state.json').read_text(encoding='utf-8'))
    checks = {key:actual.get(key) == baseline.get(key) for key in ('packageCount', 'objectCount', 'snapshotCount', 'snapshotDigest', 'artifactCount', 'artifactDigest', 'harnessSessionCount')}
    # Agent invocation tables (Core V28); backups taken before these checks existed carry no baseline for them.
    checks.update({key:actual.get(key) == baseline[key] for key in LATER_RECOVERY_CHECKS if key in baseline})
    checks['noUnknownEffects'] = actual['unknownEffects'] == 0
    checks['noActiveJobs'] = actual['activeJobs'] == 0
    checks['noUncertainChanges'] = actual['uncertainChanges'] == 0
    output = new_output(args.output)
    report = {'kind':'RECOVERY_DATABASE_CHECK', 'project':docker.project, 'environmentId':docker.values['UAP_ENVIRONMENT_ID'], 'dataMode':docker.values['UAP_DATA_MODE'], 'backupManifestSha256':digest(root / 'manifest.json'), 'checks':checks, 'actual':actual, 'passed':all(checks.values()), 'externalWritesFrozen':True, 'trafficSwitched':False, 'scope':'Database counts/digests and global uncertainty only; restore drill must separately exercise checkpoint restart, artifact/knowledge downloads, tenant denial, source reconciliation and encrypted credential readability'}
    (output / 'recovery-check.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    write_manifest(output, {'type':'uap-recovery-check'})
    if not report['passed']:
        fail('Recovery database checks failed or source effects still require reconciliation; evidence preserved and writes remain frozen')
    print('Recovery database checks passed within their stated scope. External writes remain frozen; no traffic switched.')

def upgrade_check(docker, args):
    _, backup_data = verify_bundle(args.bundle, 'uap-backup')
    if backup_data.get('project') != docker.project:
        fail('Backup belongs to another project')
    if not same_selection(backup_data.get('composeFiles', ['deploy/compose.yaml']), docker.compose_files):
        fail('Select the same deployment modes as the verified backup')
    if not args.schema_compatibility_reviewed:
        fail('Review migration and rollback compatibility, then provide --schema-compatibility-reviewed')
    images = docker.inspect_images()
    if backup_data.get('externalWritesFrozen') is not True or backup_data.get('reconciliationRequired') is not False:
        fail('Upgrade requires a frozen, quiesced backup with all uncertain source effects reconciled')
    check_arch(images)
    free = shutil.disk_usage(Path(args.bundle).resolve()).free
    if free < 5 * 1024 ** 3:
        fail('Less than 5 GiB free on backup filesystem; resolve space before upgrade')
    states = docker.compose(['ps', '--all', '--format', 'json'], output=True)
    print(json.dumps({'preflight': 'PASSED_LOCAL_CHECKS_ONLY', 'project': docker.project, 'backupId': backup_data['backupId'], 'freeBytes': free, 'containerStates': states, 'requires': 'Business capability regression and migration compatibility review; this command does not apply an upgrade'}, indent=2))

# Site overlays describe the customer's environment (network, storage), not the release: a release exported without them
# can upgrade a deployment that uses them. --pdf, --governed-query and --production select different images and must match.
SITE_OVERLAYS = {'deploy/compose.egress.yaml', 'deploy/compose.external-s3.yaml', 'deploy/compose.observability.yaml', 'deploy/compose.production-observability.yaml', 'deploy/compose.multi-host.yaml'}

BANKING_OVERLAY = 'deploy/compose.banking.yaml'

def same_selection(recorded, current):
    """The current command selects the recorded deployment modes; it may add the banking extension, which deployments
    recorded before the extension became a separate module (and mock deployments) ran inside the Core image."""
    return [name for name in current if name != BANKING_OVERLAY or name in recorded] == list(recorded)

def same_release_modes(release_files, deployment_files):
    """The release selects the same images as the deployment. The banking extension may be added at an upgrade:
    deployments from before it became a separate module ran banking inside the standard Core image."""
    strip = lambda files: [name for name in files if name not in SITE_OVERLAYS and name != BANKING_OVERLAY]
    if BANKING_OVERLAY in deployment_files and BANKING_OVERLAY not in release_files:
        return False  # never drop an installed extension silently
    return strip(release_files) == strip(deployment_files)

def is_drill(docker):
    """Drill deployments carry a complete `drill` segment in both the Compose project and the environment ID."""
    segment = r'(?:^|[-_])drill(?:$|[-_])'
    return bool(re.search(segment, docker.project or '')) and bool(re.search(segment, docker.values.get('UAP_ENVIRONMENT_ID', '')))

def upgrade(docker, args):
    drill = bool(getattr(args, 'drill', False))
    if drill and not is_drill(docker):
        fail('--drill is only accepted for deployments whose project and UAP_ENVIRONMENT_ID both contain a drill segment')
    backup_root, backup_data = verify_bundle(args.backup, 'uap-backup')
    # A drill exercises the real upgrade path with a candidate bundle, so drills need no release qualification.
    release_root, release_data = verify_bundle(args.release, 'uap-offline-candidate-images' if drill else 'uap-offline-images')
    if drill and release_data.get('releaseEligible') is not False:
        fail('Drill upgrades accept only candidate bundles that remain ineligible for release')
    if not args.schema_compatibility_reviewed:
        fail('Review schema and rollback compatibility first')
    if backup_data.get('externalWritesFrozen') is not True or backup_data.get('reconciliationRequired') is not False:
        fail('Upgrade requires a frozen backup without active or uncertain external effects')
    if backup_data['project'] != docker.project or digest(docker.env_path) != backup_data['envSha256']:
        fail('Backup project or credential identity differs from deployment')
    if not same_selection(backup_data.get('composeFiles', ['deploy/compose.yaml']), docker.compose_files):
        fail('Select the same deployment modes as the verified backup')
    if args.confirm_release != digest(release_root / 'manifest.json'):
        fail('Use --confirm-release with the exact release manifest SHA256')
    check_arch(release_data['images'])
    release_files = release_data.get('composeFiles', ['deploy/compose.yaml'])
    if not same_release_modes(release_files, docker.compose_files):
        fail('Release deployment modes differ; select matching --pdf/--governed-query/--production options explicitly')
    for name in docker.compose_files:  # the deployment's own site overlays must ship with the release
        if not safe_path(release_root, name).is_file():
            fail('Release lacks the deployment overlay ' + name)
    if release_data.get('dataMode') != docker.values.get('UAP_DATA_MODE'):
        fail('Release mode differs from current deployment')
    validate_deployment(docker.values, release_files, release_root)
    for expected in release_data['images']:
        actual = json.loads(run(['docker', 'image', 'inspect', expected['reference']], output=True))[0]
        if actual['Id'] != expected['id']:
            fail('Matching release images must be imported before upgrade')
    release_base = docker.compose_base(release_root, release_files)
    run(release_base + ['--profile', 'maintenance', 'config', '--quiet'])
    references = set(run(release_base + ['--profile', 'maintenance', 'config', '--images'], output=True).splitlines())
    if references != {i['reference'] for i in release_data['images']}:
        fail('Release Compose images differ from manifest')
    running = set(docker.compose(['ps', '--status', 'running', '--services'], output=True).splitlines())
    if running.intersection(WRITERS):
        fail('Writers are running; create a fresh quiesced backup before upgrade')
    output = new_output(args.output)
    record = {'type': 'uap-upgrade-checkpoint', 'classification': 'DRILL_NOT_A_RELEASE' if drill else 'RELEASE_UPGRADE', 'project': docker.project, 'backupPath': str(backup_root), 'backupManifestSha256': digest(backup_root / 'manifest.json'), 'releasePath': str(release_root), 'releaseManifestSha256': digest(release_root / 'manifest.json'), 'state': 'PREPARED', 'rollback': 'Restore backup into a new project; validate before switching traffic'}
    (output / 'checkpoint.json').write_text(json.dumps(record, indent=2) + chr(10), encoding='utf-8')
    write_manifest(output, {'type': 'uap-upgrade-checkpoint', 'project': docker.project})
    # Images are checked against the release's own selection above; the deployment keeps its site overlays.
    recovery_base = docker.compose_base(release_root, docker.compose_files + ['deploy/compose.recovery.yaml'])
    run(recovery_base + ['up', '-d', '--no-build', '--pull', 'never'])
    record['state'] = 'STARTED_PENDING_ACCEPTANCE'
    (output / 'checkpoint.json').write_text(json.dumps(record, indent=2) + chr(10), encoding='utf-8')
    write_manifest(output, {'type': 'uap-upgrade-checkpoint', 'project': docker.project})
    print(('DRILL_NOT_A_RELEASE: ' if drill else '') + 'Release started under the mandatory recovery hard-freeze; acceptance and source reconciliation pending. Retain compose.recovery.yaml until recovery is accepted. Backup and original volumes preserved.')

def rollback(docker, args):
    restore(docker, args)
    if args.start_restored:
        docker.compose(['up', '-d', '--no-build', '--pull', 'never'])
        print('Rollback project started; validate and explicitly switch traffic. Original project retained.')

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', required=False)
    parser.add_argument('--project')
    parser.add_argument('--deployment-root', help='Existing source or verified offline release root')
    parser.add_argument('--pdf', action='store_true', help='Include the optional browser-enabled PDF Worker overlay')
    parser.add_argument('--governed-query', action='store_true', help='Include the optional governed-query (WrenAI) Worker overlay (compose.query.yaml); not combinable with --pdf')
    parser.add_argument('--production', action='store_true', help='Include HTTPS gateway and production Keycloak overlay; requires external TLS files')
    parser.add_argument('--external-s3', action='store_true', help="Use the customer's S3-compatible storage (compose.external-s3.yaml) instead of the built-in MinIO")
    parser.add_argument('--banking', action='store_true', help='Include the banking extension (compose.banking.yaml: the core-banking image); always on for mock deployments')
    parser.add_argument('--observability', action='store_true', help='Include traces, metrics, alerts and dashboards (compose.observability.yaml)')
    parser.add_argument('--egress', action='store_true', help='Explicitly attach execution workers to outbound bridge; requires administrator firewall rules')
    parser.add_argument('--recovery', action='store_true', help='Force Core and Workers to reject external writes during restored/upgrade acceptance')
    parser.add_argument('--multi-host', action='store_true', help='Main host of a cross-host deployment (compose.multi-host.yaml): worker-data on NFS, services published on UAP_CLUSTER_BIND_IP, Core also uses UAP_REMOTE_WORKER_URLS')
    parser.add_argument('--worker-host', action='store_true', help='Secondary host: only the Worker (compose.worker-host.yaml) against the main host; config-check, cluster-refresh and offline-import only')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('config-check', help='Validate selected environment and Compose configuration without starting services')
    sub.add_parser('cluster-refresh', help='Cross-host deployments: check the cluster TLS files and apply a new CRL to the running containers')
    export = sub.add_parser('images-export'); export.add_argument('--output', required=True); export.add_argument('--inventory',required=True); export.add_argument('--qualification',required=True,help='Verified release-gate.json from the exact image qualification')
    candidate_export = sub.add_parser('images-export-candidate'); candidate_export.add_argument('--output',required=True); candidate_export.add_argument('--inventory',required=True)
    for exporter in (export, candidate_export):
        exporter.add_argument('--release-tag', help='Tag for the platform images in this bundle (default: <VERSION>-<source digest> or <VERSION>-candidate-<UTC time>)')
    verify = sub.add_parser('verify'); verify.add_argument('--bundle', required=True)
    load = sub.add_parser('images-import'); load.add_argument('--bundle', required=True); load.add_argument('--candidate',action='store_true',help='Explicitly load an unqualified candidate only for isolated deferred installation exercises')
    save = sub.add_parser('backup'); save.add_argument('--output', required=True)
    recover = sub.add_parser('restore'); recover.add_argument('--bundle', required=True); recover.add_argument('--confirm-backup', required=True)
    recover_check = sub.add_parser('recovery-check'); recover_check.add_argument('--bundle', required=True); recover_check.add_argument('--output',required=True)
    upgrade_parser = sub.add_parser('upgrade-check'); upgrade_parser.add_argument('--bundle', required=True); upgrade_parser.add_argument('--schema-compatibility-reviewed', action='store_true')
    apply_upgrade = sub.add_parser('upgrade'); apply_upgrade.add_argument('--backup', required=True); apply_upgrade.add_argument('--release', required=True); apply_upgrade.add_argument('--output', required=True); apply_upgrade.add_argument('--confirm-release', required=True); apply_upgrade.add_argument('--schema-compatibility-reviewed', action='store_true'); apply_upgrade.add_argument('--drill', action='store_true', help='Drill deployments only: accept a candidate bundle; the checkpoint is marked DRILL_NOT_A_RELEASE')
    revert = sub.add_parser('rollback'); revert.add_argument('--bundle', required=True); revert.add_argument('--confirm-backup', required=True); revert.add_argument('--start-restored', action='store_true')
    args = parser.parse_args()
    if args.command == 'verify':
        _, data = verify_bundle(args.bundle)
        print(json.dumps({'verified': True, 'type': data.get('type'), 'files': len(data['files']), 'authenticity': 'Not established by checksum verification'}))
        return
    if not args.env_file:
        fail('--env-file is required for Docker operations')
    if args.worker_host and args.command not in ('config-check', 'images-import', 'cluster-refresh'):
        fail('A secondary host (--worker-host) supports check, cluster-refresh and offline-import; back up, restore and upgrade on the main host')
    if args.command == 'cluster-refresh' and not (args.multi_host or args.worker_host):
        fail('cluster-refresh applies to cross-host deployments: add --multi-host or --worker-host')
    if args.command in ('images-import', 'restore', 'rollback'):
        root, data = verify_bundle(args.bundle, ('uap-offline-candidate-images' if args.candidate else 'uap-offline-images') if args.command == 'images-import' else 'uap-backup')
        args.compose_files = data.get('composeFiles', ['deploy/compose.yaml'])
        for flag, overlay in (('pdf', 'pdf'), ('governed_query', 'query'), ('production', 'production'), ('egress', 'egress')):
            if getattr(args, flag) and 'deploy/compose.' + overlay + '.yaml' not in args.compose_files:
                fail('Explicit mode differs from archived deployment selection: ' + flag)
        args.deployment_root = str(root)
    if args.worker_host and args.command == 'images-import':
        args.worker_host = False  # the bundle's own Compose selection names the images to load
    docker = Docker(args)
    if args.command == 'config-check':
        if docker.multi_host():
            print('UAP_CLUSTER_FINGERPRINT=' + cluster_fingerprint(docker.values) + '  (copy into each secondary host environment file)')
        print('Environment and selected Compose configuration validated. No services started; TLS parsing/handshake and firewall enforcement require runtime acceptance.')
        return
    {'cluster-refresh': cluster_refresh, 'images-export': export_images, 'images-export-candidate':export_images, 'images-import': import_images, 'backup': backup, 'restore': restore, 'recovery-check':recovery_check, 'upgrade-check': upgrade_check, 'upgrade': upgrade, 'rollback': rollback}[args.command](docker, args)

if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, OSError, ValueError, KeyError, tarfile.TarError) as error:
        print('ERROR: ' + str(error), file=sys.stderr)
        raise SystemExit(1)
