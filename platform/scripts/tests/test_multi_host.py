"""Cross-host Workers (2026-12-21): the main host's overlay, the secondary host's Compose file, mutual TLS between hosts
and their deploy checks. Certificates are generated at run time with the openssl command (TEST_ONLY); none is committed."""
import importlib.machinery
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

PLATFORM = Path(__file__).resolve().parents[2]
DEPLOY = PLATFORM / 'deploy'


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    value = importlib.util.module_from_spec(spec)
    loader.exec_module(value)
    return value


deploy_tool = load('multi_host_deploy_tool', PLATFORM / 'scripts' / 'deploy_tool.py')
uapctl = load('multi_host_uapctl', PLATFORM / 'uapctl')
main = json.loads((DEPLOY / 'compose.yaml').read_text(encoding='utf-8'))
overlay = yaml.safe_load((DEPLOY / 'compose.multi-host.yaml').read_text(encoding='utf-8'))
secondary = json.loads((DEPLOY / 'compose.worker-host.yaml').read_text(encoding='utf-8'))
MAIN = '${UAP_CLUSTER_BIND_IP:?required}'
TLS = '?sslmode=verify-full&sslrootcert=/run/uap-cluster/ca.pem&sslcert=/run/uap-cluster/cert.pem&sslkey=/tmp/cluster-key.pem&sslcrl=/run/uap-cluster/crl.pem'
# The only Worker settings that differ on a secondary host: the main host's services, reached through the local TLS
# gateway, and PostgreSQL directly with TLS (verify-full against the main host's address) and this host's certificate.
REMOTE = {'UAP_TEMPORAL_ADDRESS': 'cluster-gateway:7233',
          'UAP_KNOWLEDGE_DSN': 'postgresql://knowledge_app@' + MAIN + ':5432/uap_knowledge' + TLS,
          'UAP_S3_ENDPOINT': '${UAP_WORKER_HOST_S3_ENDPOINT:?required}',
          'UAP_CORE_BASE_URL': 'http://cluster-gateway:8088',
          'UAP_SEMANTIC_BASE_URL': 'http://cluster-gateway:8091',
          'UAP_WORKER_STATE_DSN': 'postgresql://worker_app@' + MAIN + ':5432/uap_worker' + TLS,
          'UAP_HARNESS_POSTGRES_DSN': 'postgresql://worker_app@' + MAIN + ':5432/uap_worker' + TLS}
CLUSTER_MOUNTS = ['${UAP_SECRETS_DIR:?required}/cluster-ca.pem:/run/uap-cluster/ca.pem:ro',
                  '${UAP_SECRETS_DIR:?required}/cluster-cert.pem:/run/uap-cluster/cert.pem:ro',
                  '${UAP_SECRETS_DIR:?required}/cluster-key.pem:/run/uap-cluster/key.pem:ro',
                  '${UAP_SECRETS_DIR:?required}/cluster-crl.pem:/run/uap-cluster/crl.pem:ro']


def test_secondary_host_runs_the_same_worker_against_the_main_host():
    assert set(secondary['services']) == {'cluster-gateway', 'worker', 'temporal-worker', 'opa'}
    for name in ('worker', 'temporal-worker'):
        here, there = main['services'][name], secondary['services'][name]
        assert there['image'] == here['image'] and there['secrets'] == here['secrets']
        assert there['command'] == here.get('command', ['uvicorn', 'uap_worker.app:app', '--host', '0.0.0.0', '--port', '8092'])
        # libpq takes a client key only when it is private to the process user: a 0600 copy in the Worker's own tmpfs
        assert there['entrypoint'] == ['sh', '-ec', 'install -m 0600 /run/uap-cluster/key.pem /tmp/cluster-key.pem && exec "$$@"', 'uap-worker']
        for key in ('read_only', 'tmpfs', 'cap_drop', 'security_opt', 'mem_limit', 'pids_limit', 'labels', 'restart'):
            assert there[key] == here[key], (name, key)
        assert 'build' not in there and 'scale' not in there and 'ports' not in there
        expected = dict(here['environment'], **REMOTE, UAP_S3_CA_FILE='/etc/uap/s3-ca.pem')
        assert there['environment'] == expected, name
        assert there['volumes'] == here['volumes'] + ['${UAP_S3_CA_FILE:-./no-build-ca.pem}:/etc/uap/s3-ca.pem:ro'] + CLUSTER_MOUNTS
        assert there['networks'] == ['host-local', 'cluster'] and there['depends_on'] == {'opa': {'condition': 'service_started'}}
    # OPA is a local copy of the same read-only policy; the main host's OPA (which accepts policy writes) is never exposed.
    assert secondary['services']['opa'] == dict(main['services']['opa'], networks=['host-local'])
    assert secondary['secrets'] == {key: main['secrets'][key] for key in main['services']['worker']['secrets']}
    assert secondary['networks'] == {'host-local': {'internal': True, 'labels': main['networks']['backend']['labels']},
                                     'cluster': {'external': True, 'name': '${UAP_CLUSTER_NETWORK:?required}'}}


