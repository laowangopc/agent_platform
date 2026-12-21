"""Static guards for the Compose delivery package.

Each test pins a defect that only showed up when the stack was actually built and started (2026-11-13/14), so the
package cannot silently drift from the running system again. These are file checks, not a live qualification.
"""
import re
import importlib.machinery
import importlib.util
import json
from pathlib import Path

import yaml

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
    for kind in ('worker', 'worker.pdf', 'worker.query'):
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
    for kind in ('core', 'semantic', 'worker', 'worker.pdf', 'worker.query', 'studio', 'dsh', 'objectstore', 'banking-mock'):
        text = dockerfile(kind)
        assert '# syntax=' not in text, kind  # would pull docker/dockerfile from Docker Hub at build time
        assert 'id=uap_build_ca,required=false' in text, kind
    assert compose['secrets']['uap_build_ca']['file'] == '${UAP_BUILD_CA_FILE:-./no-build-ca.pem}'
    assert (DEPLOY / 'no-build-ca.pem').read_bytes() == b''  # default must be an empty file inside the project directory
    for name in ('core', 'semantic', 'worker', 'studio', 'dsh-host', 'minio'):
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
        assert env['UAP_WORKBENCH_ENABLED'] == 'true' and 'UAP_DSH_GATEWAY_SECRET' in services[name]['secrets']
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
    # Images built locally are never pulled: services that reuse a platform image without a build section
    # (objectstore-init, temporal-worker) would otherwise make Compose look for uap/* in a public registry.
    assert uapctl.COMPOSE['pull'] == ['pull', '--ignore-buildable', '--policy', 'missing']
    assert uapctl.main(['no-such-command']) == 2


def test_object_storage_is_built_from_pinned_sources_not_pulled():
    # The upstream minio/minio and minio/mc images for the pinned releases are no longer published (2026-11-13).
    text = (DEPLOY / 'compose.yaml').read_text(encoding='utf-8')
    assert 'minio/minio:' not in text and 'minio/mc:' not in text
    image = services['minio']['image']
    assert image.startswith('uap/objectstore:') and services['storage-init']['image'] == image
    assert services['minio']['build']['dockerfile'] == 'deploy/Dockerfile.objectstore'
    assert services['storage-init']['entrypoint'] == ['/bin/sh', '/scripts/init.sh']  # uses the mc client inside the same image
    text = dockerfile('objectstore')
    for needed in ('ARG UAP_MINIO_RELEASE=RELEASE.2025-04-22T22-12-26Z', 'ARG UAP_MC_RELEASE=RELEASE.2025-04-16T18-13-26Z',
                   'FROM golang:1.24.2-bookworm', 'GOTOOLCHAIN=local', 'CGO_ENABLED=0', '-trimpath',
                   'cmd.ReleaseTag=${UAP_MINIO_RELEASE}', 'cmd.ReleaseTag=${UAP_MC_RELEASE}',  # --version reports the pinned release
                   'go version -m /out/minio', 'v0\\.0\\.0-$(pseudo "${UAP_MINIO_RELEASE}")',  # module pseudo-version matches the tag
                   'SHA256SUMS', 'org.opencontainers.image.licenses="AGPL-3.0-only"', 'USER 10001:10001'):
        assert needed in text, needed
    assert image.split(':', 1)[1] == '2025-04-22'  # image tag follows the pinned server release date
    for name in ('Dockerfile.objectstore', 'Dockerfile.objectstore.dockerignore'):
        assert name in deploy_tool.CONFIG_DEPLOY_FILES and (DEPLOY / name).is_file(), name
    inventory = (SCRIPTS / 'license-inventory.py').read_text(encoding='utf-8')
    assert 'uap/objectstore image are AGPL-3.0' in inventory


def test_offline_bundle_is_operable_without_a_source_checkout(tmp_path):
    # Found in the 2026-11-18 offline drill: the bundle had no uapctl and no create-admin.py.
    deploy_tool.copy_configs(tmp_path, PLATFORM)
    assert (tmp_path / 'uapctl').is_file() and (tmp_path / 'uapctl').stat().st_mode & 0o100
    for name in ('deploy_tool.py', 'generate-env.py', 'create-admin.py'):
        assert (tmp_path / 'scripts' / name).is_file(), name
    for name in ('compose.yaml', '.env.example', 'minio/init.sh', 'Dockerfile.objectstore', 'no-build-ca.pem'):
        assert (tmp_path / 'deploy' / name).is_file(), name
    # Found in the 2026-11-19 drill: importing a module from the bundle wrote scripts/__pycache__, after which the
    # bundle no longer matched its manifest and offline-import refused it.
    import os
    import subprocess
    import sys
    env = {k: v for k, v in os.environ.items() if k != 'PYTHONDONTWRITEBYTECODE'}
    for argv in ([tmp_path / 'uapctl', 'drill', '--help'], [tmp_path / 'scripts' / 'delivery-drill.py', '--help']):
        subprocess.run([sys.executable, *argv], check=True, capture_output=True, env=env)
    assert not list(tmp_path.rglob('__pycache__'))


class _Docker:
    project = 'uap-restore-live'
    values = {'UAP_ENVIRONMENT_ID': 'acme-live', 'UAP_DATA_MODE': 'live'}

    def require_frozen(self):
        pass


def _recovery_check(tmp_path, monkeypatch, baseline, actual):
    import argparse
    case = tmp_path / ('case-%d' % len(list(tmp_path.iterdir())))
    bundle = case / 'backup'
    bundle.mkdir(parents=True)
    (bundle / 'manifest.json').write_text('{}', encoding='utf-8')
    (bundle / 'recovery-state.json').write_text(json.dumps(baseline), encoding='utf-8')
    data = {'environmentId': 'acme-live', 'dataMode': 'live', 'project': 'uap-live'}
    monkeypatch.setattr(deploy_tool, 'verify_bundle', lambda value, expected=None: (bundle, data))
    monkeypatch.setattr(deploy_tool, 'database_inventory', lambda docker: actual)
    output = case / 'check'
    args = argparse.Namespace(bundle=str(bundle), output=str(output))
    try:
        deploy_tool.recovery_check(_Docker(), args)
    except RuntimeError:
        pass  # a failed check is reported in the evidence file as well as raised
    return json.loads((output / 'recovery-check.json').read_text(encoding='utf-8'))


