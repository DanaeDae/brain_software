"""Patient encryption integration; plaintext exists only in the authorized ORM object."""

import hmac
import re
from datetime import date
from uuid import uuid4

from sqlalchemy import delete, event, insert, inspect, text
from sqlalchemy.orm import Session, attributes, object_session

from eeg_backend.infrastructure.security.fields import FieldCipher, FieldEncryptionError
from eeg_backend.infrastructure.security.keys import KeyStore, KeyStoreError

PRIVATE_FIELDS = (
    "name",
    "display_name",
    "birth_date",
    "sex",
    "disease_type",
    "onset_date",
    "clinical_notes",
)
_DEFAULTS = {
    "name": "",
    "display_name": "",
    "birth_date": date(1900, 1, 1),
    "sex": "unknown",
    "disease_type": "",
    "onset_date": None,
    "clinical_notes": "",
}


def patient_context(patient_id: str, patient_uid: str) -> bytes:
    return f"{patient_id}\0{patient_uid}".encode()


def connection_cipher(connection) -> FieldCipher:
    settings = connection.info.get("eeg_settings")
    if settings is None:
        raise FieldEncryptionError("患者数据保护配置缺失")
    state = connection.execute(
        text("SELECT key_id, key_check FROM patient_encryption_state WHERE id=1")
    ).first()
    if state is None:
        raise FieldEncryptionError("患者数据保护未初始化")
    if (
        not isinstance(state.key_check, str)
        or re.fullmatch("[0-9a-f]{64}", state.key_check) is None
    ):
        raise FieldEncryptionError("患者密钥元数据无效")
    try:
        # Read the protected record for each transaction: missing keys must not be
        # silently recreated or hidden indefinitely by an engine-wide key cache.
        key = KeyStore(settings).load(state.key_id)
    except KeyStoreError as error:
        raise FieldEncryptionError("患者数据密钥不可用") from error
    cipher = FieldCipher(state.key_id, key)
    if not hmac.compare_digest(cipher.key_check(), state.key_check):
        raise FieldEncryptionError("患者数据密钥不匹配")
    return cipher


def session_cipher(session: Session) -> FieldCipher:
    cache = session.info.get("patient_cipher")
    if cache is None:
        cache = connection_cipher(session.connection())
        session.info["patient_cipher"] = cache
    return cache


def _private_values(patient) -> dict:
    cached = patient.__dict__.get("_patient_values")
    if cached is not None:
        return cached
    state = inspect(patient)
    if state.transient or state.pending:
        values = dict(_DEFAULTS)
    else:
        session = object_session(patient)
        if session is None:
            raise FieldEncryptionError("患者数据需要在授权数据会话中读取")
        values = session_cipher(session).decrypt(
            patient.private_data,
            patient_context(patient.id, patient.patient_uid),
        )
        if set(values) != set(PRIVATE_FIELDS):
            raise FieldEncryptionError("患者数据内容无效")
        try:
            values["birth_date"] = date.fromisoformat(values["birth_date"])
            if values["onset_date"] is not None:
                values["onset_date"] = date.fromisoformat(values["onset_date"])
            if any(
                not isinstance(values[name], str)
                for name in (
                    "name",
                    "display_name",
                    "sex",
                    "disease_type",
                    "clinical_notes",
                )
            ) or values["sex"] not in {"male", "female", "unknown"}:
                raise ValueError("invalid patient payload")
        except (ValueError, TypeError) as error:
            raise FieldEncryptionError("患者数据内容无效") from error
    patient.__dict__["_patient_values"] = values
    return values


class PatientField:
    def __init__(self, name: str):
        self.name = name

    def __get__(self, patient, owner=None):
        if patient is None:
            return self
        return _private_values(patient)[self.name]

    def __set__(self, patient, value):
        values = _private_values(patient)
        if values[self.name] == value:
            return
        values[self.name] = value
        patient.__dict__["_private_changed"] = True
        if inspect(patient).persistent:
            attributes.flag_dirty(patient)


def install_patient_events(patient_type, token_type):
    @event.listens_for(patient_type, "load")
    def loaded(patient, context):
        # Authenticate before handing the ORM object to Pydantic. Otherwise its
        # attribute extraction wraps protection failures as a validation error.
        _private_values(patient)

    @event.listens_for(patient_type, "expire")
    def expired(patient, names):
        if names is None or "private_data" in names or "patient_uid" in names:
            patient.__dict__.pop("_patient_values", None)

    @event.listens_for(patient_type, "refresh")
    def refreshed(patient, context, names):
        if names is None or "private_data" in names or "patient_uid" in names:
            patient.__dict__.pop("_patient_values", None)
            if "private_data" in patient.__dict__:
                _private_values(patient)

    @event.listens_for(Session, "before_flush")
    def protect(session, flush_context, instances):
        pending = []
        for patient in list(session.new) + list(session.dirty):
            if not isinstance(patient, patient_type):
                continue
            if patient not in session.new and not patient.__dict__.get("_private_changed"):
                continue
            values = dict(_private_values(patient))
            if not patient.id:
                raise FieldEncryptionError("患者标识缺失")
            if not patient.patient_uid:
                patient.patient_uid = str(uuid4())
            for name in ("birth_date", "onset_date"):
                value = values[name]
                if value is not None:
                    values[name] = value.isoformat()
            cipher = session_cipher(session)
            patient.private_data = cipher.encrypt(
                values,
                patient_context(patient.id, patient.patient_uid),
            )
            patient.name_index = cipher.name_digest(values["name"])
            for name, value in _DEFAULTS.items():
                setattr(patient, f"_legacy_{name}", value)
            pending.append((patient.id, cipher.name_tokens(values["name"])))
            patient.__dict__["_private_changed"] = False
        session.info["patient_name_terms_pending"] = pending

    @event.listens_for(Session, "after_flush_postexec")
    def index_names(session, flush_context):
        pending = session.info.pop("patient_name_terms_pending", [])
        if not pending:
            return
        connection = session.connection()
        for patient_id, tokens in pending:
            connection.execute(delete(token_type).where(token_type.patient_id == patient_id))
            if tokens:
                connection.execute(
                    insert(token_type),
                    [{"patient_id": patient_id, "token": token} for token in sorted(tokens)],
                )

    @event.listens_for(Session, "after_transaction_end")
    def discard_cached_key(session, transaction):
        if transaction.parent is None:
            session.info.pop("patient_cipher", None)
            session.info.pop("patient_name_terms_pending", None)
