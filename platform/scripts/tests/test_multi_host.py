"""Cross-host Workers (2026-12-21): the main host's overlay, the secondary host's Compose file and their deploy checks."""
import importlib.machinery
import importlib.util
import json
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
# The only Worker settings that differ on a secondary host: where the main host's services are.
REMOTE = {'UAP_TEMPORAL_ADDRESS': MAIN + ':7233',
          'UAP_KNOWLEDGE_DSN': 'postgresql://knowledge_app@' + MAIN + ':5432/uap_knowledge',
          'UAP_S3_ENDPOINT': '${UAP_WORKER_HOST_S3_ENDPOINT:?required}',
          'UAP_CORE_BASE_URL': 'http://' + MAIN + ':8088',
          'UAP_SEMANTIC_BASE_URL': 'http://' + MAIN + ':8091',
          'UAP_WORKER_STATE_DSN': 'postgresql://worker_app@' + MAIN + ':5432/uap_worker',
          'UAP_HARNESS_POSTGRES_DSN': 'postgresql://worker_app@' + MAIN + ':5432/uap_worker'}


def test_secondary_host_runs_the_same_worker_against_the_main_host():
    assert set(secondary['services']) == {'worker', 'temporal-worker', 'opa'}
    for name in ('worker', 'temporal-worker'):
        here, there = main['services'][name], secondary['services'][name]
        assert there['image'] == here['image'] and there['command'] == here['command'] and there['secrets'] == here['secrets']
        for key in ('read_only', 'tmpfs', 'cap_drop', 'security_opt', 'mem_limit', 'pids_limit', 'labels', 'restart'):
            assert there[key] == here[key], (name, key)
        assert 'build' not in there and 'scale' not in there  # one Worker per secondary host; images come from the bundle
        expected = dict(here['environment'], **REMOTE, UAP_S3_CA_FILE='/etc/uap/s3-ca.pem')
        assert there['environment'] == expected, name
        assert there['volumes'] == here['volumes'] + ['${UAP_S3_CA_FILE:-./no-build-ca.pem}:/etc/uap/s3-ca.pem:ro']
        assert there['networks'] == ['cluster'] and there['depends_on'] == {'opa': {'condition': 'service_started'}}
    # Only the Worker's own port is published, and only on this host's private address.
    assert secondary['services']['worker']['ports'] == ['${UAP_WORKER_HOST_BIND_IP:?required}:8092:8092']
    assert 'ports' not in secondary['services']['temporal-worker'] and 'ports' not in secondary['services']['opa']
    # OPA is a local copy of the same read-only policy; the main host's OPA (which accepts policy writes) is never exposed.
    opa = dict(main['services']['opa'], networks=['cluster'])
    assert secondary['services']['opa'] == opa
    assert secondary['secrets'] == {key: main['secrets'][key] for key in main['services']['worker']['secrets']}
    assert secondary['networks'] == {'cluster': {'external': True, 'name': '${UAP_CLUSTER_NETWORK:?required}'}}


def test_every_host_mounts_worker_data_from_the_same_nfs_share():
    nfs = {'type': 'nfs', 'o': 'addr=${UAP_SHARED_NFS_SERVER:?required},nfsvers=4.1,rw,hard', 'device': ':${UAP_SHARED_NFS_PATH:?required}'}
    for volume in (overlay['volumes']['worker-data'], secondary['volumes']['worker-data']):
        assert volume['driver'] == 'local' and volume['driver_opts'] == nfs
        # A fixed name of its own: the single-host volume stays untouched, and a restore into a new project never reaches it.
        assert volume['name'] == '${UAP_ENVIRONMENT_ID:?required}-worker-data-nfs'
    assert secondary['volumes']['worker-data']['labels'] == main['volumes']['worker-data']['labels']


def test_main_host_publishes_only_what_secondary_workers_use_on_its_private_address():
    published = {name: service['ports'] for name, service in overlay['services'].items() if 'ports' in service}
    assert published == {'postgres': [MAIN + ':5432:5432'], 'temporal': [MAIN + ':7233:7233'], 'minio': [MAIN + ':9000:9000'],
                         'semantic': [MAIN + ':8091:8091'], 'core': [MAIN + ':8088:8088']}
    for name in published:
        assert 'cluster' in overlay['services'][name]['networks'] and 'backend' in overlay['services'][name]['networks']
    assert 'opa' not in overlay['services'] and 'worker' not in overlay['services']
    assert overlay['services']['core']['environment'] == {'UAP_WORKER_URLS': 'http://worker:8092,${UAP_REMOTE_WORKER_URLS:?required}'}
    assert overlay['networks'] == secondary['networks']
    # Each address secondary Workers use is one the main host publishes.
    ports = {entry.split(':')[-1] for entries in published.values() for entry in entries}
    for value in REMOTE.values():
        if MAIN in value:
            assert value.split(MAIN + ':', 1)[1][:4] in ports, value


