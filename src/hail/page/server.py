"""The local page and its tiny API.

Only this computer can reach it (127.0.0.1), and only the page hail opened can use it: another web site open in the
same browser has neither the session key nor the right Host and Origin.
"""

from __future__ import annotations

import gzip
import hmac
import json
import os
import secrets
import socket
import sys
import traceback
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .. import __version__, agents_file
from ..app import App, make_app
from ..board import first_choice
from ..config import Config, ConfigError, config_path, load_config
from ..errors import HailError
from ..hub import Request
from ..policy import Policy
from ..store import Store
from . import agents, box, files, jobs
from .jobs import text_of

WEB = Path(__file__).with_name("web")
BODY_MAX = 1_000_000
MESSAGE_MAX = 400_000
SMALL = 4096  # bytes: sent as it is
TYPES = {
    "html": "text/html; charset=utf-8",
    "js": "text/javascript; charset=utf-8",
    "css": "text/css; charset=utf-8",
    "woff2": "font/woff2",
    "svg": "image/svg+xml",
}
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; "
    "img-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cache-Control": "no-store",
}
KEY = "X-Hail-Key"
Body = dict[str, Any]


def load_page() -> dict[str, bytes]:
    """The whole page in memory: no path from a request ever reaches the disk."""
    return {f.name: f.read_bytes() for f in WEB.iterdir() if f.suffix[1:] in TYPES}


def read_config() -> tuple[Config, str]:
    """The agents file as it is now, and what is wrong with it. Without one, the page still opens."""
    if not config_path().is_file():
        return Config({}, Policy(), None), ""
    try:
        return load_config(), ""
    except (ConfigError, OSError, UnicodeDecodeError) as exc:
        return Config({}, Policy(), None), str(exc)