def test_recovery_check_covers_agent_invocation_tables_and_accepts_older_backups(tmp_path, monkeypatch):
    sql = deploy_tool.database_inventory.__code__.co_consts
    text = ' '.join(c for c in sql if isinstance(c, str)) + deploy_tool.WORKER_STATE_SQL
    for table in ('agent_channels', 'agent_sessions', 'agent_turns'):
        assert 'FROM ' + table in text, table
    old = {'packageCount': 1, 'objectCount': 0, 'snapshotCount': 0, 'snapshotDigest': 'a', 'artifactCount': 0, 'artifactDigest': 'b',
           'harnessSessionCount': 0, 'unknownEffects': 0, 'activeJobs': 0, 'uncertainChanges': 0}
    new = dict(old, channelDigest='c1', agentSessionCount=2, agentSessionDigest='s', agentTurnCount=3, agentTurnDigest='t',
               harnessRunCount=1, harnessEventDigest='e', skillInvocationCount=1, skillStepDigest='k', actionReceiptDigest='a', workbenchTenantSchemas=1)
    assert all(key in text for key in deploy_tool.LATER_RECOVERY_CHECKS)
    report = _recovery_check(tmp_path, monkeypatch, new, dict(new))
    assert report['passed'] is True and set(deploy_tool.LATER_RECOVERY_CHECKS) <= set(report['checks'])
    report = _recovery_check(tmp_path, monkeypatch, new, dict(new, channelDigest='changed'))
    assert report['passed'] is False and [k for k, v in report['checks'].items() if not v] == ['channelDigest']
    report = _recovery_check(tmp_path, monkeypatch, old, dict(new))  # backup taken before these checks existed
    assert report['passed'] is True and not set(deploy_tool.LATER_RECOVERY_CHECKS) & set(report['checks'])


def test_semantic_image_ships_the_libraries_its_manifest_class_path_names():
    # Found 2026-11-18: the image held only semantic.jar, so every reasoning/explanation request failed with
    # NoClassDefFoundError (owlexplanation is deliberately kept outside the shaded jar).
    pom = (PLATFORM / 'semantic' / 'pom.xml').read_text(encoding='utf-8')
    assert '<Class-Path>lib/owlexplanation-5.0.1.jar lib/telemetry-5.0.0.jar</Class-Path>' in pom
    assert '<outputDirectory>${project.build.directory}/lib</outputDirectory>' in pom
    assert 'COPY --from=build /build/target/lib /app/lib' in dockerfile('semantic')


def external_values(**overrides):
    values = {'UAP_S3_ENDPOINT': 'https://s3.customer.example', 'UAP_STORAGE_NETWORK': 'uap-storage', 'UAP_S3_BUCKET': 'uap-assets'}
    values.update(overrides)
    return values


def test_external_storage_settings_are_validated():
    import pytest
    deploy_tool.validate_external_storage(external_values())
    deploy_tool.validate_external_storage(external_values(UAP_S3_ENDPOINT='http://10.0.0.5:9000', UAP_S3_ALLOW_HTTP='true'))
    for bad in (external_values(UAP_S3_ENDPOINT='http://s3.customer.example'),           # plain HTTP needs an explicit opt-in
                external_values(UAP_S3_ENDPOINT='https://user:pw@s3.customer.example'),  # no credentials in the URL
                external_values(UAP_S3_ENDPOINT='https://s3.customer.example/bucket'),   # no path
                external_values(UAP_S3_ENDPOINT='https://minio:9000'),                   # not the built-in service
                external_values(UAP_STORAGE_NETWORK=''), external_values(UAP_S3_BUCKET='Bad_Bucket'),
                external_values(UAP_S3_CA_FILE='relative/ca.pem')):
        with pytest.raises(RuntimeError):
            deploy_tool.validate_external_storage(bad)


def test_external_storage_overlay_drops_minio_and_its_backup_volume():
    text = (DEPLOY / 'compose.external-s3.yaml').read_text(encoding='utf-8')
    for needed in ('profiles: [builtin-object-storage]', 'storage-init: !reset null', '${UAP_S3_ENDPOINT:?required}',
                   'name: ${UAP_STORAGE_NETWORK:?required}', '/etc/uap/s3-ca.pem:ro'):
        assert needed in text, needed
    assert 'deploy/compose.external-s3.yaml' in deploy_tool.COMPOSE_FILES and 'compose.external-s3.yaml' in deploy_tool.CONFIG_DEPLOY_FILES
    assert '--external-s3' in uapctl.MODE_FLAGS

    class Selection:
        values = {'UAP_DATA_MODE': 'live'}
        compose_files = ['deploy/compose.yaml', 'deploy/compose.external-s3.yaml']
        external_storage = deploy_tool.Docker.external_storage
    selection = Selection()
    assert 'minio-data' not in deploy_tool.Docker.data_volumes(selection)
    selection.compose_files = ['deploy/compose.yaml']
    assert 'minio-data' in deploy_tool.Docker.data_volumes(selection)
    assert "verify=object_store_ca()" in (PLATFORM / 'worker' / 'uap_worker' / 'knowledge.py').read_text(encoding='utf-8')


SECRET_NAMES = set(deploy_tool.SECRET_KEYS) | {'UAP_MODEL_API_KEY', 'UAP_EMBEDDING_API_KEY'}


def test_credentials_reach_containers_only_as_secret_files():
    # No credential in any service environment (`docker inspect` would show it); every secret comes from the env file.
    for name, service in services.items():
        for key, value in service.get('environment', {}).items():
            assert key not in SECRET_NAMES and not any('${' + secret in str(value) for secret in SECRET_NAMES), (name, key)
        assert set(service.get('secrets', [])) <= set(compose['secrets']), name
    observability = yaml.safe_load((DEPLOY / 'compose.observability.yaml').read_text(encoding='utf-8'))
    gateway_login = yaml.safe_load((DEPLOY / 'compose.production-observability.yaml').read_text(encoding='utf-8'))
    declared = {**compose['secrets'], **observability['secrets'], **gateway_login['secrets']}
    for secret in SECRET_NAMES:
        # Compose cannot inject environment-sourced secrets into read-only containers (found 2026-11-20): file sources.
        assert declared[secret] == {'file': '${UAP_SECRETS_DIR:?required}/' + secret}, secret
    assert set(observability['secrets']) == {'UAP_GRAFANA_ADMIN_PASSWORD', 'UAP_ALERT_WEBHOOK_URL'}
    assert set(gateway_login['secrets']) == {'UAP_OBSERVABILITY_COOKIE_SECRET', 'UAP_OBSERVABILITY_CLIENT_SECRET'}
    mock = (DEPLOY / 'compose.mock.yaml').read_text(encoding='utf-8')
    assert 'BANKING_MOCK_TOKEN: ${' not in mock and 'file: ${UAP_SECRETS_DIR:?required}/BANKING_MOCK_TOKEN' in mock
    # Each service receives only what it consumes.
    assert services['semantic']['secrets'] == ['UAP_SERVICE_TOKEN']
    assert 'UAP_MINIO_PASSWORD' not in services['worker']['secrets'] and 'UAP_DATABASE_PASSWORD' not in services['worker']['secrets']
    assert services['studio'].get('secrets') is None
    # File-native consumers and the wrapper for images that cannot read files.
    assert services['postgres']['environment']['POSTGRES_PASSWORD_FILE'] == '/run/secrets/UAP_POSTGRES_ADMIN_PASSWORD'
    assert services['minio']['environment']['MINIO_ROOT_PASSWORD_FILE'] == '/run/secrets/UAP_MINIO_PASSWORD'
    assert services['core']['environment']['SPRING_CONFIG_IMPORT'] == 'optional:configtree:/run/secrets/'
    assert services['keycloak']['entrypoint'][:2] == ['/bin/sh', '/uap/secret-env.sh'] and services['keycloak']['entrypoint'][-1] == '/opt/keycloak/bin/kc.sh'
    assert services['temporal']['entrypoint'][-1] == '/etc/temporal/entrypoint.sh' and services['temporal']['command'] == ['autosetup']
    assert services['worker']['environment']['UAP_KNOWLEDGE_DSN'] == 'postgresql://knowledge_app@postgres:5432/uap_knowledge'
    assert 'secret-env.sh' in deploy_tool.CONFIG_DEPLOY_FILES and (DEPLOY / 'secret-env.sh').is_file()


