"""Static guards for the Compose delivery package.

Each test pins a defect that only showed up when the stack was actually built and started (2026-11-13/14), so the
package cannot silently drift from the running system again. These are file checks, not a live qualification.
"""
import importlib.machinery
import importlib.util
import json
from pathlib import Path

PLATFORM = Path(__file__).resolve().parents[2]
DEPLOY = PLATFORM / 'deploy'
SCRIPTS = PLATFORM / 'scripts'


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    value = importlib.util.module_from_spec(spec)
    loader.exec_module(value)
    return value


deploy_tool = load('delivery_deploy_tool', SCRIPTS / 'deploy_tool.py')
uapctl = load('delivery_uapctl', PLATFORM / 'uapctl')
compose = json.loads((DEPLOY / 'compose.yaml').read_text(encoding='utf-8'))
services = compose['services']


def dockerfile(kind):
    return (DEPLOY / f'Dockerfile.{kind}').read_text(encoding='utf-8')


def test_worker_image_contains_everything_the_worker_imports_at_start():
    for kind in ('worker', 'worker.pdf'):
        text = dockerfile(kind)
        for needed in ('COPY worker/uap_worker', 'COPY worker/integration_mvp', 'COPY collaboration /opt/uap/platform/collaboration',
                       'COPY contracts /opt/uap/platform/contracts', 'WORKDIR /opt/uap/platform/worker',
                       'UAP_HARNESS_NODE=/usr/local/bin/node', 'UAP_DSH_ROOT=/opt/uap/runtime/dsh', 'adapter.probe'):
            assert needed in text, (kind, needed)


def test_studio_image_copies_the_vite_plugins_and_manual_sources():
    text = dockerfile('studio')
    for needed in ('manualPlugin.mjs', 'manualSections.mjs', 'designSystem.mjs', 'docs/manual-images', 'docs/manual-downloads',
                   'worker/integration_mvp/web'):
        assert needed in text, needed


def test_images_do_not_need_a_remote_dockerfile_frontend_and_accept_an_extra_build_ca():
    for kind in ('core', 'semantic', 'worker', 'worker.pdf', 'studio', 'dsh', 'banking-mock'):
        text = dockerfile(kind)
        assert '# syntax=' not in text, kind  # would pull docker/dockerfile from Docker Hub at build time
        assert 'id=uap_build_ca,required=false' in text, kind
    assert compose['secrets']['uap_build_ca']['file'] == '${UAP_BUILD_CA_FILE:-./no-build-ca.pem}'
    assert (DEPLOY / 'no-build-ca.pem').read_bytes() == b''  # default must be an empty file inside the project directory
    for name in ('core', 'semantic', 'worker', 'studio', 'dsh-host'):
        assert services[name]['build']['secrets'] == ['uap_build_ca'], name


def test_dsh_host_is_part_of_the_delivery_and_of_backup_scope():
    host = services['dsh-host']
    assert host['networks'] == ['backend'] and host['read_only'] is True
    assert host['volumes'] == ['dsh-data:/var/lib/uap/dsh'] and 'dsh-data' in compose['volumes']
    assert host['depends_on']['core'] == {'condition': 'service_healthy'}
    assert host['environment']['UAP_DSH_GATEWAY_URL'] == 'http://worker:8092/collaboration/llm/v1'
    assert 'dsh-host' in deploy_tool.WRITERS and 'dsh-data' in deploy_tool.DATA_VOLUMES
    assert 'UAP_DSH_GATEWAY_SECRET' in deploy_tool.SECRET_KEYS
    for name in ('Dockerfile.dsh', 'Dockerfile.dsh.dockerignore', 'fetch-superagent.mjs', 'no-build-ca.pem'):
        assert name in deploy_tool.CONFIG_DEPLOY_FILES and (DEPLOY / name).is_file(), name


