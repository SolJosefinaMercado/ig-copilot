"""Conecta el bot de Telegram con el Worker de Cloudflare.

Uso (desde la carpeta ig-copilot, con el .env completo):
    python trigger/set_webhook.py https://ig-copilot-trigger.TU-USUARIO.workers.dev

Si .env no tiene WEBHOOK_SECRET, genera uno y lo agrega a .env. Ese mismo
valor va en la variable WEBHOOK_SECRET del Worker.

    python trigger/set_webhook.py --secreto  # solo genera WEBHOOK_SECRET en .env
    python trigger/set_webhook.py --estado   # muestra a dónde apunta el bot
    python trigger/set_webhook.py --quitar   # desconecta el Worker
"""

import os
import secrets
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

ENV_PATH = Path(__file__).resolve().parent.parent / ".env"


def api(token: str, method: str, **params) -> dict:
    resp = requests.post(f"https://api.telegram.org/bot{token}/{method}", data=params, timeout=20)
    return resp.json()


def ensure_secret() -> str:
    value = os.getenv("WEBHOOK_SECRET")
    if value:
        return value
    value = secrets.token_urlsafe(32)
    with ENV_PATH.open("a", encoding="utf-8") as f:
        f.write(f"\nWEBHOOK_SECRET={value}\n")
    print(f"Generé WEBHOOK_SECRET y lo guardé en {ENV_PATH}. Copialo de ahí a las variables del Worker.")
    return value


def main() -> int:
    load_dotenv(ENV_PATH)
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not token:
        print("Falta TELEGRAM_BOT_TOKEN en .env")
        return 1

    arg = sys.argv[1] if len(sys.argv) > 1 else ""

    if arg == "--secreto":
        if os.getenv("WEBHOOK_SECRET"):
            print(f"WEBHOOK_SECRET ya está en {ENV_PATH}.")
        else:
            ensure_secret()
        return 0

    if arg == "--estado":
        info = api(token, "getWebhookInfo").get("result", {})
        print("URL:", info.get("url") or "(sin webhook)")
        print("Mensajes pendientes:", info.get("pending_update_count"))
        if info.get("last_error_message"):
            print("Último error:", info.get("last_error_message"))
        return 0

    if arg == "--quitar":
        print(api(token, "deleteWebhook").get("description"))
        return 0

    if not arg.startswith("https://"):
        print(__doc__)
        return 1

    result = api(
        token,
        "setWebhook",
        url=arg,
        secret_token=ensure_secret(),
        allowed_updates='["message"]',
        drop_pending_updates="true",
    )
    print(result.get("description"))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