def test_both_files_ship_with_every_bundle_and_upgrades_keep_the_site_overlay():
    for name in ('compose.multi-host.yaml', 'compose.worker-host.yaml'):
        assert 'deploy/' + name in deploy_tool.COMPOSE_FILES and name in deploy_tool.CONFIG_DEPLOY_FILES
    assert deploy_tool.MULTI_HOST in deploy_tool.SITE_OVERLAYS and deploy_tool.WORKER_HOST not in deploy_tool.SITE_OVERLAYS
    assert '--multi-host' in uapctl.MODE_FLAGS and '--worker-host' in uapctl.MODE_FLAGS
    example = (DEPLOY / '.env.example').read_text(encoding='utf-8')
    for key in ('UAP_CLUSTER_BIND_IP', 'UAP_CLUSTER_NETWORK', 'UAP_SHARED_NFS_SERVER', 'UAP_SHARED_NFS_PATH', 'UAP_REMOTE_WORKER_URLS',
                'UAP_REMOTE_WORKER_PROCESSES', 'UAP_CLUSTER_FINGERPRINT', 'UAP_WORKER_HOST_BIND_IP', 'UAP_WORKER_HOST_S3_ENDPOINT'):
        assert '\n' + key + '=' in example or '\n# ' + key + '=' in example, key


def cluster(**changes):
    values = {'UAP_DATA_MODE': 'live', 'UAP_RELEASE_MODE': 'strict', 'UAP_ENVIRONMENT_ID': 'bank-live', 'UAP_EXTERNAL_WRITES_FROZEN': 'false',
              'UAP_SERVICE_TOKEN': 'TEST_ONLY-service-token-0123456789', 'UAP_SECRET_KEY': 'TEST_ONLY-secret-key',
              'UAP_CLUSTER_BIND_IP': '10.20.0.11', 'UAP_CLUSTER_NETWORK': 'uap-cluster', 'UAP_SHARED_NFS_SERVER': 'nfs.bank.internal',
              'UAP_SHARED_NFS_PATH': '/exports/uap-worker', 'UAP_REMOTE_WORKER_URLS': 'http://10.20.0.12:8092,http://10.20.0.13:8092',
              'UAP_REMOTE_WORKER_PROCESSES': '4'}
    values.update(changes)
    return {key: value for key, value in values.items() if value is not None}


FILES = ['deploy/compose.yaml', 'deploy/compose.multi-host.yaml']


def test_main_host_check_accepts_a_private_cluster_and_counts_remote_workers(tmp_path):
    deploy_tool.validate_deployment(cluster(), FILES, tmp_path)
    deploy_tool.validate_deployment(cluster(UAP_SHARED_NFS_SERVER='10.20.0.5'), FILES, tmp_path)
    # 10 + (1 local replica + temporal-worker + 4 remote) x (10 + 4 + 4) + 2 x 20 + 20 + 10
    assert deploy_tool.connection_budget(cluster()) == (188, 250)
    with pytest.raises(RuntimeError, match='need up to 260'):  # 8 local replicas + 4 remote processes
        deploy_tool.validate_deployment(cluster(UAP_WORKER_REPLICAS='8', UAP_REMOTE_WORKER_PROCESSES='1',
                                                UAP_REMOTE_WORKER_URLS='http://10.20.0.12:8092'), FILES, tmp_path)
    deploy_tool.validate_deployment(cluster(UAP_WORKER_REPLICAS='8', UAP_POSTGRES_MAX_CONNECTIONS='320'), FILES, tmp_path)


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
    ({'UAP_REMOTE_WORKER_URLS': 'https://10.20.0.12:8092'}, 'UAP_REMOTE_WORKER_URLS'),
    ({'UAP_REMOTE_WORKER_URLS': 'http://worker2.bank.internal:8092'}, 'UAP_REMOTE_WORKER_URLS'),
    ({'UAP_REMOTE_WORKER_URLS': 'http://8.8.8.8:8092'}, 'secondary host'),
    ({'UAP_REMOTE_WORKER_URLS': 'http://10.20.0.11:8092'}, 'must not name the main host'),
    ({'UAP_REMOTE_WORKER_URLS': 'http://10.20.0.12:8092,http://10.20.0.12:8092'}, 'distinct'),
    ({'UAP_REMOTE_WORKER_PROCESSES': None}, 'UAP_REMOTE_WORKER_PROCESSES'),
    ({'UAP_REMOTE_WORKER_PROCESSES': '65'}, 'UAP_REMOTE_WORKER_PROCESSES'),
    ({'UAP_CLUSTER_FINGERPRINT': 'f' * 64}, 'UAP_CLUSTER_FINGERPRINT differs'),
])
def test_main_host_check_refuses_an_unsafe_or_incomplete_cluster(tmp_path, changes, message):
    with pytest.raises(RuntimeError, match=message):
        deploy_tool.validate_deployment(cluster(**changes), FILES, tmp_path)


