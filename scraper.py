"""Obtiene publicaciones recientes de Instagram mediante el actor apify/instagram-scraper."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from apify_client import ApifyClient
from apify_client.errors import ApifyApiError

logger = logging.getLogger(__name__)

ACTOR_ID = "apify/instagram-scraper"
HASHTAG_ACTOR_ID = "apify/instagram-hashtag-scraper"
INSTAGRAM_BASE = "https://www.instagram.com"


class ScraperError(RuntimeError):
    """Error fatal del scraper (token inválido, fallo del actor, etc.)."""


@dataclass
class Post:
    url: str
    author: str
    caption: str
    timestamp: datetime
    likes: int
    comments: int
    source: str
    score: int = field(init=False)

    def __post_init__(self) -> None:
        self.score = self.likes + self.comments * 3

    @property
    def metrics(self) -> dict[str, int]:
        return {"likes": self.likes, "comments": self.comments, "score": self.score}


def _source_urls(accounts: list[str], hashtags: list[str]) -> dict[str, str]:
    """Devuelve {url: etiqueta legible} para cada cuenta y hashtag."""
    sources: dict[str, str] = {}
    for account in accounts:
        name = account.strip().lstrip("@").strip("/")
        if name:
            sources[f"{INSTAGRAM_BASE}/{name}/"] = f"@{name}"
    for tag in hashtags:
        name = tag.strip().lstrip("#").strip("/")
        if name:
            sources[f"{INSTAGRAM_BASE}/explore/tags/{name}/"] = f"#{name}"
    return sources


def _parse_timestamp(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value, tz=timezone.utc)
        ts = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
    except (ValueError, OSError, OverflowError):
        return None


def _to_int(value: Any) -> int:
    """Instagram devuelve -1 o None cuando oculta los likes: lo tratamos como 0."""
    try:
        return max(int(value), 0)
    except (TypeError, ValueError):
        return 0


def _match_source(item: dict[str, Any], sources: dict[str, str]) -> str:
    input_url = (item.get("inputUrl") or "").rstrip("/") + "/"
    if input_url in sources:
        return sources[input_url]
    owner = item.get("ownerUsername")
    return f"@{owner}" if owner else "desconocida"


def _item_to_post(item: dict[str, Any], sources: dict[str, str]) -> Post | None:
    url = item.get("url") or (
        f"{INSTAGRAM_BASE}/p/{item['shortCode']}/" if item.get("shortCode") else None
    )
    timestamp = _parse_timestamp(item.get("timestamp"))
    author = item.get("ownerUsername")
    if not url or not timestamp or not author:
        return None
    return Post(
        url=url,
        author=author,
        caption=(item.get("caption") or "").strip(),
        timestamp=timestamp,
        likes=_to_int(item.get("likesCount")),
        comments=_to_int(item.get("commentsCount")),
        source=_match_source(item, sources),
    )


def _run_actor(
    client: ApifyClient, actor_id: str, run_input: dict[str, Any], max_items: int
) -> list[dict[str, Any]]:
    """Ejecuta un actor y devuelve los ítems de su dataset."""
    logger.info("Ejecutando %s con %s", actor_id, run_input.get("directUrls") or run_input.get("hashtags"))
    try:
        run = client.actor(actor_id).call(run_input=run_input, max_items=max_items, logger=None)
    except ApifyApiError as exc:
        raise ScraperError(f"Apify rechazó la ejecución de {actor_id}: {exc}") from exc
    if run is None:
        raise ScraperError(f"{actor_id} no devolvió información de la ejecución.")
    status = str(getattr(run.status, "value", run.status))
    if status != "SUCCEEDED":
        raise ScraperError(f"{actor_id} terminó con estado {status} (run {run.id}).")
    items = list(client.dataset(run.default_dataset_id).iterate_items())
    logger.info("%s devolvió %d ítems.", actor_id, len(items))
    return items


def fetch_recent_posts(config: dict[str, Any], api_token: str | None = None) -> list[Post]:
    """Ejecuta los actores, filtra por antigüedad y devuelve todos los posts recientes
    ordenados por engagement (de mayor a menor)."""
    token = api_token or os.getenv("APIFY_API_TOKEN")
    if not token:
        raise ScraperError("Falta la variable de entorno APIFY_API_TOKEN.")

    sources = _source_urls(config.get("target_accounts", []), config.get("target_hashtags", []))
    if not sources:
        raise ScraperError("config.json no tiene cuentas ni hashtags configurados.")

    max_per_source = int(config.get("max_posts_per_source", 3))
    hours_lookback = int(config.get("hours_lookback", 24))
    top_n = int(config.get("top_posts_to_select", 5))
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours_lookback)

    max_per_hashtag = int(config.get("max_posts_per_hashtag", 10))
    excluded = {a.strip().lstrip("@").lower() for a in config.get("excluded_accounts", []) if a.strip()}
    account_urls = [u for u in sources if "/explore/tags/" not in u]
    hashtags = [sources[u].lstrip("#") for u in sources if "/explore/tags/" in u]

    client = ApifyClient(token)
    jobs = []
    if account_urls:
        # Las cuentas se scrapean con el actor general, que filtra por fecha en origen.
        jobs.append((ACTOR_ID, {
            "directUrls": account_urls,
            "resultsType": "posts",
            "resultsLimit": max_per_source,
            "onlyPostsNewerThan": f"{hours_lookback} hours",
            "addParentData": False,
        }, max_per_source * len(account_urls)))
    if hashtags:
        # Instagram ya no entrega los posts de un hashtag al actor general sin sesión:
        # se usa el actor dedicado, que cobra por resultado y no filtra por fecha.
        jobs.append((HASHTAG_ACTOR_ID, {
            "hashtags": hashtags,
            "resultsType": "posts",
            "resultsLimit": max_per_hashtag,
        }, max_per_hashtag * len(hashtags)))

    items: list[dict[str, Any]] = []
    failures: list[str] = []
    for actor_id, run_input, max_items in jobs:
        try:
            items.extend(_run_actor(client, actor_id, run_input, max_items))
        except ScraperError as exc:
            logger.error("%s", exc)
            failures.append(str(exc))
    if failures and len(failures) == len(jobs):
        raise ScraperError(" | ".join(failures))

    posts: list[Post] = []
    seen_urls: set[str] = set()
    sources_with_posts: set[str] = set()
    skipped_old = 0

    for item in items:
        if item.get("error"):
            label = _match_source(item, sources)
            if item["error"] == "no_items":
                # Apify lo devuelve tanto si no hubo posts en el período como si la cuenta es privada.
                logger.info("%s: sin publicaciones nuevas en el período (o cuenta privada).", label)
            else:
                logger.warning(
                    "Fuente %s con error: %s", label, item.get("errorDescription") or item["error"]
                )
            continue
        if "postsCount" in item and not item.get("ownerUsername"):
            # Instagram ya no entrega los posts de un hashtag sin sesión iniciada:
            # el actor devuelve solo los datos del hashtag.
            logger.warning(
                "#%s: Instagram no devolvió publicaciones del hashtag (solo sus metadatos).",
                item.get("name", "?"),
            )
            continue
        post = _item_to_post(item, sources)
        if post is None:
            logger.debug("Ítem descartado por datos incompletos: %s", item.get("url"))
            continue
        if post.author.lower() in excluded:
            logger.info("Excluido @%s (excluded_accounts): %s", post.author, post.url)
            continue
        if post.timestamp < cutoff:
            skipped_old += 1
            continue
        if post.url in seen_urls:
            continue
        seen_urls.add(post.url)
        sources_with_posts.add(post.source)
        posts.append(post)

    with_posts = [label for label in sources.values() if label in sources_with_posts]
    logger.info("Fuentes con publicaciones recientes: %s", ", ".join(with_posts) or "ninguna")

    posts.sort(key=lambda p: p.score, reverse=True)
    logger.info(
        "Publicaciones recientes: %d (descartadas por antigüedad: %d). Seleccionadas: %d",
        len(posts), skipped_old, min(top_n, len(posts)),
    )
    return posts


def fetch_top_posts(config: dict[str, Any], api_token: str | None = None) -> list[Post]:
    """Atajo: solo el top `top_posts_to_select`."""
    return fetch_recent_posts(config, api_token)[: int(config.get("top_posts_to_select", 5))]
