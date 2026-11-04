"""Release source and recovery invariants. Synthetic fixtures do not qualify real models."""
from copy import deepcopy
from unittest.mock import AsyncMock
import pytest

from uap_worker import provenance, capabilities, authorization, workflow_api
from uap_worker.common import WorkerError, digest
from uap_worker.harness import store
from uap_worker.rendering import render
from uap_worker.common import privacy_scope, redact
from uap_worker.narrative import verify_numbers


@pytest.mark.parametrize('sources,expected', [([], 'unknown'), ([{'sourceMode':'live'}], 'live'),
    ([{'sourceMode':'mock'},{'sourceMode':'live'}], 'mixed'),
    ([{'sourceMode':'unknown'},{'sourceMode':'live'}], 'unknown')])
def test_source_aggregation_preserves_unknown(sources, expected):
    assert provenance.aggregate(sources) == expected


def test_legacy_object_sources_preserve_identity_revision_without_promoting_origin():
    context = {'snapshotId': 's1', 'sourceMode': 'live'}
    objects = [{'id': 'one', 'type': 'Thing', 'revision': 1,
                'values': {'documentNumber': 'SYNTHETIC-PRIVATE'}, 'sourceMode': 'live'}]
    result = provenance.public_result({}, context, [{'sourceMode': 'live', 'provider': 'verified-tool'}], objects)
    source = result['sources'][0]
    assert (source['id'], source['type'], source['revision']) == ('one', 'Thing', 1)
    assert source['snapshotId'] == 's1' and source['objectRevision'] == 1
    assert source['sourceMode'] == result['sourceMode'] == 'unknown'
    assert len(source['sourceDigest']) == 64 and 'values' not in source
    assert 'SYNTHETIC-PRIVATE' not in str(source)


@pytest.mark.parametrize('source_mode', ['mock', 'live'])
def test_matching_core_object_proof_is_preserved_and_enriched_without_duplicates(source_mode):
    proof = {'objectKey': 'Thing/one', 'objectRevision': 1, 'sourceMode': source_mode,
             'connectionId': 'c1', 'sourceDigest': 'a' * 64}
    context = {'snapshotId': 's1', 'sourceMode': source_mode, 'sources': [proof]}
    result = provenance.public_result({}, context, [], [{'id': 'one', 'type': 'Thing', 'revision': 1}])
    assert result['sourceMode'] == source_mode and len(result['sources']) == 1
    source = result['sources'][0]
    assert source['revision'] == 1 and source['sourceDigest'] == 'a' * 64 and source['connectionId'] == 'c1'
    assert proof == context['sources'][0] and 'revision' not in proof  # do not mutate trusted context


def test_new_object_revision_cannot_borrow_old_verified_source():
    context = {'sourceMode': 'live', 'sources': [
        {'objectKey': 'Thing/one', 'objectRevision': 1, 'sourceMode': 'live', 'sourceDigest': 'a' * 64}]}
    result = provenance.public_result({}, context, [], [{'id': 'one', 'type': 'Thing', 'revision': 2}])
    assert result['sourceMode'] == 'unknown'
    assert result['sources'][-1]['revision'] == 2 and result['sources'][-1]['sourceMode'] == 'unknown'


@pytest.mark.parametrize('source_mode', ['mock','mixed','unknown'])
def test_live_write_denies_unverified_inputs(source_mode, monkeypatch):
    monkeypatch.setenv('UAP_DATA_MODE','live')
    with pytest.raises(WorkerError) as error:
        provenance.require_write_source({'sourceMode':'live'}, {'sourceMode':source_mode})
    assert error.value.code == 'LIVE_SOURCE_REQUIRED'


def test_formal_connector_failure_has_no_mock_fallback(monkeypatch):
    monkeypatch.setenv('UAP_DATA_MODE','live')
    with pytest.raises(WorkerError):
        provenance.require_write_source({'sourceMode':'mock'}, {'sourceMode':'live'})


def test_old_journal_thread_remains_addressable_and_new_environments_are_isolated():
    old={'tenantId':'t','subject':'u','runId':'r'}
    assert store.thread(old) == digest({'tenant':'t','subject':'u','run':'r'})
    a={**old,'environmentId':'mock'}
    b={**old,'environmentId':'live'}
    assert store.thread(a) != store.thread(b)
    assert store.thread({**a,'legacyRuntimeIdentity':True}) == store.thread(old)
    assert store.thread({**a,'workflowInvocationId':'node:1'}) != store.thread({**a,'workflowInvocationId':'node:2'})


def test_derived_query_preserves_snapshot_mode_without_claiming_new_source():
    context={'sourceMode':'mock','snapshotId':'s1','sources':[{'sourceDigest':'a'*64}]}
    result=provenance.record({'id':'ontology.query','adapter':'ontology'}, {'count':3}, context)
    assert result['sourceMode']=='mock' and result['snapshotId']=='s1'
    assert result['sourceReferences']==['a'*64]


