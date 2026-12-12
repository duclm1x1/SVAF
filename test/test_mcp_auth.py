from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from svaf_mcp_server import _BearerAuthMiddleware


def _app():
    app = Starlette(routes=[Route("/", lambda request: PlainTextResponse("ok"))])
    app.add_middleware(_BearerAuthMiddleware, token="secret")
    return app


def test_http_auth_requires_bearer_token():
    client = TestClient(_app())

    assert client.get("/").status_code == 401
    assert client.get("/", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/", headers={"Authorization": "Bearer secret"}).text == "ok"
