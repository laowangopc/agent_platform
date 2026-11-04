"""Durable human task contracts; no real identity-provider qualification is implied."""
from unittest.mock import AsyncMock
import pytest
from temporalio.exceptions import ApplicationError
from uap_worker import workflow_engine as engine


def waiting():
    instance = engine.DomainWorkflow()
    instance.tenant_id = 't'
    instance.context = {'tenantId': 't', 'subject': 'submitter'}
    instance.pending['root:review:1'] = {
        'revision': 'bound-content',
        'reviewPolicy': {'roles': ['REVIEWER'], 'distinctFromSubmitter': True,
                         'distinctFromPrevious': True},
        'inputSchema': {'type': 'object', 'required': ['opinion'],
                        'properties': {'opinion': {'type': 'string', 'minLength': 1}}}}
    return instance


def signal(subject='reviewer'):
    return {'tenantId': 't', 'nodeId': 'root:review:1', 'subject': subject,
            'decision': 'approve', 'expectedRevision': 'bound-content',
            'roles': ['REVIEWER'], 'formData': {'opinion': 'Evidence checked'}}


@pytest.mark.asyncio
@pytest.mark.parametrize('subject,roles,prior,code', [
    ('submitter', ['REVIEWER'], [], 'SEPARATE_REVIEWER_REQUIRED'),
    ('reviewer', ['OPERATOR'], [], 'REVIEW_ROLE_REQUIRED'),
    ('reviewer', ['REVIEWER'], ['reviewer'], 'SEPARATE_REVIEWER_REQUIRED')])
async def test_review_separation_uses_current_authorized_roles(monkeypatch, subject, roles, prior, code):
    instance = waiting()
    instance.reviewers = prior
    monkeypatch.setattr(engine.workflow, 'execute_activity', AsyncMock(return_value={'roles': roles}))
    with pytest.raises(ApplicationError) as error:
        await instance.approve(signal(subject))
    assert error.value.type == code
    assert instance.decisions == {}


@pytest.mark.asyncio
async def test_human_output_keeps_form_and_bound_revision(monkeypatch):
    instance = waiting()
    monkeypatch.setattr(engine.workflow, 'execute_activity', AsyncMock(return_value={'roles': ['REVIEWER']}))
    await instance.approve(signal())
    decision = instance.decisions['root:review:1']
    assert decision['formData']['opinion'] == 'Evidence checked'
    assert decision['revision'] == 'bound-content'
    with pytest.raises(ApplicationError):
        await instance.approve(signal('another'))


@pytest.mark.asyncio
async def test_human_form_is_validated_before_recording(monkeypatch):
    monkeypatch.setattr(engine, 'reauthorize', AsyncMock(return_value={'allowed': True}))
    with pytest.raises(ApplicationError):
        await engine.authorize_node({'context': {}, 'decision': 'approve',
                                     'inputSchema': waiting().pending['root:review:1']['inputSchema'],
                                     'formData': {}})


def test_node_view_retains_full_history_and_latest_iteration():
    history = {'root:review:1': {'formData': {'opinion': 'old'}},
               'root:review:2': {'formData': {'opinion': 'new'}},
               'root:parallel:1:branch0:check:1': {'status': 'COMPLETED'}}
    view = engine.nodes_by_id(history)
    assert view['review']['formData']['opinion'] == 'new'
    assert view['check']['status'] == 'COMPLETED'
    assert len(history) == 3