def test_secondary_host_gateway_is_the_only_way_in_or_out():
    gateway = secondary['services']['cluster-gateway']
    assert gateway['image'] == 'nginx:1.28.0-alpine' and gateway['user'] == '101:101' and gateway['read_only'] is True
    assert gateway['cap_drop'] == ['ALL'] and gateway['security_opt'] == ['no-new-privileges:true']
    assert gateway['ports'] == ['${UAP_WORKER_HOST_BIND_IP:?required}:8443:8443']  # Core reaches the Worker only here
    assert gateway['environment'] == {'UAP_CLUSTER_GATEWAY_ROLE': 'worker-host', 'UAP_CLUSTER_BIND_IP': MAIN,
                                      'UAP_CLUSTER_TLS_NAME': '${UAP_CLUSTER_TLS_NAME:?required}'}
    assert gateway['volumes'][2:] == CLUSTER_MOUNTS and gateway['networks'] == ['host-local', 'cluster']
    template = (DEPLOY / 'cluster-gateway.worker-host.conf.template').read_text(encoding='utf-8')
    inbound, outbound = template.split('map $server_port $worker_backend')
    assert 'listen 8443 ssl;' in inbound and 'ssl_verify_client on;' in inbound and 'proxy_pass $worker_backend;' in inbound
    for port in ('7233', '9000', '8088', '8091'):
        assert f'listen {port};' in outbound and f'{port} ${{UAP_CLUSTER_BIND_IP}}:{port};' in outbound
    for directive in ('proxy_ssl on;', 'proxy_ssl_verify on;', 'proxy_ssl_certificate /run/uap-cluster/cert.pem;',
                      'proxy_ssl_trusted_certificate /run/uap-cluster/ca.pem;', 'proxy_ssl_crl /run/uap-cluster/crl.pem;',
                      'proxy_ssl_session_reuse off;', 'proxy_ssl_name ${UAP_CLUSTER_TLS_NAME};'):
        assert directive in outbound, directive


def test_gateways_check_the_crl_on_every_connection():
    for name in ('main', 'worker-host'):
        template = (DEPLOY / f'cluster-gateway.{name}.conf.template').read_text(encoding='utf-8')
        # a resumed session would skip the check, and a shared session cache even survives the reload
        for directive in ('ssl_crl /run/uap-cluster/crl.pem;', 'ssl_session_cache off;', 'ssl_session_tickets off;', 'worker_shutdown_timeout 5m;'):
            assert directive in template, (name, directive)
    assert 'ssl_crl_file=/var/lib/postgresql/cluster-crl.pem' in overlay['services']['postgres']['command']
    assert overlay['services']['core']['environment']['UAP_WORKER_TLS_CRL_FILE'] == '/run/uap-cluster/crl.pem'
    assert set(CLUSTER_MOUNTS) <= set(overlay['services']['postgres']['volumes'])
    assert set(CLUSTER_MOUNTS) <= set(overlay['services']['core']['volumes'])