def test_cross_host_is_live_and_standard_worker_only(tmp_path):
    with pytest.raises(RuntimeError, match='standard Worker image only'):
        deploy_tool.validate_deployment(cluster(), FILES + ['deploy/compose.pdf.yaml'], tmp_path)
    mock = cluster(UAP_DATA_MODE='mock', UAP_ENVIRONMENT_ID='bank-mock', BANKING_MOCK_TOKEN='x' * 32)
    with pytest.raises(RuntimeError, match='live deployments only'):
        deploy_tool.validate_deployment(mock, ['deploy/compose.yaml', 'deploy/compose.mock.yaml', 'deploy/compose.multi-host.yaml'], tmp_path)
    with pytest.raises(RuntimeError, match='Unsupported'):
        deploy_tool.validate_deployment(cluster(), FILES + ['deploy/compose.worker-host.yaml'], tmp_path)


def secondary_values(**changes):
    values = cluster()
    values.update(UAP_CLUSTER_FINGERPRINT=deploy_tool.cluster_fingerprint(values), UAP_WORKER_HOST_BIND_IP='10.20.0.12',
                  UAP_WORKER_HOST_S3_ENDPOINT='http://10.20.0.11:9000')
    values.update(changes)
    return {key: value for key, value in values.items() if value is not None}


def test_secondary_host_shares_the_main_hosts_keys_share_and_address(tmp_path):
    deploy_tool.validate_deployment(secondary_values(), [deploy_tool.WORKER_HOST], tmp_path)
    # The main host accepts the same fingerprint once it is copied into its own file.
    deploy_tool.validate_deployment(cluster(UAP_CLUSTER_FINGERPRINT=secondary_values()['UAP_CLUSTER_FINGERPRINT']), FILES, tmp_path)
    fingerprint = deploy_tool.cluster_fingerprint(cluster())
    assert len(fingerprint) == 64 and 'TEST_ONLY' not in fingerprint
    for key in deploy_tool.CLUSTER_SHARED_KEYS:  # any drift in a shared value changes it
        assert deploy_tool.cluster_fingerprint(cluster(**{key: 'TEST_ONLY-other-value'})) != fingerprint, key


@pytest.mark.parametrize('changes, message', [
    ({'UAP_CLUSTER_FINGERPRINT': None}, 'Copy UAP_CLUSTER_FINGERPRINT'),
    ({'UAP_SECRET_KEY': 'TEST_ONLY-rotated-on-main-only'}, 'UAP_CLUSTER_FINGERPRINT differs'),
    ({'UAP_SHARED_NFS_PATH': '/exports/other'}, 'UAP_CLUSTER_FINGERPRINT differs'),
    ({'UAP_WORKER_HOST_BIND_IP': '10.20.0.11'}, 'main host address'),
    ({'UAP_WORKER_HOST_BIND_IP': '10.20.0.99'}, 'Add http://10.20.0.99:8092 to UAP_REMOTE_WORKER_URLS'),
    ({'UAP_WORKER_HOST_BIND_IP': '100.64.0.1'}, 'UAP_WORKER_HOST_BIND_IP'),
    ({'UAP_WORKER_HOST_S3_ENDPOINT': None}, 'UAP_WORKER_HOST_S3_ENDPOINT'),
    ({'UAP_WORKER_HOST_S3_ENDPOINT': 'http://10.20.0.11:9000/bucket'}, 'UAP_WORKER_HOST_S3_ENDPOINT'),
    ({'UAP_DATA_MODE': 'mock', 'UAP_ENVIRONMENT_ID': 'bank-mock'}, 'live deployments only'),
])
def test_secondary_host_check_refuses_drift_and_mistakes(tmp_path, changes, message):
    with pytest.raises(RuntimeError, match=message):
        deploy_tool.validate_deployment(secondary_values(**changes), [deploy_tool.WORKER_HOST], tmp_path)


@pytest.mark.parametrize('command', ['backup', 'restore', 'upgrade', 'rollback', 'recovery-check', 'images-export'])
def test_secondary_host_cannot_back_up_restore_or_upgrade(monkeypatch, tmp_path, command):
    extra = {'backup': ['--output', 'x'], 'restore': ['--bundle', 'x', '--confirm-backup', 'y'], 'rollback': ['--bundle', 'x', '--confirm-backup', 'y'],
             'upgrade': ['--backup', 'x', '--release', 'y', '--output', 'z', '--confirm-release', 'w'], 'recovery-check': ['--bundle', 'x', '--output', 'y'],
             'images-export': ['--output', 'x', '--inventory', 'y', '--qualification', 'z']}[command]
    monkeypatch.setattr(sys, 'argv', ['deploy_tool.py', '--env-file', str(tmp_path / 'missing.env'), '--worker-host', command, *extra])
    with pytest.raises(RuntimeError, match='secondary host'):
        deploy_tool.main()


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
