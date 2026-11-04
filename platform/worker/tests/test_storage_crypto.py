"""Persistence encryption checks; synthetic values do not contain customer data."""
import base64

import pytest
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from temporalio.api.common.v1 import Payload
from temporalio.api.failure.v1 import Failure
from temporalio.converter import DataConverter
from temporalio.exceptions import ApplicationError

from uap_worker.common import WorkerError
from uap_worker.storage_crypto import CheckpointSerializer, StorageCipher, TemporalPayloadCodec, temporal_data_converter


@pytest.fixture
def encrypted(monkeypatch):
    monkeypatch.setenv('UAP_SECRET_KEY', base64.b64encode(bytes(range(32))).decode('ascii'))
    monkeypatch.setenv('UAP_RELEASE_MODE', 'strict')
    monkeypatch.setenv('UAP_LOCAL_MODE', 'false')
    return monkeypatch


def test_storage_authenticated_roundtrip_uses_fresh_nonce(encrypted):
    cipher = StorageCipher('test/v1')
    source = 'Synthetic borrower 张三; document ABC-123456789'.encode('utf-8')
    first, second = cipher.encrypt(source), cipher.encrypt(source)
    assert first != second and source not in first
    assert cipher.decrypt(first) == cipher.decrypt(second) == source


@pytest.mark.parametrize('offset', [0, 7, 19, -1])
def test_storage_tampering_is_rejected_before_plaintext_is_returned(encrypted, offset):
    cipher = StorageCipher('test/v1')
    envelope = bytearray(cipher.encrypt(b'Synthetic confidential payload'))
    envelope[offset] ^= 1
    with pytest.raises(WorkerError) as failed:
        cipher.decrypt(bytes(envelope))
    assert failed.value.code == 'STORAGE_INTEGRITY_FAILED'


def test_storage_wrong_key_and_cross_purpose_rejected(encrypted):
    original = StorageCipher('langgraph-checkpoint/v1')
    envelope = original.encrypt(b'Confidential synthetic facts')
    with pytest.raises(WorkerError) as domain:
        StorageCipher('temporal-payload/v1').decrypt(envelope)
    assert domain.value.code == 'STORAGE_INTEGRITY_FAILED'
    encrypted.setenv('UAP_SECRET_KEY', base64.b64encode(b'x' * 32).decode('ascii'))
    with pytest.raises(WorkerError) as key:
        StorageCipher('langgraph-checkpoint/v1').decrypt(envelope)
    assert key.value.code == 'STORAGE_INTEGRITY_FAILED'


@pytest.mark.parametrize('key', ['', 'not-base64', base64.b64encode(b'short').decode('ascii')])
def test_strict_persistence_rejects_missing_or_invalid_master_key(encrypted, key):
    encrypted.setenv('UAP_SECRET_KEY', key)
    with pytest.raises(WorkerError) as error:
        CheckpointSerializer()
    assert error.value.code == ('STORAGE_KEY_REQUIRED' if not key else 'STORAGE_KEY_INVALID')


def test_checkpoint_serialization_encrypts_type_and_business_values(encrypted):
    serializer = CheckpointSerializer()
    source = {'body': {'inputs': {'documentNumber': 'SYNTHETIC-DOC-123456789'}, 'objects': []},
              'blob': b'raw-bytes', 'nothing': None}
    kind, data = serializer.dumps_typed(source)
    assert kind == 'uap/aes256gcm-v1'
    assert b'SYNTHETIC-DOC-123456789' not in data
    assert serializer.loads_typed((kind, data)) == source
    assert serializer.inner.pickle_fallback is False


def test_checkpoint_plaintext_requires_explicit_local_compatibility(encrypted):
    old = JsonPlusSerializer(pickle_fallback=False).dumps_typed({'sensitive': 'fixture'})
    with pytest.raises(WorkerError) as rejected:
        CheckpointSerializer().loads_typed(old)
    assert rejected.value.code == 'STORAGE_PLAINTEXT_DENIED'
    encrypted.setenv('UAP_LOCAL_MODE', 'true')
    with pytest.raises(WorkerError):
        CheckpointSerializer().loads_typed(old)  # strict wins over the legacy flag
    encrypted.setenv('UAP_RELEASE_MODE', 'local')
    assert CheckpointSerializer().loads_typed(old) == {'sensitive': 'fixture'}
    encrypted.delenv('UAP_SECRET_KEY')
    local = CheckpointSerializer()
    assert local.dumps_typed({'value': 1}) == local.inner.dumps_typed({'value': 1})
    encrypted.setenv('UAP_RELEASE_MODE', '')
    encrypted.setenv('UAP_LOCAL_MODE', 'false')
    with pytest.raises(WorkerError) as implicit:
        CheckpointSerializer()
    assert implicit.value.code == 'STORAGE_KEY_REQUIRED'


