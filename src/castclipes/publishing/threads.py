"""Publicação de vídeo nativo no Threads."""

from __future__ import annotations

import time
from datetime import datetime
from urllib.parse import quote

import httpx

from ..config import Settings
from ..models import ClipFormat, PublishResult, RenderedClip
from .graph import GraphClient, GraphError
from .threads_token import ThreadsTokenManager

GRAPH = "https://graph.threads.net/v1.0"
TEXT_LIMIT = 500


class ThreadsPublisher:
    supports = frozenset({ClipFormat.LONG, ClipFormat.SHORT})
    max_duration_seconds = 300
    native_schedule = False

    def __init__(
        self, settings: Settings, client: httpx.Client | None = None, sleep=time.sleep
    ) -> None:
        self._sleep = sleep
        self._media_base = settings.threads_media_base_url.rstrip("/")
        self._output = settings.output_dir
        self.requires_instagram = not self._media_base
        if self.requires_instagram:
            self.supports = frozenset({ClipFormat.SHORT})
        self._user = settings.threads_user_id
        self._client = client or httpx.Client(timeout=httpx.Timeout(120.0, connect=30.0))
        self._tokens = ThreadsTokenManager(
            settings.threads_access_token,
            settings.data_dir / "threads_token.json",
            self._client,
        )
        self._ig_base = f"https://graph.facebook.com/{settings.facebook_api_version}"
        self._instagram = GraphClient(
            settings.instagram_access_token or settings.facebook_page_access_token, self._client, sleep
        )
        self._api = GraphClient(self._tokens.token, self._client, sleep)

    def maintain(self) -> None:
        """Renova o token quando necessário; chamado em cada rodada do pipeline."""
        self._tokens.refresh_if_due()
        self._api.token = self._tokens.token

    def publish(self, clip: RenderedClip, publish_at: datetime | None = None) -> PublishResult:
        meta = clip.metadata
        if meta is None:
            raise ValueError("RenderedClip sem metadata")
        if clip.duration_seconds > self.max_duration_seconds:
            raise GraphError("Threads aceita vídeos de até 5 minutos")
        self.maintain()
        if self._media_base:
            relative = clip.path.resolve().relative_to(self._output.resolve())
            video_url = f"{self._media_base}/{quote(relative.as_posix())}"
        else:
            media_id = clip.extra.get("instagram_media_id")
            if not media_id:
                raise GraphError("Threads precisa do Reel no Instagram ou de THREADS_MEDIA_BASE_URL")
            media = self._instagram.get(f"{self._ig_base}/{media_id}", {"fields": "media_url"})
            video_url = media.get("media_url")
            if not video_url:
                raise GraphError("Instagram não forneceu a URL do vídeo para o Threads")
        container = self._api.post(
            f"{GRAPH}/{self._user}/threads",
            data={"media_type": "VIDEO", "text": meta.title[:TEXT_LIMIT], "video_url": video_url},
        )
        container_id = container["id"]
        for _ in range(12):
            status = self._api.get(f"{GRAPH}/{container_id}", {"fields": "status,error_message"})
            if status.get("status") == "FINISHED":
                break
            if status.get("status") != "IN_PROGRESS":
                raise GraphError(f"Threads recusou o vídeo: {status.get('error_message') or status.get('status')}")
            self._sleep(60)
        else:
            raise GraphError("Tempo esgotado no processamento do vídeo pelo Threads")
        post = self._api.post(
            f"{GRAPH}/{self._user}/threads_publish", data={"creation_id": container["id"]}
        )
        try:
            url = self._api.get(f"{GRAPH}/{post['id']}", {"fields": "permalink"}).get("permalink")
        except GraphError:  # o post já saiu; o link é só informativo
            url = None
        return PublishResult(post["id"], url)