def test_secret_env_wrapper_exports_only_named_files_and_runs_the_original_entrypoint(tmp_path):
    import subprocess
    secrets = tmp_path / 'run' / 'secrets'
    secrets.mkdir(parents=True)
    (secrets / 'UAP_TEMPORAL_DB_PASSWORD').write_text('s3cret-value\n', encoding='utf-8')
    script = (DEPLOY / 'secret-env.sh').read_text(encoding='utf-8').replace('/run/secrets/', str(secrets) + '/')
    wrapper = tmp_path / 'secret-env.sh'
    wrapper.write_text(script, encoding='utf-8')
    done = subprocess.run(['sh', str(wrapper), 'POSTGRES_PWD=UAP_TEMPORAL_DB_PASSWORD', '--', 'sh', '-c', 'printf "%s|%s" "$POSTGRES_PWD" "$0"', 'arg0'],
                          capture_output=True, text=True, env={'PATH': '/usr/bin:/bin'})
    assert done.returncode == 0 and done.stdout == 's3cret-value|arg0'
    missing = subprocess.run(['sh', str(wrapper), 'X=NOT_THERE', '--', 'true'], capture_output=True, text=True, env={'PATH': '/usr/bin:/bin'})
    assert missing.returncode == 65
    bad = subprocess.run(['sh', str(wrapper), 'X=../etc', '--', 'true'], capture_output=True, text=True, env={'PATH': '/usr/bin:/bin'})
    assert bad.returncode == 64


def test_secret_files_are_derived_from_the_environment_file(tmp_path, monkeypatch):
    import os
    env = tmp_path / 'uap.env'
    env.write_text('x', encoding='utf-8')
    values = {key: 'v-' + key for key in deploy_tool.SECRET_KEYS}
    monkeypatch.delenv('UAP_SECRETS_DIR', raising=False)
    directory = deploy_tool.materialize_secrets(env, values)
    assert directory == tmp_path / 'uap.env.secrets' and os.environ['UAP_SECRETS_DIR'] == str(directory)
    assert oct(directory.stat().st_mode & 0o777) == '0o700'
    assert (directory / 'UAP_SERVICE_TOKEN').read_text(encoding='utf-8') == 'v-UAP_SERVICE_TOKEN'
    assert (directory / 'UAP_MODEL_API_KEY').read_text(encoding='utf-8') == ''  # optional keys exist, empty
    values['UAP_SERVICE_TOKEN'] = 'rotated'
    deploy_tool.materialize_secrets(env, values)
    assert (directory / 'UAP_SERVICE_TOKEN').read_text(encoding='utf-8') == 'rotated'
    assert not list(directory.glob('.*.tmp'))


def test_worker_state_lives_in_postgresql_and_existing_installs_gain_the_role():
    import re
    for name in ('worker', 'temporal-worker'):
        env = services[name]['environment']
        assert env['UAP_WORKER_STATE_DSN'] == env['UAP_HARNESS_POSTGRES_DSN'] == 'postgresql://worker_app@postgres:5432/uap_worker'
        assert 'UAP_WORKER_DB_PASSWORD' in services[name]['secrets']
        assert env['UAP_WORKBENCH_RUN_LEASE_SECONDS'] == '45'  # workbench runs are leased, not reset by other Workers
        assert services[name]['depends_on']['db-bootstrap'] == {'condition': 'service_completed_successfully'}
    bootstrap = services['db-bootstrap']
    assert bootstrap['entrypoint'] == ['bash', '/scripts/10-init.sh'] and bootstrap['restart'] == 'no' and bootstrap['read_only'] is True
    assert bootstrap['depends_on'] == {'postgres': {'condition': 'service_healthy'}} and 'UAP_POSTGRES_ADMIN_PASSWORD' in bootstrap['secrets']
    script = (DEPLOY / 'postgres' / '10-init.sh').read_text(encoding='utf-8')
    assert "CREATE ROLE worker_app" in script and "CREATE DATABASE uap_worker OWNER worker_app" in script
    assert 'CREATE DATABASE keycloak OWNER' not in script.replace("SELECT 'CREATE DATABASE keycloak OWNER", '')  # every create is guarded
    assert 'UAP_WORKER_DB_PASSWORD' in deploy_tool.SECRET_KEYS
    assert 'UAP_WORKER_DB_PASSWORD=GENERATE_A_UNIQUE_SECRET' in (DEPLOY / '.env.example').read_text(encoding='utf-8')
    registered = (PLATFORM / 'worker' / 'uap_worker' / 'state_import.py').read_text(encoding='utf-8')
    stores = re.search(r'return \[(.*?)\]\n', registered.split('def registered_stores')[1], re.S).group(1)
    drill = load('parity_drill', SCRIPTS / 'delivery-drill.py')
    assert stores.count('STORE') + stores.count('ACTIONS') == drill.WORKER_STATE_STORES
    assert 'db-bootstrap' in drill.ONE_SHOT
    assert 'from integration_mvp.store import Store' in drill.WORKBENCH_PROBE and drill.has_workbench_postgres(PLATFORM)
    assert "NOT LIKE 'workbench:%'" in deploy_tool.WORKER_STATE_SQL and 'workbenchTenantSchemas' in deploy_tool.LATER_RECOVERY_CHECKS


def test_add_missing_appends_new_template_keys_without_touching_existing_values(tmp_path):
    import subprocess
    import sys
    env = tmp_path / 'old.env'
    env.write_text('COMPOSE_PROJECT_NAME=uap-live\nUAP_SERVICE_TOKEN=keep-me\n', encoding='utf-8')
    subprocess.run([sys.executable, SCRIPTS / 'generate-env.py', '--add-missing', '--output', env], check=True, capture_output=True)
    text = env.read_text(encoding='utf-8')
    assert text.startswith('COMPOSE_PROJECT_NAME=uap-live\nUAP_SERVICE_TOKEN=keep-me\n')
    values = dict(line.split('=', 1) for line in text.splitlines() if '=' in line and not line.startswith('#'))
    assert len(values['UAP_WORKER_DB_PASSWORD']) == 64 and values['UAP_SERVICE_TOKEN'] == 'keep-me'
    assert re.fullmatch(r'[0-9a-f]{32}', values['UAP_OBSERVABILITY_COOKIE_SECRET'])  # oauth2-proxy takes 16/24/32 bytes
    before = text
    subprocess.run([sys.executable, SCRIPTS / 'generate-env.py', '--add-missing', '--output', env], check=True, capture_output=True)
    assert env.read_text(encoding='utf-8') == before  # repeating adds nothing


