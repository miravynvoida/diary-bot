#!/usr/bin/env python3
"""Readonly проверка TLS к platform-api2.max.ru с корнем НУЦ Минцифры.

Не требует боевого MAX_BOT_TOKEN: проверяет наличие/отпечаток
certs/russian_trusted_root_ca.pem и (опционально) HTTPS handshake.

Запуск:
  python3 scripts/check_max_tls.py
  python3 scripts/check_max_tls.py --probe   # GET / без авторизации (ожидаем 401/404, не CERT error)
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


async def _probe(base: str) -> int:
    import httpx
    from app.services import max_api

    url = base.rstrip("/") + "/"
    async with httpx.AsyncClient(timeout=15.0, verify=max_api._ssl_context()) as client:
        r = await client.get(url)
        return r.status_code


def main() -> int:
    parser = argparse.ArgumentParser(description="MAX API TLS / Минцифры CA check")
    parser.add_argument(
        "--probe",
        action="store_true",
        help="Сделать HTTPS GET к MAX API (без токена; успех = нет CERTIFICATE_VERIFY_FAILED)",
    )
    parser.add_argument(
        "--base",
        default="",
        help="Переопределить MAX_API_BASE (по умолчанию из config / platform-api2.max.ru)",
    )
    args = parser.parse_args()

    from app.core import config as cfg
    from app.services import max_api

    ca = max_api._CA_PATH
    print(f"CA path: {ca}")
    print(f"CA ok:   {max_api._ca_ok()}")
    print(max_api.tls_note())
    if not max_api._ca_ok():
        print("❌ Сертификат Минцифры отсутствует или отпечаток не совпал.")
        return 1

    if not args.probe:
        print("✅ Локальная проверка CA пройдена. Для сети: --probe")
        return 0

    base = (args.base or cfg.MAX_API_BASE or "https://platform-api2.max.ru").rstrip("/")
    try:
        status = asyncio.run(_probe(base))
    except Exception as e:  # noqa: BLE001
        print(f"❌ HTTPS probe failed: {type(e).__name__}: {e}")
        return 2
    print(f"✅ HTTPS probe {base}/ → HTTP {status} (TLS OK; 401/404 без токена — норма)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
