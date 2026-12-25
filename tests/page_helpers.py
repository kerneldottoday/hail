"""A running page and a small client that talks to it like the browser does."""

from __future__ import annotations

import http.client
import json
import sys
from urllib.parse import urlencode

from hail.cli import TEMPLATE
from hail.page import server
from hail.store import default_store

ECHO = f'''"{sys.executable}" -I -c "import sys; print('got: ' + sys.stdin.read().strip().splitlines()[-1])"'''


def agent(name: str, command: str = ECHO, more: str = "") -> str:
    return f"[agents.{name}]\npreset = \"command\"\ncommand = '''{command}'''\n{more}\n"


class Client:
    def __init__(self, running: server.Running) -> None:
        self.site = running.site
        self.host = running.site.host
        self.key = running.site.key

    def raw(self, method: str, path: str, body: bytes | None = None, **headers: str | None):
        given = {"Host": self.host, "X-Hail-Key": self.key}
        if body is not None:
            given |= {"Content-Type": "application/json", "Origin": f"http://{self.host}"}
        given |= {k.replace("_", "-"): v for k, v in headers.items()}
        conn = http.client.HTTPConnection(self.host, timeout=30)
        try:
            conn.request(method, path, body=body, headers={k: v for k, v in given.items() if v is not None})
            reply = conn.getresponse()
            return reply.status, reply.read(), reply.headers
        finally:
            conn.close()

    def get(self, name: str, /, **params: str):
        status, body, _ = self.raw("GET", f"/api/{name}?{urlencode(params)}")
        return status, json.loads(body)

    def post(self, name: str, /, **body: object):
        status, answer, _ = self.raw("POST", f"/api/{name}", json.dumps(body).encode())
        return status, json.loads(answer)


def serve():
    return server.start(default_store(), TEMPLATE)