def test_banking_extension_is_a_separate_image_selected_only_by_its_overlay():
    # 2026-11-22: the banking extension moved to platform/core-banking and is not in the standard Core image.
    text = dockerfile('core')
    assert 'FROM eclipse-temurin:21.0.9_10-jre-jammy AS core' in text and 'FROM core AS core-banking' in text
    assert text.rstrip().splitlines()[-1] == 'FROM core'  # the default target is the standard image
    assert 'ENV LOADER_PATH=/app/extensions' in text and 'core-1.0.0-exec.jar' in text
    banking = yaml.safe_load((DEPLOY / 'compose.banking.yaml').read_text(encoding='utf-8'))['services']['core']
    assert banking['image'] == 'uap/core-banking:1.0.0' and banking['build']['target'] == 'core-banking'
    assert 'deploy/compose.banking.yaml' in deploy_tool.COMPOSE_FILES and 'compose.banking.yaml' in deploy_tool.CONFIG_DEPLOY_FILES
    pom = (PLATFORM / 'core' / 'pom.xml').read_text(encoding='utf-8')
    assert '<classifier>exec</classifier><layout>ZIP</layout>' in pom
    kernel = {p.name for p in (PLATFORM / 'core' / 'src' / 'main' / 'java' / 'io' / 'uap' / 'core').glob('*.java')}
    extension = {p.name for p in (PLATFORM / 'core-banking' / 'src' / 'main' / 'java' / 'io' / 'uap' / 'banking').glob('*.java')}
    assert not any(name.startswith(('Bank', 'ExternalBanking')) for name in kernel) and len(extension) == 9
    # 2026-11-22: own package, found through Spring Boot auto-configuration; the kernel never names it.
    imports = PLATFORM / 'core-banking' / 'src' / 'main' / 'resources' / 'META-INF' / 'spring' / 'org.springframework.boot.autoconfigure.AutoConfiguration.imports'
    assert imports.read_text(encoding='utf-8').strip() == 'io.uap.banking.BankingAutoConfiguration'


def test_an_upgrade_may_add_the_banking_extension_but_never_drop_it():
    base, mock, banking, pdf = 'deploy/compose.yaml', 'deploy/compose.mock.yaml', 'deploy/compose.banking.yaml', 'deploy/compose.pdf.yaml'
    # Backups recorded before the split ran banking inside Core: selecting the extension now is the same deployment.
    assert deploy_tool.same_selection([base, mock], [base, mock, banking])
    assert deploy_tool.same_selection([base], [base, banking]) and deploy_tool.same_selection([base, banking], [base, banking])
    assert not deploy_tool.same_selection([base, banking], [base]) and not deploy_tool.same_selection([base], [base, pdf])
    assert deploy_tool.same_release_modes([base, banking], [base])
    assert not deploy_tool.same_release_modes([base], [base, banking])


def test_observability_overlay_is_pinned_internal_and_exports_only_when_selected():
    # 2026-11-23 (ADR 0007): instrumentation is always present; the overlay adds the collectors and turns export on.
    overlay = yaml.safe_load((DEPLOY / 'compose.observability.yaml').read_text(encoding='utf-8'))['services']
    images = {name: service['image'] for name, service in overlay.items() if 'image' in service}
    assert images == {'otel-collector': 'otel/opentelemetry-collector-contrib:0.128.0', 'jaeger': 'jaegertracing/jaeger:2.6.0',
                      'prometheus': 'prom/prometheus:v3.4.1', 'alertmanager': 'prom/alertmanager:v0.28.1', 'grafana': 'grafana/grafana:12.0.2'}
    for name in images:
        service = overlay[name]
        assert service['read_only'] is True and service['cap_drop'] == ['ALL'] and 'backend' in service['networks'], name
        assert all(port.startswith('${UAP_BIND_IP:-127.0.0.1}:') for port in service.get('ports', [])), name
    assert overlay['core']['environment'] == {'MANAGEMENT_OTLP_TRACING_ENDPOINT': 'http://otel-collector:4318/v1/traces'}
    for name in ('worker', 'temporal-worker', 'semantic'):
        assert overlay[name]['environment'] == {'OTEL_EXPORTER_OTLP_ENDPOINT': 'http://otel-collector:4318'}, name
    for name, service in services.items():  # the base file never exports
        assert not any(key.startswith(('OTEL_EXPORTER', 'MANAGEMENT_OTLP')) for key in service.get('environment', {})), name
    assert services['core']['environment']['UAP_MANAGEMENT_PORT'] == '9464' and services['worker']['environment']['UAP_METRICS_PORT'] == '9464'
    assert 'deploy/compose.observability.yaml' in deploy_tool.SITE_OVERLAYS and 'deploy/compose.observability.yaml' in deploy_tool.COMPOSE_FILES
    for name in deploy_tool.OBSERVABILITY_FILES:
        assert (DEPLOY / 'observability' / name).is_file() and 'observability/' + name in deploy_tool.CONFIG_DEPLOY_FILES, name
    collector = yaml.safe_load((DEPLOY / 'observability' / 'collector.yaml').read_text(encoding='utf-8'))
    assert collector['processors']['redaction']['allow_all_keys'] is False
    # Found in the 2026-11-23 drill: the processor filters resource attributes too; without these every span arrived
    # in Jaeger as missing-service-name.
    assert {'service.name', 'service.namespace'} <= set(collector['processors']['redaction']['allowed_keys'])
    assert 'redaction' in collector['service']['pipelines']['traces']['processors']
    gateway = (DEPLOY / 'nginx.conf').read_text(encoding='utf-8')
    assert 'actuator' not in gateway and '9464' not in gateway  # metrics never go through the public gateway


# The Studio image's own nginx, and the production gateway with the files it includes under --observability.
GATEWAYS = {'studio': ('nginx.conf',),
            'production': ('nginx.production.conf.template', 'nginx.observability-internal.conf', 'nginx.observability-locations.conf')}


def test_gateways_reresolve_every_backend_instead_of_pinning_the_startup_address():
    # Found in the 2026-12-12 Compose retest: proxy_pass to a literal service name is resolved once at start, so a
    # recreated Core returned 502, a scaled Core only got traffic on the old replica, and the gateway would not start
    # while a backend name did not resolve. Every backend is now an upstream re-resolved through Docker's DNS.
    import re
    found = {}
    for gateway, names in GATEWAYS.items():
        upstreams = {}
        passes = []
        for name in names:
            text = (DEPLOY / name).read_text(encoding='utf-8')
            for upstream, server in re.findall(r'upstream ([\w-]+) \{ zone \1 64k; server ([\w.-]+:\d+) resolve; \}', text):
                assert upstream not in upstreams, (gateway, upstream)
                upstreams[upstream] = server
            assert len(re.findall(r'^\s*upstream ', text, re.M)) == len(re.findall(r'upstream [\w-]+ \{ zone [\w-]+ 64k; server \S+ resolve; \}', text)), name
            passes += re.findall(r'proxy_pass http://([^/;\s]+)', text)
        assert 'resolver 127.0.0.11 valid=10s ipv6=off;' in (DEPLOY / names[0]).read_text(encoding='utf-8'), gateway
        assert passes and set(passes) <= set(upstreams), (gateway, passes)
        found[gateway] = set(upstreams.values())
    assert found['studio'] == {'core:8088'}
    assert found['production'] == {'core:8088', 'studio:8080', 'keycloak:8080', 'grafana-gateway:3000', 'jaeger:16686', 'oauth2-proxy:4180'}