def test_main_host_publishes_services_only_behind_mutual_tls_on_its_private_address():
    services = overlay['services']
    published = {name: service['ports'] for name, service in services.items() if 'ports' in service}
    assert published == {'cluster-gateway': [MAIN + ':7233:7233', MAIN + ':9000:9000', MAIN + ':8088:8088', MAIN + ':8091:8091'],
                         'postgres': [MAIN + ':5432:5432']}
    gateway = services['cluster-gateway']
    assert gateway['environment'] == {'UAP_CLUSTER_GATEWAY_ROLE': 'main'} and gateway['volumes'][2:] == CLUSTER_MOUNTS
    template = (DEPLOY / 'cluster-gateway.main.conf.template').read_text(encoding='utf-8')
    assert 'ssl_verify_client on;' in template and 'ssl_client_certificate /run/uap-cluster/ca.pem;' in template
    for port, backend in (('7233', 'temporal'), ('9000', 'minio'), ('8088', 'core'), ('8091', 'semantic')):
        assert f'listen {port} ssl;' in template and f'{port} {backend}:{port};' in template
    # PostgreSQL: TLS on; published from a network no other container joins, and from that network or any address
    # outside its container networks only TLS with a cluster certificate (Docker may hide the Worker host's address).
    postgres = services['postgres']
    command = postgres['command']
    assert command[:3] == ['postgres', '-c', 'max_connections=${UAP_POSTGRES_MAX_CONNECTIONS:-250}']
    assert main['services']['postgres']['command'] == command[:3]  # the same limit as the single-host deployment
    assert {'ssl=on', 'ssl_ca_file=/var/lib/postgresql/cluster-ca.pem', 'hba_file=/var/lib/postgresql/cluster-hba.conf'} <= set(command)
    assert postgres['entrypoint'] == ['sh', '/etc/uap/cluster-entrypoint.sh'] and postgres['networks'] == ['backend', 'postgres-publish']
    assert [name for name, service in services.items() if 'postgres-publish' in service.get('networks', [])] == ['postgres']
    assert 'internal' not in overlay['networks']['postgres-publish']  # it carries the default route the entrypoint reads
    rules = [line.split() for line in (DEPLOY / 'postgres' / 'cluster-hba.conf').read_text(encoding='utf-8').splitlines()
             if line and not line.startswith('#')]
    assert rules[-4:] == [['hostssl', 'all', 'all', '@POSTGRES_PUBLISH_SUBNET@', 'scram-sha-256', 'clientcert=verify-ca'],
                          ['host', 'all', 'all', '@POSTGRES_PUBLISH_SUBNET@', 'reject'],
                          ['host', 'all', 'all', 'samenet', 'scram-sha-256'],
                          ['hostssl', 'all', 'all', 'all', 'scram-sha-256', 'clientcert=verify-ca']]
    assert all(rule[3] in ('127.0.0.1/32', '::1/128') for rule in rules if rule[0] == 'host' and rule[-1] == 'trust')
    assert 'opa' not in services and 'worker' not in services
    core = services['core']['environment']
    assert core['UAP_WORKER_URLS'] == 'http://worker:8092,${UAP_REMOTE_WORKER_URLS:?required}'
    assert core['UAP_WORKER_TLS_CA_FILE'] == '/run/uap-cluster/ca.pem' and core['UAP_WORKER_TLS_KEY_FILE'] == '/run/uap-cluster/key.pem'
    # Never under /run/secrets: Core imports that directory as configuration.
    assert all(':/run/uap-cluster/' in mount for mount in services['core']['volumes'])
    assert overlay['networks']['cluster'] == secondary['networks']['cluster']


def test_every_host_mounts_worker_data_from_the_same_nfs_share():
    nfs = {'type': 'nfs', 'o': 'addr=${UAP_SHARED_NFS_SERVER:?required},nfsvers=4.1,rw,hard', 'device': ':${UAP_SHARED_NFS_PATH:?required}'}
    for volume in (overlay['volumes']['worker-data'], secondary['volumes']['worker-data']):
        assert volume['driver'] == 'local' and volume['driver_opts'] == nfs
        # A fixed name of its own: the single-host volume stays untouched, and a restore into a new project never reaches it.
        assert volume['name'] == '${UAP_ENVIRONMENT_ID:?required}-worker-data-nfs'
    assert secondary['volumes']['worker-data']['labels'] == main['volumes']['worker-data']['labels']


def test_files_ship_with_every_bundle_and_upgrades_keep_the_site_overlay():
    for name in ('compose.multi-host.yaml', 'compose.worker-host.yaml'):
        assert 'deploy/' + name in deploy_tool.COMPOSE_FILES and name in deploy_tool.CONFIG_DEPLOY_FILES
    for name in ('cluster-gateway-entrypoint.sh', 'cluster-gateway.main.conf.template', 'cluster-gateway.worker-host.conf.template',
                 'postgres/cluster-hba.conf', 'postgres/cluster-entrypoint.sh'):
        assert name in deploy_tool.CONFIG_DEPLOY_FILES and (DEPLOY / name).is_file(), name
    assert deploy_tool.MULTI_HOST in deploy_tool.SITE_OVERLAYS and deploy_tool.WORKER_HOST not in deploy_tool.SITE_OVERLAYS
    assert '--multi-host' in uapctl.MODE_FLAGS and '--worker-host' in uapctl.MODE_FLAGS
    example = (DEPLOY / '.env.example').read_text(encoding='utf-8')
    for key in ('UAP_CLUSTER_BIND_IP', 'UAP_CLUSTER_NETWORK', 'UAP_SHARED_NFS_SERVER', 'UAP_SHARED_NFS_PATH', 'UAP_REMOTE_WORKER_URLS',
                'UAP_REMOTE_WORKER_PROCESSES', 'UAP_CLUSTER_FINGERPRINT', 'UAP_WORKER_HOST_BIND_IP', 'UAP_WORKER_HOST_S3_ENDPOINT',
                'UAP_CLUSTER_TLS_NAME', 'UAP_CLUSTER_CA_FILE', 'UAP_CLUSTER_TLS_CERT_FILE', 'UAP_CLUSTER_TLS_KEY_FILE', 'UAP_CLUSTER_CRL_FILE'):
        assert '\n' + key + '=' in example or '\n# ' + key + '=' in example, key


