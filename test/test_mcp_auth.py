from types import SimpleNamespace

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from svaf_mcp_server import _BearerAuthMiddleware


def _app():
    app = Starlette(routes=[Route("/", lambda request: PlainTextResponse("ok"))])
    app.add_middleware(_BearerAuthMiddleware, token="secret")
    return app


def test_oauth_protected_resource_metadata():
    oauth = {
        "issuer": "https://issuer.example",
        "jwks_url": "https://issuer.example/.well-known/jwks.json",
        "audience": "svaf",
    }
    app = Starlette(routes=[Route("/", lambda request: PlainTextResponse("ok"))])
    app.add_middleware(
        _BearerAuthMiddleware,
        token="",
        oauth=oauth,
        resource_url="https://svaf.example/mcp",
    )
    client = TestClient(app)

    metadata = client.get("/.well-known/oauth-protected-resource")
    assert metadata.status_code == 200
    payload = metadata.json()
    assert payload["resource"] == "https://svaf.example/mcp"
    assert payload["authorization_servers"] == ["https://issuer.example"]

    denied = client.get("/")
    assert denied.status_code == 401
    assert "resource_metadata=" in denied.headers["www-authenticate"]


def test_oauth_jwt_bearer_is_accepted(monkeypatch):
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = private.public_key()

    class FakeJWKS:
        def __init__(self, _url):
            pass

        def get_signing_key_from_jwt(self, _token):
            return SimpleNamespace(key=public)

    monkeypatch.setattr(jwt, "PyJWKClient", FakeJWKS)
    oauth = {
        "issuer": "https://issuer.example",
        "jwks_url": "https://issuer.example/jwks",
        "audience": "svaf",
    }
    app = Starlette(routes=[Route("/", lambda request: PlainTextResponse("ok"))])
    app.add_middleware(
        _BearerAuthMiddleware, token="", oauth=oauth,
        resource_url="https://svaf.example/mcp",
    )
    token = jwt.encode(
        {
            "sub": "user",
            "iss": oauth["issuer"],
            "aud": oauth["audience"],
            "exp": 4102444800,
        },
        private,
        algorithm="RS256",
    )
    client = TestClient(app)

    assert client.get("/", headers={"Authorization": f"Bearer {token}"}).text == "ok"
    assert client.get("/", headers={"Authorization": f"Bearer {token}x"}).status_code == 401


def test_http_auth_requires_bearer_token():
    client = TestClient(_app())

    assert client.get("/").status_code == 401
    assert client.get("/", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/", headers={"Authorization": "Bearer secret"}).text == "ok"