def test_strategy_signing_seed_stays_in_core_and_the_workers_get_only_the_public_key():
    # Phase 4 slice 3, Ed25519 since 2026-12-21: Core signs approved ranking strategies; the Workers verify with the public key.
    assert 'UAP_STRATEGY_SIGNING_KEY' in deploy_tool.SECRET_KEYS
    assert 'UAP_STRATEGY_VERIFY_KEY' not in deploy_tool.SECRET_KEYS  # public, not a secret
    assert compose['secrets']['UAP_STRATEGY_SIGNING_KEY'] == {'file': '${UAP_SECRETS_DIR:?required}/UAP_STRATEGY_SIGNING_KEY'}
    assert 'UAP_STRATEGY_SIGNING_KEY' in services['core']['secrets']
    for name in ('worker', 'temporal-worker'):
        assert 'UAP_STRATEGY_SIGNING_KEY' not in services[name]['secrets'], name
        assert services[name]['environment']['UAP_STRATEGY_VERIFY_KEY'] == '${UAP_STRATEGY_VERIFY_KEY:?required}', name
    assert 'UAP_STRATEGY_VERIFY_KEY' not in services['core'].get('environment', {})
    template = (DEPLOY / '.env.example').read_text(encoding='utf-8')
    assert 'UAP_STRATEGY_SIGNING_KEY=GENERATE_BASE64_32_BYTE_KEY' in template
    assert 'UAP_STRATEGY_VERIFY_KEY=DERIVE_STRATEGY_VERIFY_KEY' in template
    application = (DEPLOY.parent / 'core/src/main/resources/application.yml').read_text(encoding='utf-8')
    assert 'strategy-signing-key: ${UAP_STRATEGY_SIGNING_KEY:}' in application
    assert 'ed25519_stdlib.py' in deploy_tool.CONFIG_SCRIPT_FILES
    for name in ('core', 'worker', 'temporal-worker'):  # key rotation: earlier public keys still trusted, may be empty
        assert services[name]['environment']['UAP_STRATEGY_RETIRED_VERIFY_KEYS'] == '${UAP_STRATEGY_RETIRED_VERIFY_KEYS:-}', name
    assert '\nUAP_STRATEGY_RETIRED_VERIFY_KEYS=\n' in template
    application = (DEPLOY.parent / 'core/src/main/resources/application.yml').read_text(encoding='utf-8')
    assert 'strategy-retired-verify-keys: ${UAP_STRATEGY_RETIRED_VERIFY_KEYS:}' in application


def _env_values(path):
    return dict(line.split('=', 1) for line in path.read_text(encoding='utf-8').splitlines() if '=' in line and not line.startswith('#'))


def _public_key_by_openssl(tmp_path, seed_value):
    import base64
    import shutil
    import subprocess
    openssl = shutil.which('openssl')
    assert openssl, 'openssl is part of the CI image and of the documented offline check'
    key = tmp_path / 'seed.der'
    key.write_bytes(bytes.fromhex('302e020100300506032b657004220420') + base64.b64decode(seed_value))
    spki = subprocess.run([openssl, 'pkey', '-inform', 'DER', '-in', str(key), '-pubout', '-outform', 'DER'], check=True, capture_output=True).stdout
    return base64.b64encode(spki[-32:]).decode('ascii')


def test_a_new_credential_file_has_a_seed_and_its_matching_public_key(tmp_path):
    import base64
    import subprocess
    import sys
    env = tmp_path / 'new.env'
    subprocess.run([sys.executable, SCRIPTS / 'generate-env.py', '--output', env], check=True, capture_output=True)
    values = _env_values(env)
    assert len(base64.b64decode(values['UAP_STRATEGY_SIGNING_KEY'], validate=True)) == 32
    assert values['UAP_STRATEGY_VERIFY_KEY'] == _public_key_by_openssl(tmp_path, values['UAP_STRATEGY_SIGNING_KEY'])
    assert deploy_tool.strategy_verify_key(values['UAP_STRATEGY_SIGNING_KEY']) == values['UAP_STRATEGY_VERIFY_KEY']
    deploy_tool.env_file(env)  # a matching pair passes
    other = deploy_tool.strategy_verify_key(base64.b64encode(bytes(32)).decode('ascii'))
    env.write_text(env.read_text(encoding='utf-8').replace(values['UAP_STRATEGY_VERIFY_KEY'], other), encoding='utf-8')
    import pytest
    with pytest.raises(RuntimeError, match='UAP_STRATEGY_VERIFY_KEY'):
        deploy_tool.env_file(env)


def test_uapctl_loads_deploy_tool_by_path_and_the_key_check_still_works(tmp_path):
    # 2026-12-21 CI: uapctl loads deploy_tool.py by file path, so the scripts directory is not on sys.path.
    import subprocess
    import sys
    env = tmp_path / 'uap.env'
    subprocess.run([sys.executable, SCRIPTS / 'generate-env.py', '--output', env], check=True, capture_output=True)
    probe = ("import importlib.util, sys; sys.path = [p for p in sys.path if not p.rstrip('/').endswith('scripts')]; "
             "spec = importlib.util.spec_from_file_location('uap_deploy_tool', sys.argv[1]); tool = importlib.util.module_from_spec(spec); "
             "spec.loader.exec_module(tool); tool.env_file(sys.argv[2]); print('ok')")
    result = subprocess.run([sys.executable, '-I', '-c', probe, str(SCRIPTS / 'deploy_tool.py'), str(env)], capture_output=True, text=True, cwd=tmp_path)
    assert result.stdout.strip() == 'ok', result.stderr


