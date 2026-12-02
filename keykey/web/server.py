"""The Mini App web server lives in the bot's process: aiohttp is already there (aiogram uses it)."""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from aiohttp import web

from keykey.container import Services
from keykey.web.api import owner_only, setup_routes

logger = logging.getLogger("keykey.web")

STATIC = Path(__file__).parent / "static"
MAX_BODY = 256 * 1024  # JSON only: media for the menu goes through the bot chat


@web.middleware
async def security_headers(request: web.Request, handler) -> web.StreamResponse:
    response = await handler(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    return response


def index_html() -> str:
    """index.html with ?v=<hash of the assets>: Telegram's webview keeps old CSS/JS otherwise."""
    digest = hashlib.sha1()
    for name in ("app.js", "style.css"):
        digest.update((STATIC / name).read_bytes())
    return (STATIC / "index.html").read_text(encoding="utf-8").replace("?v=1", f"?v={digest.hexdigest()[:10]}")


def build_app(svc: Services) -> web.Application:
    app = web.Application(client_max_size=MAX_BODY, middlewares=[security_headers, owner_only(svc)])
    setup_routes(app, svc)

    page = index_html()

    async def index(request: web.Request) -> web.Response:
        return web.Response(text=page, content_type="text/html", headers={"Cache-Control": "no-cache"})

    async def health(request: web.Request) -> web.Response:
        return web.Response(text="ok")

    app.router.add_get("/", index)
    app.router.add_get("/health", health)
    app.router.add_static("/static/", STATIC, append_version=False)
    return app


class WebServer:
    def __init__(self, svc: Services) -> None:
        self.svc = svc
        self.runner: web.AppRunner | None = None

    async def start(self) -> None:
        port = self.svc.config.web_port
        if not port:
            logger.info("Mini App server is off (WEB_PORT=0)")
            return
        self.runner = web.AppRunner(build_app(self.svc), access_log=None)
        await self.runner.setup()
        await web.TCPSite(self.runner, "0.0.0.0", port).start()
        logger.info("Mini App server on :%s", port)

    async def stop(self) -> None:
        if self.runner is not None:
            await self.runner.cleanup()
            self.runner = None