def test_workers_and_core_receive_the_settings_the_running_platform_uses():
    for name in ('worker', 'temporal-worker'):
        env = services[name]['environment']
        assert env['UAP_WORKBENCH_ENABLED'] == 'true' and env['UAP_DSH_GATEWAY_SECRET'] == '${UAP_DSH_GATEWAY_SECRET:?required}'
        for key in ('UAP_WORKBENCH_LEGACY_TENANT', 'UAP_WORKBENCH_LEGACY_ROOT', 'UAP_WORKBENCH_DATA_ROOT', 'UAP_WORKBENCH_PUBLIC_ORIGIN'):
            assert env[key], (name, key)
    core = services['core']['environment']
    for key in ('UAP_ASYNC_ENABLED', 'UAP_MAX_ACTIVE_TASKS', 'UAP_WORKBENCH_PUBLIC_ORIGIN', 'UAP_BOOTSTRAP_ADMIN_ISSUER', 'UAP_BOOTSTRAP_ADMIN_SUBJECT'):
        assert key in core, key
    template = (DEPLOY / '.env.example').read_text(encoding='utf-8')
    assert 'UAP_DSH_GATEWAY_SECRET=GENERATE_A_UNIQUE_SECRET' in template


def test_published_ports_are_reachable_but_grant_no_outbound_access():
    # Docker does not publish ports for services attached only to an internal network.
    assert compose['networks']['backend']['internal'] is True
    ingress = compose['networks']['ingress']
    assert ingress['driver_opts']['com.docker.network.bridge.enable_ip_masquerade'] == 'false'
    for name, service in services.items():
        if service.get('ports'):
            assert service['networks'] == ['backend', 'ingress'], name
        else:
            assert 'ingress' not in service.get('networks', []), name


def test_unprivileged_nginx_can_write_its_tmpfs_directories():
    for mount in services['studio']['tmpfs']:
        assert 'uid=101,gid=101' in mount, mount
    production = (DEPLOY / 'compose.production.yaml').read_text(encoding='utf-8')
    assert production.count('uid=101,gid=101') == 3


def test_health_checks_do_not_pass_during_postgres_initialisation():
    # The image's init phase runs a temporary server on the Unix socket only, then restarts.
    assert '-h 127.0.0.1' in services['postgres']['healthcheck']['test'][1]
    assert "'pg_isready', '-h', '127.0.0.1'" in (SCRIPTS / 'deploy_tool.py').read_text(encoding='utf-8')
    assert '/api/health' in services['core']['healthcheck']['test'][3]


def test_realm_declares_the_tenant_claim_attribute_as_admin_only():
    realm = json.loads((DEPLOY / 'keycloak' / 'uap-realm.json').read_text(encoding='utf-8'))
    component = realm['components']['org.keycloak.userprofile.UserProfileProvider'][0]
    profile = json.loads(component['config']['kc.user.profile.config'][0])
    attributes = {a['name']: a for a in profile['attributes']}
    assert attributes['tenant_id']['permissions'] == {'view': ['admin'], 'edit': ['admin']}
    assert 'required' not in attributes['email']  # username based accounts; do not force an email address
    assert {'username', 'email', 'firstName', 'lastName'} <= set(attributes)


def test_older_backups_without_later_volumes_remain_restorable():
    current = deploy_tool.DATA_VOLUMES
    older = [volume for volume in current if volume not in deploy_tool.LATER_VOLUMES]
    assert older == ['semantic-data', 'worker-data', 'minio-data'] and older != current


def test_uapctl_only_maps_names_onto_existing_tools():
    head, rest = uapctl.split(['--env-file', 'e.env', '--production', 'backup-dir', '--project=p', '--output', 'out'])
    assert head == ['--env-file', 'e.env', '--production', '--project=p'] and rest == ['backup-dir', '--output', 'out']
    assert uapctl.DEPLOY_TOOL['offline-export'] == 'images-export' and uapctl.DEPLOY_TOOL['check'] == 'config-check'
    assert uapctl.COMPOSE['up'] == ['up', '-d', '--no-build', '--pull', 'never']  # never builds or pulls implicitly
    assert uapctl.COMPOSE['down'] == ['down']  # never removes data volumes
    assert uapctl.main(['no-such-command']) == 2
