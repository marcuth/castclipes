from __future__ import annotations

import argparse
import logging
import re
import time

from .config import Settings


class RedactSecretsFilter(logging.Filter):
    """Remove credential query parameters from third-party HTTP log messages."""

    _credential_query = re.compile(
        r"(?i)([?&](?:access_token|fb_exchange_token|client_secret)=)[^&\s]+"
    )

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = self._credential_query.sub(r"\1[REDACTED]", message)
        if redacted != message:
            record.msg = redacted
            record.args = ()
        return True


def _video_id(value: str) -> str:
    match = re.search(r"(?:v=|youtu\.be/|/live/|/shorts/)([\w-]{11})", value)
    return match.group(1) if match else value


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="castclipes", description="CastClipes: cortes e shorts de podcast")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("run", help="verifica os feeds uma vez e processa os vídeos novos")
    sub.add_parser("watch", help="repete `run` a cada POLL_INTERVAL_SECONDS")
    p_video = sub.add_parser("process", help="processa um vídeo específico (URL ou ID)")
    p_video.add_argument("video")
    p_video.add_argument(
        "--format", choices=["long", "short", "both"], default=None,
        help="formatos a gerar (padrão: CLIP_FORMATS do .env)",
    )
    p_chan = sub.add_parser("resolve-channel", help="descobre o ID da playlist de lives de um @handle")
    p_chan.add_argument("handle")
    sub.add_parser("auth-youtube", aliases=["youtube-auth"], help="faz o login OAuth e salva o token")
    args = parser.parse_args(argv)

    settings = Settings()
    logging.basicConfig(
        level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    for handler in logging.getLogger().handlers:
        handler.addFilter(RedactSecretsFilter())

    if args.command == "resolve-channel":
        from .downloader import VideoDownloader
        from .sources.rss import live_playlist_id

        channel_id, name = VideoDownloader(settings.work_dir).resolve_channel_id(args.handle)
        print(f"{live_playlist_id(channel_id)}  # lives de {name}")
        return
    if args.command in {"auth-youtube", "youtube-auth"}:
        from .publishing.youtube import load_credentials

        load_credentials(settings.youtube_client_secrets_file, settings.youtube_token_file)
        print(f"Token salvo em {settings.youtube_token_file}")
        return

    from .container import build_pipeline
    from .models import ClipFormat, SourceVideo

    pipeline = build_pipeline(settings)
    try:
        if args.command == "run":
            pipeline.run_once()
        elif args.command == "process":
            vid = _video_id(args.video)
            pipeline.store.mark(vid, "failed", "reprocessamento manual")  # libera para reprocessar
            formats = None
            if args.format:
                formats = list(ClipFormat) if args.format == "both" else [ClipFormat(args.format)]
            pipeline.process(SourceVideo(id=vid, title=""), force=True, formats=formats)
        else:
            while True:
                pipeline.run_once()
                time.sleep(settings.poll_interval_seconds)
    except KeyboardInterrupt:
        pass
    finally:
        pipeline.store.close()
