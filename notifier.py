"""Envía los resultados a Telegram con formato HTML."""

from __future__ import annotations

import html
import logging
import os
import time
from datetime import datetime, timezone

import requests

from analyzer import AnalyzedPost, ContentIdea

logger = logging.getLogger(__name__)

TELEGRAM_API = "https://api.telegram.org/bot{token}/sendMessage"
MAX_MESSAGE_LEN = 4096
REQUEST_TIMEOUT = 30
MAX_RETRIES = 3


class NotifierError(RuntimeError):
    """Error fatal al enviar mensajes a Telegram."""


def _esc(text: str) -> str:
    return html.escape(text, quote=False)


def _esc_fit(text: str, limit: int = 1800) -> str:
    """Escapa el texto y lo recorta para que el resultado YA escapado no supere `limit`."""
    escaped = _esc(text)
    if len(escaped) <= limit:
        return escaped
    cut = len(text)
    while cut > 0 and len(_esc(text[:cut])) > limit - 1:
        cut = cut * 9 // 10
    return _esc(text[:cut]) + "…"


def build_post_blocks(item: AnalyzedPost, index: int, total: int) -> list[str]:
    """Bloques HTML autocontenidos (cada uno con sus etiquetas cerradas) de un post."""
    post = item.post
    m = post.metrics
    date = post.timestamp.astimezone(timezone.utc).strftime("%d/%m %H:%M UTC")
    header = (
        f"<b>{index}/{total} · @{_esc(post.author)}</b>\n"
        f'<a href="{html.escape(post.url, quote=True)}">Abrir publicación</a> · {date}\n'
        f"❤️ {m['likes']} · 💬 {m['comments']} · score {m['score']} · vía {_esc(post.source)}\n\n"
        f"<b>Resumen:</b> {_esc_fit(item.summary)}"
    )
    blocks = [header]
    for n, comment in enumerate(item.comments, 1):
        blocks.append(f"<b>Borrador {n}:</b>\n<code>{_esc_fit(comment)}</code>")
    return blocks


def pack_blocks(blocks: list[str], limit: int = MAX_MESSAGE_LEN) -> list[str]:
    """Agrupa bloques en mensajes de hasta `limit` caracteres sin partir etiquetas HTML.

    Cada bloque ya viene acotado por _esc_fit, así que siempre entra solo en un mensaje.
    """
    messages: list[str] = []
    current = ""
    for block in blocks:
        candidate = f"{current}\n\n{block}" if current else block
        if len(candidate) <= limit:
            current = candidate
            continue
        if current:
            messages.append(current)
        current = block
    if current:
        messages.append(current)
    return messages


def build_messages(results: list[AnalyzedPost], hours_lookback: int) -> list[str]:
    today = datetime.now(timezone.utc).strftime("%d/%m/%Y")
    intro = (
        f"<b>📸 IG Copilot · {today}</b>\n"
        f"{len(results)} publicaciones destacadas de las últimas {hours_lookback}h.\n"
        "Tocá un borrador para copiarlo."
    )
    messages = [intro]
    for i, item in enumerate(results, 1):
        messages.extend(pack_blocks(build_post_blocks(item, i, len(results))))
    return messages


def build_ideas_blocks(ideas: list[ContentIdea]) -> list[str]:
    blocks = ["<b>💡 Ideas de contenido para tu cuenta</b>\nBasadas en lo que más funcionó hoy en tu nicho."]
    for i, idea in enumerate(ideas, 1):
        blocks.append(
            f"<b>{i}. {_esc_fit(idea.title, 200)}</b> · {_esc_fit(idea.format, 40)}\n"
            f"<b>Gancho:</b>\n<code>{_esc_fit(idea.hook, 600)}</code>\n"
            f"{_esc_fit(idea.outline, 1500)}\n"
            f"<i>Por qué: {_esc_fit(idea.why, 500)}</i>"
        )
    return blocks


class TelegramNotifier:
    def __init__(self, bot_token: str | None = None, chat_id: str | None = None):
        self.token = bot_token or os.getenv("TELEGRAM_BOT_TOKEN")
        self.chat_id = chat_id or os.getenv("TELEGRAM_CHAT_ID")
        if not self.token or not self.chat_id:
            raise NotifierError("Faltan TELEGRAM_BOT_TOKEN y/o TELEGRAM_CHAT_ID.")
        self.session = requests.Session()

    def send(self, text: str) -> None:
        url = TELEGRAM_API.format(token=self.token)
        payload = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
        }
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                resp = self.session.post(url, json=payload, timeout=REQUEST_TIMEOUT)
            except requests.RequestException as exc:
                if attempt == MAX_RETRIES:
                    raise NotifierError(f"No se pudo conectar con Telegram: {exc}") from exc
                time.sleep(2 * attempt)
                continue

            if resp.ok:
                return
            data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
            description = data.get("description", resp.text[:200])
            if resp.status_code == 429 and attempt < MAX_RETRIES:
                wait = int(data.get("parameters", {}).get("retry_after", 5))
                logger.warning("Telegram pidió esperar %ss (rate limit).", wait)
                time.sleep(wait)
                continue
            if resp.status_code >= 500 and attempt < MAX_RETRIES:
                time.sleep(2 * attempt)
                continue
            raise NotifierError(f"Telegram respondió {resp.status_code}: {description}")

    def send_all(self, messages: list[str]) -> None:
        for i, message in enumerate(messages, 1):
            self.send(message)
            logger.info("Mensaje %d/%d enviado (%d caracteres).", i, len(messages), len(message))
            time.sleep(1)  # Evita el límite de ~1 mensaje/segundo por chat.


def notify_error(error: str) -> None:
    """Avisa por Telegram que la ejecución falló (si Telegram está configurado)."""
    try:
        TelegramNotifier().send(f"<b>⚠️ IG Copilot falló</b>\n{_esc_fit(error, 3500)}")
    except NotifierError as exc:
        logger.error("Tampoco se pudo avisar el error por Telegram: %s", exc)


def notify(
    results: list[AnalyzedPost], hours_lookback: int, ideas: list[ContentIdea] | None = None
) -> int:
    notifier = TelegramNotifier()
    if results:
        messages = build_messages(results, hours_lookback)
    else:
        messages = [
            "<b>📸 IG Copilot</b>\n"
            f"No encontré publicaciones nuevas en las últimas {hours_lookback}h para tus fuentes."
        ]
    if ideas:
        messages.extend(pack_blocks(build_ideas_blocks(ideas)))
    notifier.send_all(messages)
    return len(messages)
