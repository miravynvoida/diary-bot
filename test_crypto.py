"""Юнит-тесты AES-GCM / HMAC / dual-read без БД.
Запуск: python3 test_crypto.py
"""
from __future__ import annotations

import base64
import os
import sys


def main() -> None:
    key = base64.b64encode(b"0" * 32).decode()
    pepper = base64.b64encode(b"1" * 32).decode()
    os.environ["DATA_ENCRYPTION_KEY"] = key
    os.environ["PEPPER_KEY"] = pepper

    from app.core import crypto

    assert crypto.encryption_enabled()
    ct = crypto.encrypt_text("Иванов Иван")
    assert ct and ct.startswith("v1:") and "Иванов" not in ct
    assert crypto.decrypt_text(ct) == "Иванов Иван"
    assert crypto.decrypt_text("plain") == "plain"

    h1 = crypto.blind_hmac("иванов иван", purpose="fio")
    h2 = crypto.blind_hmac("иванов иван", purpose="fio")
    assert h1 and h1 == h2 and len(h1) == 64
    assert crypto.blind_hmac("другой", purpose="fio") != h1

    code, ch = crypto.reissue_login_code("ab12cd")
    assert code == "AB12CD" and ch
    assert crypto.verify_login_code(stored_hash=ch, plaintext_code="ab12cd")
    assert not crypto.verify_login_code(stored_hash=ch, plaintext_code="zzzzzz")
    assert crypto.verify_login_code(stored_hash=None, plaintext_code="x1", legacy_code="x1")

    class U:
        full_name = "Петров Пётр"
        fio_norm = "петров пётр"
        fio_enc = None
        fio_hash = None

    u = U()
    crypto.set_user_fio_fields(u, "Сидоров Сидор")
    assert u.full_name == "Сидоров Сидор"
    assert u.fio_enc and u.fio_hash
    assert crypto.user_full_name(u) == "Сидоров Сидор"

    # без ключа — passthrough
    os.environ.pop("DATA_ENCRYPTION_KEY", None)
    # сброс кэша ключа через reload модуля не нужен — encryption_key() читает getenv каждый раз
    assert crypto.encrypt_text("x") == "x"

    print("✅ crypto: AES-GCM, HMAC, dual-read, login_code OK")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        print(f"❌ {e}", file=sys.stderr)
        raise
