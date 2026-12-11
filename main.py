"""Orquesta el flujo diario: scraper -> analyzer -> notifier."""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
REQUIRED_ENV = ("APIFY_API_TOKEN", "ANTHROPIC_API_KEY", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    datefmt="%H:%M:%S",
    stream=sys.stdout,
)
# Silencia el ruido de las librerías HTTP.
for noisy in ("httpx", "httpx2", "urllib3", "apify_client"):
    logging.getLogger(noisy).setLevel(logging.WARNING)
logger = logging.getLogger("ig-copilot")


def load_config(path: Path = CONFIG_PATH) -> dict:
    with path.open(encoding="utf-8") as fh:
        config = json.load(fh)
    if not config.get("my_persona", "").strip():
        raise ValueError("config.json: el campo 'my_persona' está vacío.")
    return config


def check_env() -> None:
    missing = [name for name in REQUIRED_ENV if not os.getenv(name)]
    if missing:
        raise EnvironmentError(f"Faltan variables de entorno: {', '.join(missing)}")


def run() -> int:
    load_dotenv(BASE_DIR / ".env")  # En GitHub Actions no existe .env y se usan los Secrets.
    started = time.monotonic()

    # Importes diferidos para que los errores de configuración se reporten antes.
    from analyzer import analyze_posts, generate_content_ideas
    from notifier import notify, notify_error
    from scraper import fetch_recent_posts

    logger.info("=== IG Copilot: inicio ===")
    check_env()
    config = load_config()
    hours = int(config.get("hours_lookback", 24))
    top_n = int(config.get("top_posts_to_select", 5))
    n_ideas = int(config.get("content_ideas", 2))

    logger.info("--- Etapa 1/3: scraping (Apify) ---")
    try:
        recent = fetch_recent_posts(config)
    except Exception as exc:
        notify_error(f"Error al obtener publicaciones de Apify: {exc}")
        raise
    posts = recent[:top_n]
    for p in posts:
        logger.info("  score=%-6d @%-20s %s", p.score, p.author, p.url)

    logger.info("--- Etapa 2/3: análisis (Claude) ---")
    try:
        results = analyze_posts(posts, config["my_persona"])
    except Exception as exc:
        notify_error(f"Error en el análisis con Claude: {exc}")
        raise
    logger.info("Posts analizados con éxito: %d/%d", len(results), len(posts))
    if posts and not results:
        notify_error(
            f"Encontré {len(posts)} publicaciones pero no pude analizar ninguna. "
            "Revisá los logs de la ejecución."
        )
        return 1

    ideas = []
    if n_ideas > 0 and recent:
        logger.info("Generando %d ideas de contenido a partir de %d posts recientes...", n_ideas, len(recent))
        ideas = generate_content_ideas(recent, config["my_persona"], n_ideas)
        logger.info("Ideas generadas: %d", len(ideas))

    logger.info("--- Etapa 3/3: notificación (Telegram) ---")
    sent = notify(results, hours, ideas)
    logger.info("Mensajes enviados: %d", sent)

    logger.info("=== IG Copilot: fin en %.1fs ===", time.monotonic() - started)
    return 0


def main() -> None:
    try:
        sys.exit(run())
    except Exception as exc:  # noqa: BLE001 - punto de entrada: registrar y salir con error
        logger.exception("Ejecución fallida: %s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
