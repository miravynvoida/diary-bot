"""Патчит .env под прод: два создателя, MAX, сайт, WEBAPP_URL = домен Mini App.

Секреты (токены) не трогает. Запуск: python scripts/apply_prod_env.py [https://domain]
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / ".env"

# Два создателя (Telegram ID)
OWNERS = "8580512680,8411029132"
MAX_USER = "se14458358_bot"


def upsert(text: str, key: str, value: str) -> str:
    line = f"{key}={value}"
    pat = re.compile(rf"(?m)^{re.escape(key)}=.*$")
    if pat.search(text):
        return pat.sub(line, text)
    if text and not text.endswith("\n"):
        text += "\n"
    return text + line + "\n"


def main() -> None:
    webapp = (sys.argv[1] if len(sys.argv) > 1 else "").strip().rstrip("/")
    if not ENV.exists():
        raise SystemExit(f"Нет файла {ENV}")
    text = ENV.read_text(encoding="utf-8")

    text = upsert(text, "ADMIN_IDS", OWNERS)
    text = upsert(text, "OWNER_IDS", OWNERS)
    text = upsert(text, "WEB_LOGIN_ENABLED", "1")
    text = upsert(text, "MAX_BOT_USERNAME", MAX_USER)
    text = upsert(text, "SEED_INITIAL_DATA", "0")
    text = upsert(text, "BETA_TEST", "0")
    text = upsert(text, "ALLOW_UNSIGNED_TG_ID", "0")
    text = upsert(text, "DEV_ADMIN_FALLBACK", "0")

    if webapp:
        if not webapp.startswith("https://"):
            raise SystemExit("WEBAPP_URL должен быть https://… (домен Mini App / Bothost)")
        text = upsert(text, "WEBAPP_URL", webapp)
    elif "WEBAPP_URL=" in text and "127.0.0.1" in text:
        print("WARN: WEBAPP_URL всё ещё localhost — передайте домен Mini App аргументом")

    ENV.write_text(text, encoding="utf-8")
    print("OK: ADMIN/OWNER_IDS=", OWNERS)
    print("OK: WEB_LOGIN_ENABLED=1, MAX_BOT_USERNAME=", MAX_USER)
    print("OK: SEED/BETA/dev flags off for prod-like")
    if webapp:
        print("OK: WEBAPP_URL=", webapp)
    else:
        print("TODO: python scripts/apply_prod_env.py https://ВАШ-ДОМЕН-MINIAPP")


if __name__ == "__main__":
    main()