def test_rotating_the_strategy_key_keeps_the_old_public_key_trusted_and_everything_else(tmp_path):
    import subprocess
    import sys
    env = tmp_path / 'uap.env'
    subprocess.run([sys.executable, SCRIPTS / 'generate-env.py', '--output', env], check=True, capture_output=True)
    before = env.read_text(encoding='utf-8')
    first = _env_values(env)
    assert first['UAP_STRATEGY_RETIRED_VERIFY_KEYS'] == ''
    rotate = [sys.executable, SCRIPTS.parent / 'uapctl', 'init', '--rotate-strategy-key', '--output', str(env)]
    done = subprocess.run(rotate, check=True, capture_output=True, text=True)
    second = _env_values(env)
    assert second['UAP_STRATEGY_SIGNING_KEY'] != first['UAP_STRATEGY_SIGNING_KEY']
    assert second['UAP_STRATEGY_VERIFY_KEY'] == _public_key_by_openssl(tmp_path, second['UAP_STRATEGY_SIGNING_KEY'])
    assert second['UAP_STRATEGY_RETIRED_VERIFY_KEYS'] == first['UAP_STRATEGY_VERIFY_KEY']
    for key in ('UAP_STRATEGY_SIGNING_KEY', 'UAP_STRATEGY_VERIFY_KEY', 'UAP_STRATEGY_RETIRED_VERIFY_KEYS'):
        assert second[key] not in done.stdout + done.stderr  # no key value printed
    unchanged = {k: v for k, v in first.items() if not k.startswith('UAP_STRATEGY_')}
    assert {k: v for k, v in second.items() if not k.startswith('UAP_STRATEGY_')} == unchanged
    assert len(env.read_text(encoding='utf-8').splitlines()) == len(before.splitlines())
    deploy_tool.env_file(env)  # the rotated file validates
    subprocess.run(rotate, check=True, capture_output=True)
    third = _env_values(env)
    assert third['UAP_STRATEGY_RETIRED_VERIFY_KEYS'].split(',') == [first['UAP_STRATEGY_VERIFY_KEY'], second['UAP_STRATEGY_VERIFY_KEY']]
    deploy_tool.env_file(env)


def test_the_retired_key_list_is_validated(tmp_path):
    import base64
    import pytest
    import subprocess
    import sys
    env = tmp_path / 'uap.env'
    subprocess.run([sys.executable, SCRIPTS / 'generate-env.py', '--output', env], check=True, capture_output=True)
    values = _env_values(env)
    text = env.read_text(encoding='utf-8')
    other = lambda n: deploy_tool.strategy_verify_key(base64.b64encode(bytes([n]) * 32).decode('ascii'))
    for retired in ['c2hvcnQ=', 'not-base64!', other(1) + ',' + other(1), values['UAP_STRATEGY_VERIFY_KEY'], ','.join(other(n) for n in range(1, 10))]:
        env.write_text(text.replace('UAP_STRATEGY_RETIRED_VERIFY_KEYS=\n', 'UAP_STRATEGY_RETIRED_VERIFY_KEYS=' + retired + '\n'), encoding='utf-8')
        with pytest.raises(RuntimeError, match='UAP_STRATEGY_RETIRED_VERIFY_KEYS'):
            deploy_tool.env_file(env)
    env.write_text(text.replace('UAP_STRATEGY_RETIRED_VERIFY_KEYS=\n', 'UAP_STRATEGY_RETIRED_VERIFY_KEYS=' + ','.join(other(n) for n in range(1, 9)) + '\n'), encoding='utf-8')
    deploy_tool.env_file(env)


def test_an_upgrade_adds_a_strategy_signing_key_of_32_bytes(tmp_path):
    import base64
    import subprocess
    import sys
    env = tmp_path / 'old.env'
    env.write_text('COMPOSE_PROJECT_NAME=uap-live\n', encoding='utf-8')
    subprocess.run([sys.executable, SCRIPTS / 'generate-env.py', '--add-missing', '--output', env], check=True, capture_output=True)
    values = _env_values(env)
    assert len(base64.b64decode(values['UAP_STRATEGY_SIGNING_KEY'], validate=True)) == 32
    assert values['UAP_STRATEGY_SIGNING_KEY'] != values['UAP_SECRET_KEY']
    assert values['UAP_STRATEGY_VERIFY_KEY'] == _public_key_by_openssl(tmp_path, values['UAP_STRATEGY_SIGNING_KEY'])


def test_an_upgrade_keeps_the_existing_seed_and_derives_its_public_key(tmp_path):
    import base64
    import secrets
    import subprocess
    import sys
    seed = base64.b64encode(secrets.token_bytes(32)).decode('ascii')
    env = tmp_path / 'old.env'
    env.write_text('COMPOSE_PROJECT_NAME=uap-live\nUAP_STRATEGY_SIGNING_KEY=' + seed + '\n', encoding='utf-8')
    subprocess.run([sys.executable, SCRIPTS / 'generate-env.py', '--add-missing', '--output', env], check=True, capture_output=True)
    values = _env_values(env)
    assert values['UAP_STRATEGY_SIGNING_KEY'] == seed
    assert values['UAP_STRATEGY_VERIFY_KEY'] == _public_key_by_openssl(tmp_path, seed)


def test_governed_query_overlay_replaces_both_workers_with_a_separate_wren_environment():
    # Phase 4 slice 4 item 5 (user decision 2026-12-08: optional image + overlay; the standard image has no WrenAI).
    overlay = json.loads((DEPLOY / 'compose.query.yaml').read_text(encoding='utf-8'))['services']
    assert overlay['worker']['image'] == overlay['temporal-worker']['image'] == 'uap/worker-query:1.0.0'
    assert overlay['worker']['build']['dockerfile'] == 'deploy/Dockerfile.worker.query'
    text = dockerfile('worker.query')
    assert '--require-hashes' in text and 'worker/governed_query/requirements.lock' in text and 'UAP_WREN_PYTHON=/opt/uap/wren-venv/bin/python' in text
    assert 'wren' not in dockerfile('worker').lower()
    base, query = dockerfile('worker').splitlines(), dockerfile('worker.query').splitlines()
    assert [line for line in base if line.startswith(('FROM ', 'ARG ', 'COPY ', 'WORKDIR ', 'USER ', 'CMD '))] == \
        [line for line in query if line.startswith(('FROM ', 'ARG ', 'COPY ', 'WORKDIR ', 'USER ', 'CMD ')) and 'governed_query' not in line]
    assert 'deploy/compose.query.yaml' in deploy_tool.COMPOSE_FILES and 'compose.query.yaml' in deploy_tool.CONFIG_DEPLOY_FILES
    lock = (DEPLOY.parent / 'worker/governed_query/requirements.lock').read_text(encoding='utf-8')
    assert 'wrenai==0.18.0' in lock and 'wren-core-py==0.8.2' in lock and '--hash=sha256:' in lock


def test_governed_query_and_pdf_overlays_are_exclusive(tmp_path):
    import argparse
    import pytest
    with pytest.raises(RuntimeError, match='select only one'):
        deploy_tool.Docker(argparse.Namespace(env_file=str(tmp_path / 'missing.env'), project=None, deployment_root=None, pdf=True, governed_query=True))