def test_checkpoint_tampered_envelope_does_not_fall_back_to_plaintext(encrypted):
    serializer = CheckpointSerializer()
    kind, blob = serializer.dumps_typed({'value': 'Confidential fixture'})
    encrypted.setenv('UAP_RELEASE_MODE', 'local')
    changed = blob[:-1] + bytes([blob[-1] ^ 1])
    with pytest.raises(WorkerError) as error:
        CheckpointSerializer().loads_typed((kind, changed))
    assert error.value.code == 'STORAGE_INTEGRITY_FAILED'


@pytest.mark.asyncio
async def test_temporal_converter_roundtrip_encrypts_payload_metadata_and_values(encrypted):
    converter = temporal_data_converter()
    source = {'body': {'inputs': {'documentNumber': 'SYNTHETIC-DOC-123456789'}}}
    payloads = await converter.encode([source, 'fixture-second'])
    assert len(payloads) == 2
    assert all(p.metadata['encoding'] == b'binary/uap-aes256gcm-v1' for p in payloads)
    assert b'SYNTHETIC-DOC-123456789' not in payloads[0].SerializeToString()
    assert await temporal_data_converter().decode(payloads) == [source, 'fixture-second']


@pytest.mark.asyncio
async def test_temporal_tampered_wrong_key_and_plaintext_history_rejected(encrypted):
    converter = temporal_data_converter()
    payloads = await converter.encode([{'value': 'fixture-confidential'}])
    changed = Payload()
    changed.CopyFrom(payloads[0])
    changed.data = changed.data[:-1] + bytes([changed.data[-1] ^ 1])
    with pytest.raises(WorkerError) as corrupt:
        await converter.decode([changed])
    assert corrupt.value.code == 'STORAGE_INTEGRITY_FAILED'
    encrypted.setenv('UAP_SECRET_KEY', base64.b64encode(b'z' * 32).decode('ascii'))
    with pytest.raises(WorkerError) as wrong:
        await temporal_data_converter().decode(payloads)
    assert wrong.value.code == 'STORAGE_INTEGRITY_FAILED'
    legacy = await DataConverter.default.encode([{'legacy': True}])
    with pytest.raises(WorkerError) as plain:
        await converter.decode(legacy)
    assert plain.value.code == 'STORAGE_PLAINTEXT_DENIED'
    encrypted.setenv('UAP_RELEASE_MODE', 'local')
    encrypted.delenv('UAP_SECRET_KEY')
    assert await temporal_data_converter().decode(legacy) == [{'legacy': True}]


@pytest.mark.asyncio
async def test_temporal_codec_authenticates_purpose_and_original_metadata(encrypted):
    codec = TemporalPayloadCodec()
    checkpoint = StorageCipher('langgraph-checkpoint/v1')
    forged = Payload(metadata={'encoding': b'binary/uap-aes256gcm-v1'},
                     data=checkpoint.encrypt(Payload(data=b'fixture').SerializeToString()))
    with pytest.raises(WorkerError) as cross_domain:
        await codec.decode([forged])
    assert cross_domain.value.code == 'STORAGE_INTEGRITY_FAILED'
    source = Payload(metadata={'encoding': b'custom', 'private-hint': b'fixture-private'}, data=b'fixture')
    encoded = (await codec.encode([source]))[0]
    assert b'fixture-private' not in encoded.SerializeToString()
    assert (await codec.decode([encoded]))[0] == source


@pytest.mark.asyncio
async def test_temporal_failure_messages_are_encrypted_with_payloads(encrypted):
    converter = temporal_data_converter()
    failure = Failure()
    await converter.encode_failure(ApplicationError('SYNTHETIC-PRIVATE-MESSAGE', type='FIXTURE'), failure)
    assert b'SYNTHETIC-PRIVATE-MESSAGE' not in failure.SerializeToString()
    restored = await converter.decode_failure(failure)
    assert restored.message == 'SYNTHETIC-PRIVATE-MESSAGE'
