"""Platform release gate (ADR 0006), drill upgrades and the delivery drill record format.

These are file-level guards with test-only sample evidence written into pytest's temporary directory. The sample
evidence exercises the gate logic only; it is never delivery or release evidence.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
PLATFORM = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


gate = module('platform_release_gate', SCRIPTS / 'release-gate.py')
deploy = module('platform_release_deploy_tool', SCRIPTS / 'deploy_tool.py')
drill = module('platform_release_drill', SCRIPTS / 'delivery-drill.py')
central = module('platform_release_central', PLATFORM / 'local' / 'central_verify.py')
rights_template = module('platform_rights_template', SCRIPTS / 'rights-review-template.py')
IMAGES = sorted('sha256:' + hashlib.sha256(name.encode()).hexdigest() for name in ('core', 'worker'))


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
    return path


def sample_evidence(root, *, operations=None, central_status='PASSED_REQUESTED_LOCAL_SCOPE', profile='platform'):
    steps = [{'name': name, 'status': 'PASS', 'exitCode': 0} for name in sorted(gate.PLATFORM_STEPS)]
    write(root / 'central' / 'summary.json', {'status': central_status, 'profile': profile, 'sourceChangedDuringVerification': False,
                                              'sourceAfter': {'sha256': 'a' * 64}, 'steps': steps})
    checks = []
    for name in sorted(operations if operations is not None else gate.PLATFORM_OPERATIONS):
        evidence = root / 'operations' / name / 'log.txt'
        evidence.parent.mkdir(parents=True, exist_ok=True)
        evidence.write_text('test-only sample evidence\n', encoding='utf-8')
        checks.append({'id': name, 'simulated': False, 'observations': [{'name': 'exit', 'actual': 0, 'expected': 0}],
                       'evidenceFiles': [{'path': name + '/log.txt', 'sha256': gate.file_sha(evidence)}]})
    write(root / 'operations' / 'deployment-acceptance.json', {'kind': 'DEPLOYMENT_ACCEPTANCE', 'dataMode': 'live', 'imageIds': IMAGES, 'checks': checks})
    write(root / 'recovery' / 'recovery-check.json', {'kind': 'RECOVERY_DATABASE_CHECK', 'externalWritesFrozen': True, 'checks': {'packageCount': True}})
    write(root / 'images.json', [{'id': value} for value in IMAGES])


def run_gate(root, monkeypatch, *extra):
    output = root / ('gate-%d' % len(list(root.glob('gate-*'))))
    argv = ['release-gate.py', '--images', str(root / 'images.json'), '--central', str(root / 'central' / 'summary.json'),
            '--operations', str(root / 'operations' / 'deployment-acceptance.json'), '--recovery', str(root / 'recovery' / 'recovery-check.json'),
            '--output', str(output), *extra]
    monkeypatch.setattr(sys, 'argv', argv)
    with pytest.raises(SystemExit):
        gate.main()
    return output / 'release-gate.json'


def test_platform_gate_reports_honest_states_and_stays_closed_without_capacity_inventory_and_rights(tmp_path, monkeypatch):
    sample_evidence(tmp_path)
    path = run_gate(tmp_path, monkeypatch)
    report = json.loads(path.read_text(encoding='utf-8'))
    assert report['kind'] == 'PLATFORM_RELEASE_QUALIFICATION' and report['readyForPlatformRelease'] is False
    assert report['gateStates'] == {'imageIdentity': 'PASSED', 'centralizedTests': 'PASSED', 'measuredCapacity': 'NOT_RUN',
                                    'frozenRecoveryDatabase': 'PASSED', 'deploymentDrills': 'PASSED', 'dependencyInventory': 'NOT_RUN',
                                    'distributionRights': 'BLOCKED'}
    assert 'twoRealModels' not in report['gates'] and 'sixBankingApplications' not in report['gates']
    assert gate.verify_report(path)['kind'] == 'PLATFORM_RELEASE_QUALIFICATION'


def test_forged_platform_gate_booleans_are_recomputed_and_rejected(tmp_path, monkeypatch):
    sample_evidence(tmp_path)
    path = run_gate(tmp_path, monkeypatch)
    report = json.loads(path.read_text(encoding='utf-8'))
    report['gates'] = {key: True for key in report['gates']}
    report['readyForPlatformRelease'] = report['releaseEligible'] = True
    path.write_text(json.dumps(report), encoding='utf-8')
    with pytest.raises(ValueError, match='Claimed gates differ'):
        gate.verify_report(path)
    with pytest.raises(ValueError, match='Claimed gates differ'):
        deploy.qualification(path, [{'id': value} for value in IMAGES])


def test_platform_gate_requires_every_drill_and_the_platform_central_profile(tmp_path, monkeypatch):
    sample_evidence(tmp_path / 'a', operations=gate.PLATFORM_OPERATIONS - {'rollback'})
    report = json.loads(run_gate(tmp_path / 'a', monkeypatch).read_text(encoding='utf-8'))
    assert report['gateStates']['deploymentDrills'] == 'FAILED'
    sample_evidence(tmp_path / 'b', central_status='LOCAL_PASSED_LIVE_NOT_RUN', profile='full')
    report = json.loads(run_gate(tmp_path / 'b', monkeypatch).read_text(encoding='utf-8'))
    assert report['gateStates']['centralizedTests'] == 'FAILED'
    assert set(central.PROFILE_STEPS['platform']) == gate.PLATFORM_STEPS
    assert 'banking' in central.PROFILE_STEPS['full'] and 'banking' not in central.PROFILE_STEPS['platform']


def test_platform_profile_refuses_banking_and_model_evidence(tmp_path, monkeypatch):
    sample_evidence(tmp_path)
    monkeypatch.setattr(sys, 'argv', ['release-gate.py', '--images', str(tmp_path / 'images.json'), '--models', str(tmp_path / 'images.json'),
                                      '--output', str(tmp_path / 'gate')])
    with pytest.raises(SystemExit) as stopped:
        gate.main()
    assert stopped.value.code == 2 and not (tmp_path / 'gate').exists()


def test_platform_rights_need_a_reviewer_and_an_allowed_decision_for_source_and_every_image(tmp_path):
    proof = tmp_path / 'review.pdf'
    proof.write_bytes(b'test-only')
    record = {'path': 'review.pdf', 'sha256': gate.file_sha(proof)}
    decisions = [{'kind': 'source', 'sha256': 'a' * 64, 'decision': 'allowed', 'asset': 'source', 'use': 'delivery', 'version': '1', 'evidenceFiles': [record]}]
    decisions += [{'kind': 'image', 'sha256': value.removeprefix('sha256:'), 'decision': 'allowed', 'asset': value, 'use': 'delivery', 'version': '1', 'evidenceFiles': [record]} for value in IMAGES]
    review = {'kind': 'DISTRIBUTION_RIGHTS_REVIEW', 'imageIds': IMAGES, 'sourceDigest': 'a' * 64, 'reviewer': 'legal', 'pending': [], 'assetDecisions': decisions}
    assert gate.platform_rights_review(review, tmp_path, IMAGES, 'a' * 64) is True
    assert gate.platform_rights_review({**review, 'reviewer': ''}, tmp_path, IMAGES, 'a' * 64) is False
    assert gate.platform_rights_review({**review, 'assetDecisions': decisions[:-1]}, tmp_path, IMAGES, 'a' * 64) is False


def test_qualification_names_the_platform_readiness_it_checked(tmp_path, monkeypatch):
    sample_evidence(tmp_path)
    path = run_gate(tmp_path, monkeypatch)
    with pytest.raises(RuntimeError, match='readyForPlatformRelease'):
        deploy.qualification(path, [{'id': value} for value in IMAGES])


class FakeDocker:
    def __init__(self, project, environment):
        self.project, self.values = project, {'UAP_ENVIRONMENT_ID': environment}


def bundle(root, kind, **extra):
    root.mkdir(parents=True)
    (root / 'placeholder.txt').write_text('x', encoding='utf-8')
    deploy.write_manifest(root, {'type': kind, **extra})
    return root


def upgrade_args(tmp_path, release, drill_mode):
    backup = tmp_path / 'backup'
    if not backup.exists():
        bundle(backup, 'uap-backup')
    return argparse.Namespace(backup=str(backup), release=str(release), output=str(tmp_path / 'out'), confirm_release='0' * 64,
                              schema_compatibility_reviewed=False, drill=drill_mode)


def test_drill_upgrade_only_on_drill_deployments_and_only_with_ineligible_candidates(tmp_path):
    candidate = bundle(tmp_path / 'candidate', 'uap-offline-candidate-images', releaseEligible=False)
    assert deploy.is_drill(FakeDocker('uap-drill-live', 'acme-drill-live')) is True
    assert deploy.is_drill(FakeDocker('uap-live', 'acme-drill-live')) is False
    assert deploy.is_drill(FakeDocker('uap-drills-live', 'acme-drill-live')) is False  # a complete segment only
    with pytest.raises(RuntimeError, match='only accepted for deployments'):
        deploy.upgrade(FakeDocker('uap-live', 'acme-live'), upgrade_args(tmp_path, candidate, True))
    with pytest.raises(RuntimeError, match='Unsupported manifest type'):  # without --drill a candidate is never an upgrade
        deploy.upgrade(FakeDocker('uap-drill-live', 'acme-drill-live'), upgrade_args(tmp_path, candidate, False))
    eligible = bundle(tmp_path / 'eligible', 'uap-offline-candidate-images', releaseEligible=True)
    with pytest.raises(RuntimeError, match='remain ineligible'):
        deploy.upgrade(FakeDocker('uap-drill-live', 'acme-drill-live'), upgrade_args(tmp_path, eligible, True))
    with pytest.raises(RuntimeError, match='Review schema'):  # the candidate is accepted; later checks still apply
        deploy.upgrade(FakeDocker('uap-drill-live', 'acme-drill-live'), upgrade_args(tmp_path, candidate, True))
    text = (SCRIPTS / 'deploy_tool.py').read_text(encoding='utf-8')
    assert "'DRILL_NOT_A_RELEASE' if drill else 'RELEASE_UPGRADE'" in text


def test_delivery_drill_refuses_a_deployment_without_drill_segments(tmp_path):
    root = tmp_path / 'bundle'
    root.mkdir()
    (root / 'uapctl').write_text('', encoding='utf-8')
    (root / 'manifest.json').write_text('{}', encoding='utf-8')
    env = tmp_path / 'uap.env'
    subprocess.run([sys.executable, SCRIPTS / 'generate-env.py', '--output', env, '--project', 'uap-live', '--environment-id', 'acme-live',
                    '--data-mode', 'live'], check=True, capture_output=True)
    with pytest.raises(SystemExit, match='drill segment'):
        drill.main(['--env-file', str(env), '--bundle', str(root), '--work', str(tmp_path / 'w'), '--output', str(tmp_path / 'o')])
    assert not (tmp_path / 'w').exists() and not (tmp_path / 'o').exists()  # refused before writing anything


def test_delivery_drill_records_match_what_the_platform_gate_verifies(tmp_path):
    recorder = drill.Drill.__new__(drill.Drill)
    recorder.out, recorder.checks = tmp_path, []

    def passing():
        recorder.evidence('log.txt', 'test-only\n')
        recorder.observe('exit', 0, 0)
    for name in sorted(gate.PLATFORM_OPERATIONS):
        recorder.step(name, passing)
    report = {'kind': 'DEPLOYMENT_ACCEPTANCE', 'dataMode': 'live', 'imageIds': IMAGES, 'checks': recorder.checks}
    assert gate.operation_records(report, tmp_path, IMAGES, gate.PLATFORM_OPERATIONS, ('live', 'mock')) is True
    recorder.checks = []
    for name in sorted(gate.PLATFORM_OPERATIONS):
        recorder.step(name, passing if name != 'upgrade' else (lambda: (_ for _ in ()).throw(RuntimeError('boom'))))
    assert [c['status'] for c in recorder.checks if c['id'] == 'upgrade'] == ['FAIL']
    report['checks'] = recorder.checks
    assert gate.operation_records(report, tmp_path, IMAGES, gate.PLATFORM_OPERATIONS, ('live', 'mock')) is False
    assert set(drill.STEPS) == gate.PLATFORM_OPERATIONS
    assert 'delivery-drill.py' in deploy.CONFIG_SCRIPT_FILES  # bundles carry the drill


def test_rights_review_draft_lists_every_asset_and_keeps_the_gate_blocked(tmp_path):
    bundle = tmp_path / 'bundle'
    write(bundle / 'manifest.json', {'images': [{'reference': 'uap/objectstore:2025-04-22', 'id': IMAGES[0]}, {'reference': 'uap/core:1.0.0', 'id': IMAGES[1]}]})
    write(tmp_path / 'summary.json', {'profile': 'platform', 'sourceAfter': {'sha256': 'a' * 64}})
    rights_template.main(['--bundle', str(bundle), '--central', str(tmp_path / 'summary.json'), '--output', str(tmp_path / 'draft')])
    review = json.loads((tmp_path / 'draft' / 'distribution-rights-review.json').read_text(encoding='utf-8'))
    assert review['imageIds'] == IMAGES and review['sourceDigest'] == 'a' * 64 and review['reviewer'] == ''
    assert {d['decision'] for d in review['assetDecisions']} == {'pending'} and len(review['pending']) == 3
    assert 'AGPL' in next(d['note'] for d in review['assetDecisions'] if d['asset'].startswith('uap/objectstore'))
    assert gate.platform_rights_review(review, tmp_path / 'draft', IMAGES, 'a' * 64) is False
    with pytest.raises(SystemExit, match='profile platform'):
        write(tmp_path / 'full.json', {'profile': 'full', 'sourceAfter': {'sha256': 'a' * 64}})
        rights_template.main(['--bundle', str(bundle), '--central', str(tmp_path / 'full.json'), '--output', str(tmp_path / 'draft-2')])


def test_objectstore_source_target_does_not_change_the_default_runtime_stage():
    text = (PLATFORM / 'deploy' / 'Dockerfile.objectstore').read_text(encoding='utf-8')
    stages = [line.split() for line in text.splitlines() if line.startswith('FROM ')]
    assert stages[-1][1] == 'debian:bookworm-slim'  # the default build target stays the runtime image
    assert ['FROM', 'scratch', 'AS', 'source'] in stages
    assert 'rights-review-template.py' in deploy.CONFIG_SCRIPT_FILES


def test_site_overlays_do_not_block_an_upgrade_but_image_selecting_modes_do():
    base, external, pdf = 'deploy/compose.yaml', 'deploy/compose.external-s3.yaml', 'deploy/compose.pdf.yaml'
    assert deploy.same_release_modes([base], [base, external])  # found in the 2026-11-20 external-storage drill
    assert deploy.same_release_modes([base], [base, 'deploy/compose.egress.yaml', external])
    assert not deploy.same_release_modes([base], [base, pdf])
    assert not deploy.same_release_modes([base, pdf], [base])


def test_platform_images_are_retagged_per_release_and_nothing_else_changes():
    mapping = {'uap/worker:1.0.0': 'uap/worker:1.0.0-abc', 'uap/objectstore:2025-04-22': 'uap/objectstore:1.0.0-abc'}
    text = ('{"image": "uap/worker:1.0.0", "x": "uap/worker:1.0.0-old", "y": "myuap/worker:1.0.0",\n'
            ' "o": "uap/objectstore:2025-04-22", "p": "pgvector/pgvector:0.8.0-pg16"}\nimage: uap/worker:1.0.0\n')
    out = deploy.retag_compose(text, mapping)
    assert out.count('uap/worker:1.0.0-abc') == 2 and 'uap/worker:1.0.0-old' in out and 'myuap/worker:1.0.0"' in out
    assert 'uap/objectstore:1.0.0-abc' in out and 'pgvector/pgvector:0.8.0-pg16' in out
    assert deploy.PLATFORM_IMAGE.fullmatch('uap/core:1.0.0') and not deploy.PLATFORM_IMAGE.fullmatch('quay.io/keycloak/keycloak:26.3.4')


def test_release_tags_follow_the_version_and_the_tested_source(tmp_path):
    (tmp_path / 'VERSION').write_text('1.2.3\n', encoding='utf-8')
    plain = argparse.Namespace(release_tag=None)
    assert deploy.release_tag(plain, {'sourceDigest': 'ab' * 32}, tmp_path) == '1.2.3-' + 'ab' * 6
    assert deploy.release_tag(plain, None, tmp_path).startswith('1.2.3-candidate-')
    assert deploy.release_tag(argparse.Namespace(release_tag='custom_1.0'), None, tmp_path) == 'custom_1.0'
    for bad in ('-starts-with-dash', 'has space', 'x' * 129):
        with pytest.raises(RuntimeError):
            deploy.release_tag(argparse.Namespace(release_tag=bad), None, tmp_path)
    with pytest.raises(RuntimeError):
        deploy.release_tag(plain, {'sourceDigest': ''}, tmp_path)
    assert deploy.platform_version(PLATFORM) == (PLATFORM / 'VERSION').read_text(encoding='utf-8').strip()
    assert 'VERSION' in deploy.CONFIG_ROOT_FILES