def test_production_observability_puts_grafana_and_jaeger_behind_keycloak_and_platform_admin():
    # 2026-12-11: --production --observability serves both UIs under /observability/ on the Studio host.
    overlay = yaml.safe_load((DEPLOY / 'compose.production-observability.yaml').read_text(encoding='utf-8'))
    proxy = overlay['services']['oauth2-proxy']
    assert proxy['image'] == 'quay.io/oauth2-proxy/oauth2-proxy:v7.12.0' and proxy['read_only'] is True and proxy['cap_drop'] == ['ALL']
    assert proxy['networks'] == ['backend'] and 'ports' not in proxy
    env = proxy['environment']
    assert env['OAUTH2_PROXY_CLIENT_ID'] == 'uap-observability' and env['OAUTH2_PROXY_CODE_CHALLENGE_METHOD'] == 'S256'
    assert env['OAUTH2_PROXY_CLIENT_SECRET_FILE'] == '/run/secrets/UAP_OBSERVABILITY_CLIENT_SECRET'
    assert proxy['depends_on']['observability-client'] == {'condition': 'service_completed_successfully'}
    # The confidential client is registered by an idempotent one-shot container on every start; no realm import change.
    client = overlay['services']['observability-client']
    assert client['image'] == 'quay.io/keycloak/keycloak:26.3.4' and client['restart'] == 'no' and client['networks'] == ['backend']
    assert set(client['secrets']) == {'UAP_KEYCLOAK_ADMIN_PASSWORD', 'UAP_OBSERVABILITY_CLIENT_SECRET'}
    script = (DEPLOY / 'keycloak/observability-client.sh').read_text(encoding='utf-8')
    assert '"publicClient":false' in script and '/oauth2/callback"]' in script and '"included.custom.audience":"uap-core"' in script
    assert 'uap-observability' not in (DEPLOY / 'keycloak/uap-realm.json').read_text(encoding='utf-8')
    assert 'keycloak/observability-client.sh' in deploy_tool.CONFIG_DEPLOY_FILES
    assert env['OAUTH2_PROXY_COOKIE_SECURE'] == 'true' and env['OAUTH2_PROXY_COOKIE_NAME'].startswith('__Host-')
    assert env['OAUTH2_PROXY_COOKIE_SECRET_FILE'] == '/run/secrets/UAP_OBSERVABILITY_COOKIE_SECRET'
    assert env['OAUTH2_PROXY_UPSTREAMS'] == 'http://gateway:8081/observability/' and env['OAUTH2_PROXY_PASS_ACCESS_TOKEN'] == 'true'
    grafana = overlay['services']['grafana']['environment']
    assert grafana['GF_AUTH_PROXY_ENABLED'] == 'true' and grafana['GF_AUTH_PROXY_WHITELIST'] == '${UAP_GATEWAY_IP:-172.30.240.2}'
    assert grafana['GF_USERS_AUTO_ASSIGN_ORG_ROLE'] == 'Viewer'
    # The gateway reaches Grafana only through a backend-only alias, so its source is always the fixed gateway address.
    assert overlay['services']['grafana']['networks']['backend'] == {'aliases': ['grafana-gateway']}
    internal = (DEPLOY / 'nginx.observability-internal.conf').read_text(encoding='utf-8')
    locations = (DEPLOY / 'nginx.observability-locations.conf').read_text(encoding='utf-8')
    # Every proxied UI request is authorized by Core; the Grafana user comes from Core, never from the browser.
    assert internal.count('auth_request /_uap_observability_access;') == 2 and 'proxy_pass http://uap-core/api/observability/access;' in internal
    assert 'proxy_set_header X-WEBAUTH-USER $uap_user;' in internal and '$upstream_http_x_uap_username' in internal
    assert 'proxy_pass http://uap-grafana;' in internal and 'proxy_pass_request_headers off;' in internal
    assert 'proxy_set_header X-WEBAUTH-USER "";' in locations and 'proxy_set_header X-Forwarded-Access-Token "";' in locations
    assert 'listen 8081;' in internal and '8081' not in (DEPLOY / 'compose.production.yaml').read_text(encoding='utf-8')
    template = (DEPLOY / 'nginx.production.conf.template').read_text(encoding='utf-8')
    assert 'include /tmp/uap/observability/http.d/*.conf;' in template and 'include /tmp/uap/observability/studio.d/*.conf;' in template
    entry = (DEPLOY / 'tls-entrypoint.sh').read_text(encoding='utf-8')
    assert 'UAP_OBSERVABILITY_GATEWAY' in entry
    # Selected only with both flags, shipped with every bundle, and a site overlay like --observability.
    files = 'deploy/compose.production-observability.yaml'
    assert files in deploy_tool.COMPOSE_FILES and files in deploy_tool.SITE_OVERLAYS
    for name in ('compose.production-observability.yaml', 'nginx.observability-locations.conf', 'nginx.observability-internal.conf'):
        assert name in deploy_tool.CONFIG_DEPLOY_FILES, name
    assert {'UAP_OBSERVABILITY_COOKIE_SECRET', 'UAP_OBSERVABILITY_CLIENT_SECRET'} <= set(deploy_tool.SECRET_KEYS)
    assert 'UAP_OBSERVABILITY_COOKIE_SECRET=GENERATE_32_CHARACTER_SECRET' in (DEPLOY / '.env.example').read_text(encoding='utf-8')


def test_generated_credentials_pass_validation_including_the_observability_cookie_secret(tmp_path):
    import subprocess
    import sys
    env = tmp_path / 'uap.env'
    subprocess.run([sys.executable, SCRIPTS / 'generate-env.py', '--output', env], check=True, capture_output=True)
    _, values = deploy_tool.env_file(env)
    assert re.fullmatch(r'[0-9a-f]{32}', values['UAP_OBSERVABILITY_COOKIE_SECRET'])
    env.write_text(env.read_text(encoding='utf-8').replace(values['UAP_OBSERVABILITY_COOKIE_SECRET'], 'z' * 40), encoding='utf-8')
    import pytest
    with pytest.raises(RuntimeError, match='UAP_OBSERVABILITY_COOKIE_SECRET'):
        deploy_tool.env_file(env)


def test_production_backend_network_keeps_the_gateway_address_out_of_dynamic_allocation(tmp_path):
    # 2026-12-11: containers started before the gateway took its fixed address ("Address already in use").
    production = (DEPLOY / 'compose.production.yaml').read_text(encoding='utf-8')  # uses Compose's !reset tag
    networks = yaml.safe_load(production[production.index('\nnetworks:\n'):])
    ipam = networks['networks']['backend']['ipam']['config'][0]
    assert ipam['ip_range'] == '${UAP_BACKEND_DYNAMIC_RANGE:-172.30.240.128/25}'
    assert 'UAP_BACKEND_DYNAMIC_RANGE=172.30.240.128/25' in (DEPLOY / '.env.example').read_text(encoding='utf-8')
    import pytest
    certificate = tmp_path / 'tls.pem'
    certificate.write_text('TEST_ONLY', encoding='utf-8')
    values = {'UAP_DATA_MODE': 'mock', 'UAP_RELEASE_MODE': 'strict', 'UAP_ENVIRONMENT_ID': 'site-mock', 'UAP_EXTERNAL_WRITES_FROZEN': 'true',
              'BANKING_MOCK_TOKEN': 'x' * 32, 'UAP_HTTPS_PORT': '443', 'UAP_STUDIO_HOSTNAME': 'studio.example.test',
              'UAP_IDENTITY_HOSTNAME': 'id.example.test', 'UAP_PUBLIC_STUDIO_URL': 'https://studio.example.test',
              'UAP_PUBLIC_IDENTITY_URL': 'https://id.example.test', **{key: str(certificate) for key in deploy_tool.TLS_KEYS}}
    files = ['deploy/compose.yaml', 'deploy/compose.mock.yaml', 'deploy/compose.production.yaml']
    deploy_tool.validate_deployment(values, files, tmp_path / 'deployment')
    for dynamic in ('172.30.240.0/25', '10.0.0.0/25', 'not-a-network'):
        with pytest.raises(RuntimeError, match='UAP_BACKEND_DYNAMIC_RANGE'):
            deploy_tool.validate_deployment({**values, 'UAP_BACKEND_DYNAMIC_RANGE': dynamic}, files, tmp_path / 'deployment')
    deploy_tool.validate_deployment({**values, 'UAP_BACKEND_SUBNET': '10.9.0.0/24', 'UAP_GATEWAY_IP': '10.9.0.2',
                                     'UAP_BACKEND_DYNAMIC_RANGE': '10.9.0.64/26'}, files, tmp_path / 'deployment')


