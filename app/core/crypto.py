"""Application-level AES-256-GCM + blind HMAC indexes (фаза шифрования колонок).

Формат ciphertext: ``v1:<nonce_b64url>:<ct_b64url>`` (ct = ciphertext || tag).
Ключи только из ENV: ``DATA_ENCRYPTION_KEY``, ``PEPPER_KEY``.

Пока ключи не заданы — helpers работают в passthrough (plaintext), чтобы dual-read
не ломал прод до cutover шифрования. Не шифруем group_name / даты / оценки.

См. docs/encryption.md.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from typing import Any

PREFIX = "v1:"
_NONCE_LEN = 12
_KEY_LEN = 32


class CryptoError(RuntimeError):
    pass


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64d(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def _decode_key(raw: str, *, name: str) -> bytes | None:
    """Принимает base64 / hex / raw utf-8; нормализует до 32 байт (SHA-256 если длиннее/короче)."""
    v = (raw or "").strip()
    if not v:
        return None
    blob: bytes | None = None
    try:
        blob = base64.b64decode(v, validate=True)
    except Exception:  # noqa: BLE001
        blob = None
    if blob is None or len(blob) < 16:
        try:
            if all(c in "0123456789abcdefABCDEF" for c in v) and len(v) >= 32:
                blob = bytes.fromhex(v)
        except Exception:  # noqa: BLE001
            blob = None
    if blob is None or len(blob) < 16:
        blob = v.encode("utf-8")
    if len(blob) != _KEY_LEN:
        blob = hashlib.sha256(blob).digest()
    if len(blob) != _KEY_LEN:
        raise CryptoError(f"{name}: cannot derive {_KEY_LEN}-byte key")
    return blob


def encryption_key() -> bytes | None:
    return _decode_key(os.getenv("DATA_ENCRYPTION_KEY", ""), name="DATA_ENCRYPTION_KEY")


def pepper_key() -> bytes | None:
    return _decode_key(os.getenv("PEPPER_KEY", ""), name="PEPPER_KEY")


def encryption_enabled() -> bool:
    return encryption_key() is not None


def is_encrypted(value: str | None) -> bool:
    return bool(value) and str(value).startswith(PREFIX)


def encrypt_text(plaintext: str | None) -> str | None:
    """AES-256-GCM. None/"" → None/"". Без ключа — возвращает plaintext как есть."""
    if plaintext is None:
        return None
    if plaintext == "":
        return ""
    key = encryption_key()
    if key is None:
        return plaintext
    if is_encrypted(plaintext):
        return plaintext
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = secrets.token_bytes(_NONCE_LEN)
    ct = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), None)
    return f"{PREFIX}{_b64e(nonce)}:{_b64e(ct)}"


def decrypt_text(value: str | None) -> str | None:
    """Dual-read: ``v1:…`` → decrypt; иначе plaintext. Без ключа на ciphertext → CryptoError."""
    if value is None:
        return None
    if value == "" or not is_encrypted(value):
        return value
    key = encryption_key()
    if key is None:
        raise CryptoError("ciphertext present but DATA_ENCRYPTION_KEY is not set")
    body = value[len(PREFIX) :]
    try:
        nonce_b64, ct_b64 = body.split(":", 1)
        nonce = _b64d(nonce_b64)
        ct = _b64d(ct_b64)
    except Exception as e:  # noqa: BLE001
        raise CryptoError(f"malformed ciphertext: {e}") from e
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    try:
        pt = AESGCM(key).decrypt(nonce, ct, None)
    except Exception as e:  # noqa: BLE001
        raise CryptoError(f"decrypt failed: {e}") from e
    return pt.decode("utf-8")


def blind_hmac(normalized: str, *, purpose: str = "fio") -> str | None:
    """HMAC-SHA256(pepper, purpose || 0x00 || normalized) → hex. Без PEPPER_KEY → None."""
    pepper = pepper_key()
    if pepper is None:
        return None
    msg = purpose.encode("utf-8") + b"\x00" + (normalized or "").encode("utf-8")
    return hmac.new(pepper, msg, hashlib.sha256).hexdigest()


def hash_login_code(code: str) -> str | None:
    """Blind hash личного кода входа. Без pepper → None (не включать проверку по hash)."""
    norm = (code or "").strip().upper()
    if not norm:
        return None
    return blind_hmac(norm, purpose="login_code")


def verify_login_code(*, stored_hash: str | None, plaintext_code: str | None, legacy_code: str | None = None) -> bool:
    """Сверка кода: сначала hash (если есть), иначе dual-read legacy plaintext ``users.code``."""
    candidate = (plaintext_code or "").strip().upper()
    if not candidate:
        return False
    if stored_hash:
        got = hash_login_code(candidate)
        if got is None:
            return False
        return hmac.compare_digest(stored_hash, got)
    legacy = (legacy_code or "").strip().upper()
    if not legacy:
        return False
    return hmac.compare_digest(legacy, candidate)


def reissue_login_code(plain_code: str) -> tuple[str, str | None]:
    """Вернуть (plaintext_for_user, code_hash_or_None). Хранить hash; plaintext отдать один раз."""
    code = (plain_code or "").strip().upper()
    return code, hash_login_code(code)


# --- Сайтовый пароль (только пользователь задаёт; админ не видит plaintext) ---

_PWD_N = 2**14
_PWD_R = 8
_PWD_P = 1
_PWD_DKLEN = 32
MIN_PASSWORD_LEN = 8


def _password_material(password: str) -> bytes:
    """Пароль + pepper (если задан), иначе просто utf-8."""
    raw = (password or "").encode("utf-8")
    pepper = pepper_key()
    if pepper is None:
        return raw
    return hmac.new(pepper, raw, hashlib.sha256).digest()


def hash_password(password: str) -> str:
    """scrypt$n$r$p$salt$dk — без plaintext."""
    if len(password or "") < MIN_PASSWORD_LEN:
        raise CryptoError(f"password too short (min {MIN_PASSWORD_LEN})")
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(
        _password_material(password), salt=salt, n=_PWD_N, r=_PWD_R, p=_PWD_P, dklen=_PWD_DKLEN,
    )
    return f"scrypt${_PWD_N}${_PWD_R}${_PWD_P}${_b64e(salt)}${_b64e(dk)}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored or not password:
        return False
    try:
        algo, n_s, r_s, p_s, salt_b, dk_b = stored.split("$", 5)
        if algo != "scrypt":
            return False
        n, r, p = int(n_s), int(r_s), int(p_s)
        salt = _b64d(salt_b)
        expected = _b64d(dk_b)
        got = hashlib.scrypt(
            _password_material(password), salt=salt, n=n, r=r, p=p, dklen=len(expected),
        )
        return hmac.compare_digest(got, expected)
    except Exception:  # noqa: BLE001
        return False


def needs_password(user: Any) -> bool:
    return not bool(getattr(user, "password_hash", None))


# --- Dual-read field helpers (safe rollout; plaintext columns remain until backfill) ---

def user_full_name(user: Any) -> str:
    enc = getattr(user, "fio_enc", None)
    if enc:
        return decrypt_text(enc) or ""
    return getattr(user, "full_name", None) or ""


def user_fio_norm_for_search(user: Any) -> str:
    """Нормализованное ФИО для сравнения в Python (группа 20–40 чел.)."""
    from app.core.seed_data import normalize_fio

    return normalize_fio(user_full_name(user)).replace("ё", "е")


def set_user_fio_fields(user: Any, full_name: str) -> None:
    """Пишет plaintext (dual-write) + fio_enc/fio_hash если ключи заданы."""
    from app.core.seed_data import normalize_fio

    user.full_name = full_name
    user.fio_norm = normalize_fio(full_name)
    if encryption_enabled():
        user.fio_enc = encrypt_text(full_name)
    if pepper_key() is not None:
        user.fio_hash = blind_hmac(normalize_fio(full_name).replace("ё", "е"), purpose="fio")


def attendance_reason(row: Any) -> str | None:
    enc = getattr(row, "reason_enc", None)
    if enc:
        return decrypt_text(enc)
    return getattr(row, "reason", None)


def set_attendance_reason(row: Any, reason: str | None) -> None:
    row.reason = reason
    if encryption_enabled() and reason:
        row.reason_enc = encrypt_text(reason)
    elif reason is None or reason == "":
        row.reason_enc = None


def ticket_subject(ticket: Any) -> str:
    enc = getattr(ticket, "subject_enc", None)
    if enc:
        return decrypt_text(enc) or ""
    return getattr(ticket, "subject", None) or ""


def set_ticket_subject(ticket: Any, subject: str) -> None:
    ticket.subject = subject
    if encryption_enabled():
        ticket.subject_enc = encrypt_text(subject)


def ticket_reply_text(reply: Any) -> str:
    enc = getattr(reply, "text_enc", None)
    if enc:
        return decrypt_text(enc) or ""
    return getattr(reply, "text", None) or ""


def set_ticket_reply_text(reply: Any, text: str) -> None:
    reply.text = text
    if encryption_enabled():
        reply.text_enc = encrypt_text(text)