# --- TEST_ONLY certificates -------------------------------------------------------------------------------------------

OPENSSL = shutil.which('openssl')
needs_openssl = pytest.mark.skipif(OPENSSL is None, reason='needs the openssl command')


def openssl(*args, cwd):
    subprocess.run([OPENSSL, *args], cwd=cwd, check=True, capture_output=True)


def issue(directory, name, sans, ca='ca', usage='serverAuth,clientAuth'):
    (directory / (name + '.ext')).write_text(f'subjectAltName={sans}\nextendedKeyUsage={usage}\nkeyUsage=digitalSignature,keyEncipherment\n')
    openssl('req', '-new', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:P-256', '-nodes', '-keyout', name + '.key',
            '-subj', '/CN=' + name, '-out', name + '.csr', cwd=directory)
    openssl('x509', '-req', '-in', name + '.csr', '-CA', ca + '.pem', '-CAkey', ca + '.key', '-CAcreateserial',
            '-days', '2', '-extfile', name + '.ext', '-out', name + '.pem', cwd=directory)


def crl(directory, name, ca='ca', revoke=(), dates=('-crldays', '30')):
    """A CRL signed by the CA; each call starts from an empty revocation database."""
    (directory / (name + '.index')).write_text('')
    (directory / (name + '.number')).write_text('01\n')
    (directory / (name + '.cnf')).write_text(f'[ca]\ndefault_ca=d\n[d]\ndatabase={name}.index\ncrlnumber={name}.number\ndefault_md=sha256\n')
    base = ['ca', '-config', name + '.cnf', '-cert', ca + '.pem', '-keyfile', ca + '.key']
    for certificate in revoke:
        openssl(*base, '-revoke', certificate + '.pem', cwd=directory)
    openssl(*base, '-gencrl', *dates, '-out', name + '.pem', cwd=directory)


@pytest.fixture(scope='module')
def pki(tmp_path_factory):
    if OPENSSL is None:
        pytest.skip('needs the openssl command')
    directory = tmp_path_factory.mktemp('cluster-pki')
    for ca in ('ca', 'other-ca'):
        openssl('req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:P-256', '-nodes', '-keyout', ca + '.key',
                '-subj', '/CN=TEST_ONLY ' + ca, '-days', '2', '-out', ca + '.pem', cwd=directory)
    issue(directory, 'main', 'IP:10.20.0.11,DNS:uap-main.bank.internal')
    issue(directory, 'worker', 'IP:10.20.0.12')
    issue(directory, 'main-no-name', 'IP:10.20.0.11')
    issue(directory, 'main-other-ca', 'IP:10.20.0.11,DNS:uap-main.bank.internal', ca='other-ca')
    issue(directory, 'main-server-only', 'IP:10.20.0.11,DNS:uap-main.bank.internal', usage='serverAuth')
    openssl('ec', '-in', 'main.key', '-out', 'main-sec1.key', cwd=directory)  # the traditional EC format, not PKCS#8
    crl(directory, 'crl')
    crl(directory, 'crl-other-ca', ca='other-ca')
    crl(directory, 'crl-main-revoked', revoke=['main'])
    crl(directory, 'crl-worker-revoked', revoke=['worker'])
    crl(directory, 'crl-expired', dates=('-crl_lastupdate', '20200101000000Z', '-crl_nextupdate', '20200102000000Z'))
    crl(directory, 'crl-soon', dates=('-crldays', '2'))
    return directory


def tls(pki, name, ca='ca', key=None):
    return {'UAP_CLUSTER_CA_FILE': str(pki / (ca + '.pem')), 'UAP_CLUSTER_TLS_CERT_FILE': str(pki / (name + '.pem')),
            'UAP_CLUSTER_TLS_KEY_FILE': str(pki / ((key or name) + '.key')),
            'UAP_CLUSTER_CRL_FILE': str(pki / ('crl.pem' if ca == 'ca' else 'crl-other-ca.pem'))}


def cluster(pki, **changes):
    values = {'UAP_DATA_MODE': 'live', 'UAP_RELEASE_MODE': 'strict', 'UAP_ENVIRONMENT_ID': 'bank-live', 'UAP_EXTERNAL_WRITES_FROZEN': 'false',
              'UAP_SERVICE_TOKEN': 'TEST_ONLY-service-token-0123456789', 'UAP_SECRET_KEY': 'TEST_ONLY-secret-key',
              'UAP_CLUSTER_BIND_IP': '10.20.0.11', 'UAP_CLUSTER_NETWORK': 'uap-cluster', 'UAP_SHARED_NFS_SERVER': 'nfs.bank.internal',
              'UAP_SHARED_NFS_PATH': '/exports/uap-worker', 'UAP_REMOTE_WORKER_URLS': 'https://10.20.0.12:8443,https://10.20.0.13:8443',
              'UAP_REMOTE_WORKER_PROCESSES': '4', 'UAP_CLUSTER_TLS_NAME': 'uap-main.bank.internal', **tls(pki, 'main')}
    values.update(changes)
    return {key: value for key, value in values.items() if value is not None}