def test_worker_replicas_are_set_by_one_bounded_value_and_core_reaches_each(tmp_path):
    import pytest
    compose = json.loads((DEPLOY / 'compose.yaml').read_text(encoding='utf-8'))
    worker = compose['services']['worker']
    assert worker['scale'] == '${UAP_WORKER_REPLICAS:-1}' and 'container_name' not in worker
    assert 'worker-data:/var/lib/uap/worker' in worker['volumes']  # replicas on one host share the tenant files
    assert worker['environment']['UAP_WORKER_STATE_DSN'].startswith('postgresql://')  # and the state database
    assert 'UAP_WORKER_REPLICAS=1' in (DEPLOY / '.env.example').read_text(encoding='utf-8')
    values = {'UAP_DATA_MODE': 'mock', 'UAP_RELEASE_MODE': 'strict', 'UAP_ENVIRONMENT_ID': 'site-mock',
              'UAP_EXTERNAL_WRITES_FROZEN': 'true', 'BANKING_MOCK_TOKEN': 'x' * 32}
    files = ['deploy/compose.yaml', 'deploy/compose.mock.yaml']
    for count in ('1', '2', '8'):
        deploy_tool.validate_deployment({**values, 'UAP_WORKER_REPLICAS': count}, files, tmp_path / 'deployment')
    deploy_tool.validate_deployment(values, files, tmp_path / 'deployment')  # absent: one replica
    for count in ('0', '9', '10', '-1', 'two', ''):
        with pytest.raises(RuntimeError, match='UAP_WORKER_REPLICAS'):
            deploy_tool.validate_deployment({**values, 'UAP_WORKER_REPLICAS': count}, files, tmp_path / 'deployment')
    # Core re-resolves the Worker name and does not keep a connection to one replica for long.
    dockerfile = (DEPLOY / 'Dockerfile.core').read_text(encoding='utf-8')
    options = re.search(r'^ENV JDK_JAVA_OPTIONS="([^"]*)"$', dockerfile, re.M)
    assert options and '-Dsun.net.inetaddr.ttl=10' in options[1].split()
    assert '-Djdk.httpclient.keepalive.timeout=15' in options[1].split()


def test_database_connection_budget_fits_postgres_max_connections(tmp_path):
    """Phase 3 (2026-12-21): every pool on the shared PostgreSQL server is explicit and their sum leaves headroom."""
    import pytest

    def default(value):
        match = re.fullmatch(r'\$\{([A-Z0-9_]+):-(\d+)\}', value)
        assert match, value
        return match.group(1), int(match.group(2))

    command = services['postgres']['command']
    assert command[:2] == ['postgres', '-c'] and command[2].startswith('max_connections=')
    wired = dict([default(command[2].split('=', 1)[1]),
                  default(services['core']['environment']['UAP_DATABASE_POOL_SIZE']),
                  default(services['worker']['environment']['UAP_WORKER_DB_POOL_SIZE']),
                  default(services['temporal-worker']['environment']['UAP_WORKER_DB_POOL_SIZE']),
                  default(services['worker']['environment']['UAP_KNOWLEDGE_DB_POOL_SIZE']),
                  default(services['worker']['environment']['UAP_HARNESS_DB_POOL_SIZE']),
                  default(services['temporal']['environment']['SQL_MAX_CONNS']),
                  default(services['keycloak']['environment']['KC_DB_POOL_MAX_SIZE'])])
    # compose, .env.example and the deploy check agree on the names and default values
    assert wired == deploy_tool.CONNECTION_BUDGET_DEFAULTS
    example = (DEPLOY / '.env.example').read_text(encoding='utf-8')
    for key, value in wired.items():
        assert f'\n{key}={value}\n' in example, key
    for key in ('UAP_WORKER_DB_POOL_SIZE', 'UAP_KNOWLEDGE_DB_POOL_SIZE', 'UAP_HARNESS_DB_POOL_SIZE'):
        assert services['worker']['environment'][key] == services['temporal-worker']['environment'][key], key
    # defaults fit even at the largest allowed number of Worker replicas: 10 + 9 x (10 + 4 + 4) + 40 + 20 + 10
    used, limit = deploy_tool.connection_budget({'UAP_WORKER_REPLICAS': '8'})
    assert (used, limit) == (242, 250)
    values = {'UAP_DATA_MODE': 'mock', 'UAP_RELEASE_MODE': 'strict', 'UAP_ENVIRONMENT_ID': 'site-mock',
              'UAP_EXTERNAL_WRITES_FROZEN': 'true', 'BANKING_MOCK_TOKEN': 'x' * 32, 'UAP_WORKER_REPLICAS': '8'}
    files = ['deploy/compose.yaml', 'deploy/compose.mock.yaml']
    deploy_tool.validate_deployment(values, files, tmp_path / 'deployment')
    with pytest.raises(RuntimeError, match='UAP_POSTGRES_MAX_CONNECTIONS is 200'):
        deploy_tool.validate_deployment({**values, 'UAP_POSTGRES_MAX_CONNECTIONS': '200'}, files, tmp_path / 'deployment')
    with pytest.raises(RuntimeError, match='need up to 260'):  # knowledge pool 6 instead of 4, on 9 Worker processes
        deploy_tool.validate_deployment({**values, 'UAP_KNOWLEDGE_DB_POOL_SIZE': '6'}, files, tmp_path / 'deployment')
    deploy_tool.validate_deployment({**values, 'UAP_KNOWLEDGE_DB_POOL_SIZE': '6', 'UAP_POSTGRES_MAX_CONNECTIONS': '260'},
                                    files, tmp_path / 'deployment')
    deploy_tool.validate_deployment({**values, 'UAP_WORKER_REPLICAS': '1', 'UAP_POSTGRES_MAX_CONNECTIONS': '120'},
                                    files, tmp_path / 'deployment')  # one replica: 10 + 2 x 18 + 40 + 20 + 10 = 116
    for bad in ('0', '-1', 'ten', '10000'):
        with pytest.raises(RuntimeError, match='UAP_CORE_DB_POOL_SIZE must be a positive integer'):
            deploy_tool.validate_deployment({**values, 'UAP_CORE_DB_POOL_SIZE': bad}, files, tmp_path / 'deployment')