def test_source_watermark_comes_from_verified_response_but_mode_from_registration():
    value = provenance.record({'id': 'registered', 'adapter': 'http', 'version': '1.0.0', 'sourceMode': 'mock'},
                              {'dataVersion': 'source-revision-7', 'businessAsOf': '2026-10', 'sourceMode': 'live',
                               'source': {'dataOrigin': 'mixed_fixture', 'dataOrigins': {'public_source': 1, 'synthetic_fixture': 2}}}, {})
    assert value['sourceMode'] == 'mock'
    assert value['dataVersion'] == 'source-revision-7'
    assert value['asOf'] == '2026-10'
    assert value['dataOrigin'] == 'mixed_fixture'
    assert value['dataOrigins']['public_source'] == 1


def test_report_banner_uses_computed_result_mode_and_escapes_environment():
    value=render('<html><body>Report</body></html>', {}, {'sourceMode':'mixed','environmentId':'<script>'})
    assert 'data-uap-source-mode="mixed"' in value['html']
    assert '&lt;script&gt;' in value['html']


def test_sensitive_field_policy_masks_values_in_model_context_and_free_text():
    body={'context':{'sensitiveFieldNames':['documentNumber']},'inputs':{'changes':{'documentNumber':'123456789'}}}
    with privacy_scope(body):
        assert redact({'documentNumber':'123456789'})['documentNumber']=='[REDACTED]'
        assert redact('Document 123456789')=='Document [REDACTED]'
    assert redact({'documentNumber':'123456789'})['documentNumber']=='123456789'


def test_short_chinese_sensitive_values_are_protected_in_alias_and_html():
    with privacy_scope({'context': {'sensitiveFieldNames': ['contact']},
                        'inputs': {'contact': {'name': '张三'}}}):
        assert redact({'summary': '联系人张三', 'html': '<p>张三</p>'}) == {
            'summary': '联系人[REDACTED]', 'html': '<p>[REDACTED]</p>'}


def test_strict_write_cannot_use_unknown_configuration(monkeypatch):
    monkeypatch.setenv('UAP_RELEASE_MODE', 'strict')
    monkeypatch.delenv('UAP_DATA_MODE', raising=False)
    with pytest.raises(WorkerError) as error:
        provenance.require_write_source({'sourceMode': 'unknown'}, {'sourceMode': 'unknown'})
    assert error.value.code == 'WRITE_SOURCE_MODE_REQUIRED'


def test_numerical_fabrication_fails_before_report_generation():
    with pytest.raises(WorkerError) as error:
        verify_numbers('Exposure is 999.', {'exposure':120})
    assert error.value.code=='NARRATIVE_NUMBER_UNSUPPORTED'
    assert verify_numbers('Exposure is 120; utilization 90%.', {'exposure':120,'ratio':.9})['numericLiteralsChecked']==2


@pytest.mark.asyncio
async def test_change_marker_cannot_be_carried_from_a_previous_tool(monkeypatch):
    monkeypatch.setattr(capabilities,'reauthorize',AsyncMock(return_value={'allowed':True}))
    context=await capabilities._policy({'id':'other','effect':'write'},
        {'tenantId':'t','subject':'u','changeRequestVerified':True,'changeRequestId':'old'}, {})
    assert 'changeRequestVerified' not in context


@pytest.mark.asyncio
async def test_authorization_recomputes_actual_nested_arguments_in_core(monkeypatch):
    callback = AsyncMock(return_value={'allowed': True})
    monkeypatch.setattr(capabilities, 'reauthorize', callback)
    arguments = {'changes': {'ownership': 1e-7, 'beneficialOwner': 'Synthetic Person'}}
    await capabilities._policy({'id': 'update', 'effect': 'write'},
                               {'tenantId': 't', 'subject': 'u'}, arguments, 'key-1')
    received = callback.await_args.args[0]
    assert received['arguments'] == arguments
    assert received['idempotencyKey'] == 'key-1'


@pytest.mark.asyncio
async def test_temporal_duplicate_dispatch_returns_existing_workflow(monkeypatch):
    from temporalio.exceptions import WorkflowAlreadyStartedError
    temporal=AsyncMock()
    temporal.start_workflow.side_effect=WorkflowAlreadyStartedError('id','DomainWorkflow')
    monkeypatch.setattr(workflow_api,'client',AsyncMock(return_value=temporal))
    monkeypatch.setattr(workflow_api,'reauthorize',AsyncMock(return_value={'allowed':True}))
    status=AsyncMock(return_value={'status':'WAITING_APPROVAL','workflowId':'existing'})
    monkeypatch.setattr(workflow_api,'status',status)
    result=await workflow_api.start({'context':{'tenantId':'t','runId':'r','snapshotId':'s'},'workflowId':'review','package':{'id':'p'}})
    assert result['workflowId']=='existing' and result['resumedExisting'] is True
    status.assert_awaited_once_with('r','t')