FILES = ['deploy/compose.yaml', 'deploy/compose.multi-host.yaml']


@needs_openssl
def test_main_host_check_accepts_a_private_cluster_and_counts_remote_workers(pki, tmp_path):
    deploy_tool.validate_deployment(cluster(pki), FILES, tmp_path)
    deploy_tool.validate_deployment(cluster(pki, UAP_SHARED_NFS_SERVER='10.20.0.5'), FILES, tmp_path)
    # 10 + (1 local replica + temporal-worker + 4 remote) x (10 + 4 + 4) + 2 x 20 + 20 + 10
    assert deploy_tool.connection_budget(cluster(pki)) == (188, 250)
    with pytest.raises(RuntimeError, match='need up to 260'):  # 8 local replicas + 1 remote process
        deploy_tool.validate_deployment(cluster(pki, UAP_WORKER_REPLICAS='8', UAP_REMOTE_WORKER_PROCESSES='1',
                                                UAP_REMOTE_WORKER_URLS='https://10.20.0.12:8443'), FILES, tmp_path)
    deploy_tool.validate_deployment(cluster(pki, UAP_WORKER_REPLICAS='8', UAP_POSTGRES_MAX_CONNECTIONS='320'), FILES, tmp_path)


@needs_openssl
@pytest.mark.parametrize('changes, message', [
    ({'UAP_CLUSTER_BIND_IP': '203.0.113.7'}, 'UAP_CLUSTER_BIND_IP'),
    ({'UAP_CLUSTER_BIND_IP': '127.0.0.1'}, 'UAP_CLUSTER_BIND_IP'),
    ({'UAP_CLUSTER_BIND_IP': '0.0.0.0'}, 'UAP_CLUSTER_BIND_IP'),
    ({'UAP_CLUSTER_BIND_IP': None}, 'UAP_CLUSTER_BIND_IP'),
    ({'UAP_SHARED_NFS_SERVER': None}, 'UAP_SHARED_NFS_SERVER'),
    ({'UAP_SHARED_NFS_SERVER': '198.51.100.4'}, 'UAP_SHARED_NFS_SERVER'),
    ({'UAP_SHARED_NFS_PATH': 'exports/uap'}, 'UAP_SHARED_NFS_PATH'),
    ({'UAP_SHARED_NFS_PATH': '/exports/../etc'}, 'UAP_SHARED_NFS_PATH'),
    ({'UAP_CLUSTER_NETWORK': None}, 'UAP_CLUSTER_NETWORK'),
    ({'UAP_REMOTE_WORKER_URLS': None}, 'UAP_REMOTE_WORKER_URLS'),
    ({'UAP_REMOTE_WORKER_URLS': 'http://10.20.0.12:8092'}, 'UAP_REMOTE_WORKER_URLS'),  # plaintext is refused
    ({'UAP_REMOTE_WORKER_URLS': 'https://worker2.bank.internal:8443'}, 'UAP_REMOTE_WORKER_URLS'),
    ({'UAP_REMOTE_WORKER_URLS': 'https://8.8.8.8:8443'}, 'secondary host'),
    ({'UAP_REMOTE_WORKER_URLS': 'https://10.20.0.11:8443'}, 'must not name the main host'),
    ({'UAP_REMOTE_WORKER_URLS': 'https://10.20.0.12:8443,https://10.20.0.12:8443'}, 'distinct'),
    ({'UAP_REMOTE_WORKER_PROCESSES': None}, 'UAP_REMOTE_WORKER_PROCESSES'),
    ({'UAP_REMOTE_WORKER_PROCESSES': '65'}, 'UAP_REMOTE_WORKER_PROCESSES'),
    ({'UAP_CLUSTER_FINGERPRINT': 'f' * 64}, 'UAP_CLUSTER_FINGERPRINT differs'),
    ({'UAP_CLUSTER_TLS_NAME': None}, 'UAP_CLUSTER_TLS_NAME'),
    ({'UAP_CLUSTER_TLS_NAME': 'localhost'}, 'UAP_CLUSTER_TLS_NAME'),
    ({'UAP_CLUSTER_CA_FILE': None}, 'UAP_CLUSTER_CA_FILE'),
    ({'UAP_CLUSTER_CA_FILE': 'ca.pem'}, 'UAP_CLUSTER_CA_FILE'),
    ({'UAP_CLUSTER_CRL_FILE': None}, 'UAP_CLUSTER_CRL_FILE'),
    ({'UAP_CLUSTER_TLS_KEY_FILE': '/nonexistent/key.pem'}, 'UAP_CLUSTER_TLS_KEY_FILE'),
    ({'UAP_CLUSTER_TLS_KEY_FILE': str(DEPLOY / 'compose.worker-host.yaml')}, 'outside the deployment'),
])
def test_main_host_check_refuses_an_unsafe_or_incomplete_cluster(pki, tmp_path, changes, message):
    with pytest.raises(RuntimeError, match=message):
        deploy_tool.validate_deployment(cluster(pki, **changes), FILES, tmp_path)


