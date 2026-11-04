"""Authenticated persistence encryption shared by checkpoint and Temporal adapters.

Keys never enter workflow arguments or checkpoints. Operational identifiers and
engine routing metadata remain visible; business payload bytes are encrypted.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os
from collections.abc import Sequence

from temporalio.api.common.v1 import Payload
from temporalio.converter import DataConverter, DefaultFailureConverterWithEncodedAttributes, PayloadCodec

from .common import WorkerError


_MAGIC = b'UAPAE1\x00'
_CHECKPOINT_ENCODING = 'uap/aes256gcm-v1'
_TEMPORAL_ENCODING = b'binary/uap-aes256gcm-v1'


def local_compatibility() -> bool:
    mode = os.getenv('UAP_RELEASE_MODE', '').strip().lower()
    return mode == 'local' or (mode != 'strict' and os.getenv('UAP_LOCAL_MODE', '').lower() == 'true')


class StorageCipher:
    """AES-256-GCM with a separate derived key and authenticated domain per use."""

    def __init__(self, purpose: str):
        self.purpose = purpose.encode('utf-8')
        self.allow_plaintext = local_compatibility()
        encoded = os.getenv('UAP_SECRET_KEY', '').strip()
        self.key: bytes | None = None
        if not encoded:
            if not self.allow_plaintext:
                raise WorkerError('STORAGE_KEY_REQUIRED', 'UAP_SECRET_KEY is required for encrypted persistence', 503)
            return
        try:
            master = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise WorkerError('STORAGE_KEY_INVALID', 'UAP_SECRET_KEY must encode exactly 32 bytes', 503) from exc
        if len(master) != 32:
            raise WorkerError('STORAGE_KEY_INVALID', 'UAP_SECRET_KEY must encode exactly 32 bytes', 503)
        self.key = hmac.new(master, b'uap/storage/aes256gcm/v1\x00' + self.purpose, hashlib.sha256).digest()

    @property
    def enabled(self) -> bool:
        return self.key is not None

    def encrypt(self, plaintext: bytes) -> bytes:
        if self.key is None:
            raise WorkerError('STORAGE_KEY_REQUIRED', 'An encryption key is required to seal persistence payloads', 503)
        from Crypto.Cipher import AES
        cipher = AES.new(self.key, AES.MODE_GCM, nonce=os.urandom(12), mac_len=16)
        cipher.update(_MAGIC + self.purpose)
        ciphertext, tag = cipher.encrypt_and_digest(plaintext)
        return _MAGIC + cipher.nonce + tag + ciphertext

    def decrypt(self, envelope: bytes) -> bytes:
        if self.key is None:
            raise WorkerError('STORAGE_KEY_REQUIRED', 'The original encryption key is required to read persisted data', 503)
        if not envelope.startswith(_MAGIC) or len(envelope) < len(_MAGIC) + 28:
            raise WorkerError('STORAGE_INTEGRITY_FAILED', 'Encrypted persistence payload is invalid', 409)
        from Crypto.Cipher import AES
        offset = len(_MAGIC)
        try:
            cipher = AES.new(self.key, AES.MODE_GCM, nonce=envelope[offset:offset + 12], mac_len=16)
            cipher.update(_MAGIC + self.purpose)
            return cipher.decrypt_and_verify(envelope[offset + 28:], envelope[offset + 12:offset + 28])
        except ValueError as exc:
            raise WorkerError('STORAGE_INTEGRITY_FAILED', 'Persistence authentication failed; data was not loaded', 409) from exc

    def require_plaintext_compatibility(self) -> None:
        if not self.allow_plaintext:
            raise WorkerError('STORAGE_PLAINTEXT_DENIED', 'Historical plaintext requires explicit local compatibility mode', 409)


class CheckpointSerializer:
    """Wrap the engine serializer without enabling pickle or changing thread keys."""

    def __init__(self):
        from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
        self.inner = JsonPlusSerializer(pickle_fallback=False)
        self.cipher = StorageCipher('langgraph-checkpoint/v1')

    def dumps_typed(self, value) -> tuple[str, bytes]:
        kind, blob = self.inner.dumps_typed(value)
        if not self.cipher.enabled:
            return kind, blob
        tag = kind.encode('utf-8')
        return _CHECKPOINT_ENCODING, self.cipher.encrypt(len(tag).to_bytes(2, 'big') + tag + blob)

    def loads_typed(self, value: tuple[str, bytes]):
        kind, blob = value
        if kind != _CHECKPOINT_ENCODING:
            self.cipher.require_plaintext_compatibility()
            return self.inner.loads_typed(value)
        plaintext = self.cipher.decrypt(blob)
        try:
            length = int.from_bytes(plaintext[:2], 'big')
            if len(plaintext) < 2 or not length or len(plaintext) < length + 2:
                raise ValueError('Invalid encrypted type header')
            kind = plaintext[2:2 + length].decode('utf-8')
        except (ValueError, UnicodeError) as exc:
            raise WorkerError('STORAGE_INTEGRITY_FAILED', 'Encrypted checkpoint type header is invalid', 409) from exc
        return self.inner.loads_typed((kind, plaintext[2 + length:]))


class TemporalPayloadCodec(PayloadCodec):
    def __init__(self):
        self.cipher = StorageCipher('temporal-payload/v1')

    async def encode(self, payloads: Sequence[Payload]) -> list[Payload]:
        if not self.cipher.enabled:
            return list(payloads)
        return [Payload(metadata={'encoding': _TEMPORAL_ENCODING},
                        data=self.cipher.encrypt(item.SerializeToString())) for item in payloads]

    async def decode(self, payloads: Sequence[Payload]) -> list[Payload]:
        decoded = []
        for item in payloads:
            if item.metadata.get('encoding') != _TEMPORAL_ENCODING:
                self.cipher.require_plaintext_compatibility()
                decoded.append(item)
                continue
            plaintext = self.cipher.decrypt(item.data)
            try:
                decoded.append(Payload.FromString(plaintext))
            except Exception as exc:
                raise WorkerError('STORAGE_INTEGRITY_FAILED', 'Encrypted Temporal payload is invalid', 409) from exc
        return decoded


def temporal_data_converter() -> DataConverter:
    # Encrypt exception messages/stack traces as well as activity/workflow values.
    return DataConverter(payload_codec=TemporalPayloadCodec(),
                         failure_converter_class=DefaultFailureConverterWithEncodedAttributes)