class Site(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # on Windows it would let two programs share the port
    request_queue_size = 64

    def __init__(self, store: Store, template: str, port: int = 0) -> None:
        self.store, self.template = store, template
        self.key, self.page = secrets.token_urlsafe(32), load_page()
        self.ticket = secrets.token_urlsafe(32)
        self.once = Lock()
        try:
            super().__init__(("127.0.0.1", port), Handler)
        except OSError:
            raise HailError(f"port {port} is not free: choose another one with --port") from None
        self.host = f"127.0.0.1:{self.server_address[1]}"
        self.questions: dict[str, Callable[[Body], object]] = {
            "stamp": lambda _: {"stamp": self.stamp()},
            "state": lambda b: self.state(text_of(b, "find")),
            "job": self.job,
            "export": lambda b: {"text": jobs.as_markdown(self.store, text_of(b, "thread"))},
            "nearby": lambda _: agents.nearby(read_config()[0]),
            "inbox": lambda _: box.delivered(self.store),
            "planned": lambda _: box.planned(self.store),
        }
        self.actions: dict[str, Callable[[Body], object]] = {
            "send": self.send,
            "again": lambda b: jobs.again(make_app(), text_of(b, "thread"), text_of(b, "ref")),
            "close": self.close_job,
            "file": lambda b: files.read(self.store, read_config()[0], text_of(b, "thread")),
            "health": lambda b: agents.health(self.app(), text_of(b, "agent"), b.get("ask") is True),
            "look": lambda b: {"found": agents.look(read_config()[0], text_of(b, "host"))},
            "add": self.add,
            "remove": self.remove,
            "read": lambda b: {"text": box.read(self.store, text_of(b, "agent"), text_of(b, "id", 300))},
            "clear": self.clear,
        }

    # what the page asks ---------------------------------------------------------------------------

    def enter(self, given: str) -> str | None:
        """The session key, once, for the ticket given to the browser."""
        with self.once:
            if not self.ticket or not hmac.compare_digest(given.encode("utf-8", "replace"), self.ticket.encode()):
                return None
            self.ticket = ""
            return self.key

    def app(self) -> App:
        return make_app()

    def stamp(self) -> str:
        try:
            info = config_path().stat()
            file = f"{info.st_mtime_ns}-{info.st_size}"
        except OSError:
            file = "none"
        return f"{jobs.stamp(self.store)}-{file}"

    def state(self, find: str = "") -> dict[str, Any]:
        mark = self.stamp()  # before reading: what changes in between is seen next time
        config, wrong = read_config()
        return {
            "version": __version__,
            "stamp": mark,
            "wrong": wrong,
            "agents": agents.listing(config, self.store),
            "jobs": jobs.listing(self.store, config, find.strip()),
            "cut": len(self.store.threads(jobs.LISTED + 1)) > jobs.LISTED,
            "first": first_choice(self.store, config) or "",
            "feeds": box.has_any(config),
            "machine": machine(),
            **agents.where(),
        }

    def job(self, body: Body) -> object:
        thread = text_of(body, "thread")
        told = jobs.opened(self.store, read_config()[0], thread)
        jobs.mark_seen(self.store, thread)
        return told

    def send(self, body: Body) -> object:
        req = Request(
            message=text_of(body, "message", MESSAGE_MAX),
            agent=text_of(body, "agent"),
            thread=text_of(body, "thread") or None,
            mode=text_of(body, "mode") or None,
            expect=text_of(body, "expect", 500).strip() or None,
        )
        return jobs.send(self.app(), req, text_of(body, "ref"))

    def close_job(self, body: Body) -> object:
        jobs.close(self.store, text_of(body, "thread"), body.get("yes") is not False)
        return {}

    def add(self, body: Body) -> object:
        agents.add(body, self.template)
        return self.state()

    def remove(self, body: Body) -> object:
        agents_file.remove(text_of(body, "agent"))
        return self.state()

    def clear(self, _: Body) -> object:
        box.clear(self.store)
        return box.delivered(self.store)

    def handle_error(self, request: Any, client_address: Any) -> None:
        """A tab closed too early is nothing to read about in the terminal; anything else still is."""
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            super().handle_error(request, client_address)


def machine() -> str:
    """Whose agents these are, when hail runs on a server you reached over SSH."""
    return socket.gethostname() if os.environ.get("SSH_CONNECTION") else ""


class Handler(BaseHTTPRequestHandler):
    server: Site
    server_version, sys_version = "hail", ""
    protocol_version = "HTTP/1.1"
    timeout = 30  # between two questions

    def log_message(self, *_: object) -> None:
        """Silent: the terminal stays readable."""

    def _send(self, status: int, kind: str, body: bytes) -> None:
        headers = {**HEADERS, "Content-Type": TYPES.get(kind, kind)}
        if len(body) > SMALL and kind != "woff2" and "gzip" in self.headers.get("Accept-Encoding", ""):
            body = gzip.compress(body, 3)
            headers["Content-Encoding"] = "gzip"
        self.send_response(status)
        for name, value in {**headers, "Content-Length": len(body)}.items():
            self.send_header(name, str(value))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, value: object) -> None:
        self._send(status, "application/json", json.dumps(value, ensure_ascii=False).encode("utf-8", "replace"))

    def _from_here(self) -> bool:
        """The right address (no DNS trick), and no other site."""
        own = self.headers.get("Host") == self.server.host
        return own and self.headers.get("Origin") in (None, f"http://{self.server.host}")

    def _ours(self) -> bool:
        """Our own page, with the session key."""
        given = self.headers.get(KEY, "")
        return self._from_here() and hmac.compare_digest(given.encode("utf-8", "replace"), self.server.key.encode())

    def do_GET(self) -> None:
        if self.headers.get("Content-Length") or self.headers.get("Transfer-Encoding"):
            self.close_connection = True  # not read, so it must not pass for the next question
        url = urlsplit(self.path)
        path = url.path.lstrip("/") or "index.html"
        if path in self.server.page and self.headers.get("Host") == self.server.host:
            return self._send(200, path.rsplit(".", 1)[-1], self.server.page[path])
        if not self._ours():
            return self._json(403, {"error": "this page is not open any more: run hail again"})
        asked = {k: v[0] for k, v in parse_qs(url.query).items()}
        return self._answer(self.server.questions.get(path.removeprefix("api/")), asked)

    def do_POST(self) -> None:
        raw = self._given()
        if raw is None:
            return self._json(400, {"error": "bad request"})
        if self.path == "/api/enter" and self._from_here():
            key = self.server.enter(raw.decode("utf-8", "replace"))
            return self._json(200, {"key": key}) if key else self._json(403, {"error": "this link was already used"})
        if not self._ours() or self.headers.get("Content-Type") != "application/json":
            return self._json(403, {"error": "this page is not open any more: run hail again"})
        try:
            body = json.loads(raw)
        except ValueError:
            body = None
        if not isinstance(body, dict):
            return self._json(400, {"error": "bad request"})
        return self._answer(self.server.actions.get(self.path.removeprefix("/api/")), body)

    def _given(self) -> bytes | None:
        told = self.headers.get("Content-Length") or ""
        size = int(told) if told.isascii() and told.isdigit() else -1
        if not 0 <= size <= BODY_MAX or self.headers.get("Transfer-Encoding"):
            self.close_connection = True  # what is left unread must not pass for the next question
            return None
        return self.rfile.read(size)

    def _answer(self, action: Callable[[Body], object] | None, body: Body) -> None:
        if action is None:
            return self._json(404, {"error": "bad request"})
        try:
            status, told = 200, action(body)
        except (HailError, ConfigError) as exc:  # said in words that a person can act on
            status, told = 409, {"error": str(exc)}
        except Exception as exc:  # said to the page, instead of a connection that drops
            traceback.print_exc()
            status, told = 500, {"error": f"something broke in hail ({type(exc).__name__}): see the terminal"}
        self._json(status, told)


class Running:
    def __init__(self, site: Site, thread: Thread) -> None:
        self.site, self.thread = site, thread
        # After the "#": never sent over the network, never in a log.
        self.address = f"http://{site.host}/#key={site.key}"
        # For the browser hail starts: other users of this computer can read its command line. Works once.
        self.link = f"http://{site.host}/#ticket={site.ticket}"

    def wait(self) -> None:
        try:
            while self.thread.is_alive():
                self.thread.join(0.5)  # a plain join would swallow Ctrl+C on Windows
        except KeyboardInterrupt:
            pass


@contextmanager
def start(store: Store, template: str, port: int = 0) -> Iterator[Running]:
    site = Site(store, template, port)
    thread = Thread(target=site.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
    thread.start()
    try:
        yield Running(site, thread)
    finally:
        site.shutdown()
        site.server_close()