@needs_openssl
@pytest.mark.parametrize('certificate, message', [
    ({'name': 'main-no-name'}, 'uap-main.bank.internal'),   # the name the secondary hosts check is not in the certificate
    ({'name': 'main-other-ca'}, '10.20.0.11'),              # signed by another CA
    ({'name': 'main-server-only'}, 'Cluster TLS check failed'),  # cannot be used as a client certificate
    ({'name': 'main', 'key': 'worker'}, 'Cluster TLS check failed'),  # certificate and key do not match
    ({'name': 'main', 'key': 'main-sec1'}, 'PKCS#8'),
    ({'name': 'worker'}, '10.20.0.11'),                      # another host's certificate
])
def test_main_host_certificate_must_chain_match_and_name_this_host(pki, tmp_path, certificate, message):
    with pytest.raises(RuntimeError, match=message):
        deploy_tool.validate_deployment(cluster(pki, **tls(pki, **certificate)), FILES, tmp_path)


@needs_openssl
@pytest.mark.parametrize('name, message', [
    ('crl-other-ca', 'Cluster TLS check failed'),
    ('crl-expired', 'CRL has expired'),
    ('crl-main-revoked', 'certificate revoked'),
    ('ca', 'Cluster TLS check failed'),  # a PEM file without any CRL
])
def test_check_refuses_an_unusable_crl_and_a_revoked_host(pki, tmp_path, name, message):
    with pytest.raises(RuntimeError, match=message):
        deploy_tool.validate_deployment(cluster(pki, UAP_CLUSTER_CRL_FILE=str(pki / (name + '.pem'))), FILES, tmp_path)


@needs_openssl
def test_check_warns_before_the_crl_expires_and_accepts_revoked_other_hosts(pki, tmp_path, capsys):
    revoked = cluster(pki, UAP_CLUSTER_CRL_FILE=str(pki / 'crl-worker-revoked.pem'))
    deploy_tool.validate_deployment(revoked, FILES, tmp_path)
    assert capsys.readouterr().err == ''
    deploy_tool.validate_deployment(cluster(pki, UAP_CLUSTER_CRL_FILE=str(pki / 'crl-soon.pem')), FILES, tmp_path)
    assert 'cluster-refresh' in capsys.readouterr().err
    assert deploy_tool.cluster_fingerprint(revoked) == deploy_tool.cluster_fingerprint(cluster(pki))  # each host refreshes on its own


@needs_openssl
def test_cross_host_is_live_and_standard_worker_only(pki, tmp_path):
    with pytest.raises(RuntimeError, match='standard Worker image only'):
        deploy_tool.validate_deployment(cluster(pki), FILES + ['deploy/compose.pdf.yaml'], tmp_path)
    mock = cluster(pki, UAP_DATA_MODE='mock', UAP_ENVIRONMENT_ID='bank-mock', BANKING_MOCK_TOKEN='x' * 32)
    with pytest.raises(RuntimeError, match='live deployments only'):
        deploy_tool.validate_deployment(mock, ['deploy/compose.yaml', 'deploy/compose.mock.yaml', 'deploy/compose.multi-host.yaml'], tmp_path)
    with pytest.raises(RuntimeError, match='Unsupported'):
        deploy_tool.validate_deployment(cluster(pki), FILES + ['deploy/compose.worker-host.yaml'], tmp_path)


def secondary_values(pki, **changes):
    values = cluster(pki)
    values.update(UAP_CLUSTER_FINGERPRINT=deploy_tool.cluster_fingerprint(values), UAP_WORKER_HOST_BIND_IP='10.20.0.12',
                  UAP_WORKER_HOST_S3_ENDPOINT='http://cluster-gateway:9000', **tls(pki, 'worker'))
    values.update(changes)
    return {key: value for key, value in values.items() if value is not None}


@needs_openssl
def test_secondary_host_shares_the_main_hosts_keys_share_address_and_ca(pki, tmp_path):
    deploy_tool.validate_deployment(secondary_values(pki), [deploy_tool.WORKER_HOST], tmp_path)
    deploy_tool.validate_deployment(secondary_values(pki, UAP_WORKER_HOST_S3_ENDPOINT='https://s3.bank.internal'), [deploy_tool.WORKER_HOST], tmp_path)
    # The main host accepts the same fingerprint once it is copied into its own file; host certificates are not in it.
    deploy_tool.validate_deployment(cluster(pki, UAP_CLUSTER_FINGERPRINT=secondary_values(pki)['UAP_CLUSTER_FINGERPRINT']), FILES, tmp_path)
    fingerprint = deploy_tool.cluster_fingerprint(cluster(pki))
    assert len(fingerprint) == 64 and 'TEST_ONLY' not in fingerprint
    assert deploy_tool.cluster_fingerprint(cluster(pki, **tls(pki, 'worker'))) == fingerprint
    for key in deploy_tool.CLUSTER_SHARED_KEYS:  # any drift in a shared value changes it
        assert deploy_tool.cluster_fingerprint(cluster(pki, **{key: 'TEST_ONLY-other-value'})) != fingerprint, key
    assert deploy_tool.cluster_fingerprint(cluster(pki, UAP_CLUSTER_CA_FILE=str(pki / 'other-ca.pem'))) != fingerprint


@needs_openssl
@pytest.mark.parametrize('changes, message', [
    ({'UAP_CLUSTER_FINGERPRINT': None}, 'Copy UAP_CLUSTER_FINGERPRINT'),
    ({'UAP_SECRET_KEY': 'TEST_ONLY-rotated-on-main-only'}, 'UAP_CLUSTER_FINGERPRINT differs'),
    ({'UAP_SHARED_NFS_PATH': '/exports/other'}, 'UAP_CLUSTER_FINGERPRINT differs'),
    ({'UAP_WORKER_HOST_BIND_IP': '10.20.0.11'}, 'main host address'),
    ({'UAP_WORKER_HOST_BIND_IP': '10.20.0.99'}, 'Add https://10.20.0.99:8443 to UAP_REMOTE_WORKER_URLS'),
    ({'UAP_WORKER_HOST_BIND_IP': '100.64.0.1'}, 'UAP_WORKER_HOST_BIND_IP'),
    ({'UAP_WORKER_HOST_S3_ENDPOINT': None}, 'UAP_WORKER_HOST_S3_ENDPOINT'),
    ({'UAP_WORKER_HOST_S3_ENDPOINT': 'http://10.20.0.11:9000'}, 'UAP_WORKER_HOST_S3_ENDPOINT'),  # plaintext to the main host
    ({'UAP_WORKER_HOST_S3_ENDPOINT': 'https://s3.bank.internal/bucket'}, 'UAP_WORKER_HOST_S3_ENDPOINT'),
    ({'UAP_DATA_MODE': 'mock', 'UAP_ENVIRONMENT_ID': 'bank-mock'}, 'live deployments only'),
    ({'UAP_CLUSTER_TLS_CERT_FILE': None}, 'UAP_CLUSTER_TLS_CERT_FILE'),
])
def test_secondary_host_check_refuses_drift_and_mistakes(pki, tmp_path, changes, message):
    with pytest.raises(RuntimeError, match=message):
        deploy_tool.validate_deployment(secondary_values(pki, **changes), [deploy_tool.WORKER_HOST], tmp_path)


@needs_openssl
def test_secondary_host_certificate_must_name_its_own_address(pki, tmp_path):
    with pytest.raises(RuntimeError, match='10.20.0.12'):  # the main host's certificate copied by mistake
        deploy_tool.validate_deployment(secondary_values(pki, **tls(pki, 'main')), [deploy_tool.WORKER_HOST], tmp_path)
    other = secondary_values(pki, **tls(pki, 'main-other-ca', ca='other-ca'))
    with pytest.raises(RuntimeError, match='UAP_CLUSTER_FINGERPRINT differs'):  # a CA the main host does not use
        deploy_tool.validate_deployment(other, [deploy_tool.WORKER_HOST], tmp_path)


@needs_openssl
def test_cluster_files_are_copied_next_to_the_secret_files(pki, tmp_path):
    directory = tmp_path / 'uap.env.secrets'
    directory.mkdir(mode=0o700)
    deploy_tool.materialize_cluster_tls(cluster(pki), directory)
    assert (directory / 'cluster-key.pem').read_bytes() == (pki / 'main.key').read_bytes()
    assert (directory / 'cluster-ca.pem').read_bytes() == (pki / 'ca.pem').read_bytes()
    assert oct((directory / 'cluster-cert.pem').stat().st_mode & 0o777) == '0o644'
    # A new CRL reaches running containers: they mount the file itself, so it must keep its inode.
    before = (directory / 'cluster-crl.pem').stat().st_ino
    deploy_tool.materialize_cluster_tls(cluster(pki, UAP_CLUSTER_CRL_FILE=str(pki / 'crl-worker-revoked.pem')), directory)
    assert (directory / 'cluster-crl.pem').read_bytes() == (pki / 'crl-worker-revoked.pem').read_bytes()
    assert (directory / 'cluster-crl.pem').stat().st_ino == before


@pytest.mark.parametrize('multi_host', [True, False])
def test_cluster_refresh_reloads_without_recreating_containers(multi_host):
    calls = []

    class Host:
        def multi_host(self):
            return multi_host

        def compose(self, args):
            calls.append(args)

    deploy_tool.cluster_refresh(Host(), None)
    assert all(call[:2] == ['exec', '-T'] for call in calls)
    assert [call[2] for call in calls] == ['cluster-gateway', 'cluster-gateway'] + (['postgres', 'postgres'] if multi_host else [])
    assert calls[0][3:5] == ['nginx', '-t'] and calls[1][-2:] == ['-s', 'reload']
    if multi_host:
        assert calls[2][-1] == '--copy-only' and calls[3][-1] == 'SELECT pg_reload_conf()'


def test_cluster_refresh_needs_a_cross_host_mode(monkeypatch, tmp_path):
    assert uapctl.DEPLOY_TOOL['cluster-refresh'] == 'cluster-refresh'
    monkeypatch.setattr(sys, 'argv', ['deploy_tool.py', '--env-file', str(tmp_path / 'missing.env'), 'cluster-refresh'])
    with pytest.raises(RuntimeError, match='cross-host deployments'):
        deploy_tool.main()


@pytest.mark.parametrize('command', ['backup', 'restore', 'upgrade', 'rollback', 'recovery-check', 'images-export'])
def test_secondary_host_cannot_back_up_restore_or_upgrade(monkeypatch, tmp_path, command):
    extra = {'backup': ['--output', 'x'], 'restore': ['--bundle', 'x', '--confirm-backup', 'y'], 'rollback': ['--bundle', 'x', '--confirm-backup', 'y'],
             'upgrade': ['--backup', 'x', '--release', 'y', '--output', 'z', '--confirm-release', 'w'], 'recovery-check': ['--bundle', 'x', '--output', 'y'],
             'images-export': ['--output', 'x', '--inventory', 'y', '--qualification', 'z']}[command]
    monkeypatch.setattr(sys, 'argv', ['deploy_tool.py', '--env-file', str(tmp_path / 'missing.env'), '--worker-host', command, *extra])
    with pytest.raises(RuntimeError, match='secondary host'):
        deploy_tool.main()


ROUTES = '''Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT
eth0\t000014AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0
eth1\t00000000\t010017AC\t0003\t0\t0\t0\t00000000\t0\t0\t0
eth1\t000017AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0
'''


@pytest.mark.skipif(shutil.which('awk') is None or shutil.which('sh') is None, reason='needs sh and awk')
@pytest.mark.parametrize('routes, expected', [
    (ROUTES, '172.23.0.0/16'),  # backend (eth0, no default route) is not the publish network
    (ROUTES.replace('000017AC\t00000000\t0001\t0\t0\t0\t0000FFFF', '00F0140A\t00000000\t0001\t0\t0\t0\tF0FFFFFF'), '10.20.240.0/28'),
    (ROUTES.replace('eth1\t00000000', 'eth1\t000000FF'), None),  # no default route: refuses to start
])
def test_postgres_entrypoint_reads_the_publish_subnet_from_the_routing_table(tmp_path, routes, expected):
    script = (DEPLOY / 'postgres' / 'cluster-entrypoint.sh').read_text(encoding='utf-8')
    head = script[:script.index('[ "${subnet##*/}"')].replace('/proc/net/route', str(tmp_path / 'route'))
    (tmp_path / 'route').write_text(routes)
    (tmp_path / 'probe.sh').write_text(head + 'echo "$subnet"\n')
    result = subprocess.run(['sh', str(tmp_path / 'probe.sh')], capture_output=True, text=True)
    if expected is None:
        assert result.returncode != 0 and 'postgres-publish' in result.stderr
    else:
        assert result.returncode == 0 and result.stdout.strip() == expected, result.stderr


def test_backup_refuses_while_secondary_workers_hold_database_sessions(monkeypatch):
    seen = []

    def run(argv, **kwargs):
        seen.append(argv)
        return answer

    monkeypatch.setattr(deploy_tool, 'run', run)
    answer = '3\n'
    with pytest.raises(RuntimeError, match='still hold 3 database sessions'):
        deploy_tool.require_remote_workers_stopped('postgres-id')
    assert "datname IN ('uap_worker','uap_knowledge')" in seen[0][-1]
    answer = '0\n'
    deploy_tool.require_remote_workers_stopped('postgres-id')
