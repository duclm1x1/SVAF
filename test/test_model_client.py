"""Offline tests for the SVAF runner model provider client (svaf_model)."""

from __future__ import annotations

import base64
import json

import httpx
import pytest

import svaf_model

_ENV_KEYS = (
    "SVAF_MODEL_BASE_URL",
    "SVAF_MODEL_API_KEY",
    "SVAF_MODEL",
    "SVAF_MODEL_SCOUT",
    "SVAF_MODEL_ANSWER",
    "SVAF_MODEL_SCOUT_AUDIO",
    "SVAF_MODEL_PRICE_IN",
    "SVAF_MODEL_PRICE_OUT",
)


@pytest.fixture(autouse=True)
def _clean_model_env(monkeypatch):
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def make_client():
    created = []

    def _make(handler, config=None):
        http = httpx.Client(transport=httpx.MockTransport(handler))
        created.append(http)
        return svaf_model.ModelClient(config or _cfg(), client=http)

    yield _make
    for http in created:
        http.close()


def _cfg(**overrides):
    cfg = {
        "base_url": "http://x/v1",
        "api_key": "sek",
        "model": "m",
        "scout_model": "m",
        "answer_model": "m",
        "supports_audio": False,
        "price_in": None,
        "price_out": None,
    }
    cfg.update(overrides)
    return cfg


def _set_env(monkeypatch, **values):
    for name, value in values.items():
        monkeypatch.setenv(name, value)


# --- provider_config / configured -------------------------------------------


def test_provider_config_requires_all_env(monkeypatch):
    assert svaf_model.provider_config() is None
    assert svaf_model.configured() is False

    monkeypatch.setenv("SVAF_MODEL_BASE_URL", "http://x/v1")
    monkeypatch.setenv("SVAF_MODEL_API_KEY", "k")
    assert svaf_model.provider_config() is None

    monkeypatch.delenv("SVAF_MODEL_API_KEY")
    monkeypatch.setenv("SVAF_MODEL", "m")
    assert svaf_model.provider_config() is None

    monkeypatch.setenv("SVAF_MODEL_API_KEY", "   ")
    assert svaf_model.provider_config() is None

    monkeypatch.setenv("SVAF_MODEL_API_KEY", "k")
    monkeypatch.setenv("SVAF_MODEL_BASE_URL", "http://x/v1/")
    cfg = svaf_model.provider_config()
    assert cfg == {
        "base_url": "http://x/v1",
        "api_key": "k",
        "model": "m",
        "scout_model": "m",
        "answer_model": "m",
        "supports_audio": False,
        "price_in": None,
        "price_out": None,
    }
    assert svaf_model.configured() is True


def test_provider_config_slash_only_base_url_is_unconfigured(monkeypatch):
    _set_env(
        monkeypatch,
        SVAF_MODEL_BASE_URL="///",
        SVAF_MODEL_API_KEY="k",
        SVAF_MODEL="m",
    )
    assert svaf_model.provider_config() is None


def test_provider_config_role_overrides_audio_and_prices(monkeypatch):
    _set_env(
        monkeypatch,
        SVAF_MODEL_BASE_URL=" https://host/v1/// ",
        SVAF_MODEL_API_KEY="key",
        SVAF_MODEL="base-model",
        SVAF_MODEL_SCOUT="scout-model",
        SVAF_MODEL_ANSWER="answer-model",
        SVAF_MODEL_SCOUT_AUDIO=" YES ",
        SVAF_MODEL_PRICE_IN="0.25",
        SVAF_MODEL_PRICE_OUT="1.5",
    )
    cfg = svaf_model.provider_config()
    assert cfg["base_url"] == "https://host/v1"
    assert cfg["model"] == "base-model"
    assert cfg["scout_model"] == "scout-model"
    assert cfg["answer_model"] == "answer-model"
    assert cfg["supports_audio"] is True
    assert cfg["price_in"] == pytest.approx(0.25)
    assert cfg["price_out"] == pytest.approx(1.5)
    assert isinstance(cfg["price_in"], float)
    assert isinstance(cfg["price_out"], float)


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes", "Yes"])
def test_provider_config_audio_truthy_values(monkeypatch, value):
    _set_env(
        monkeypatch,
        SVAF_MODEL_BASE_URL="http://x/v1",
        SVAF_MODEL_API_KEY="k",
        SVAF_MODEL="m",
        SVAF_MODEL_SCOUT_AUDIO=value,
    )
    assert svaf_model.provider_config()["supports_audio"] is True


@pytest.mark.parametrize("value", ["", "0", "false", "no", "on", "2"])
def test_provider_config_audio_falsy_values(monkeypatch, value):
    _set_env(
        monkeypatch,
        SVAF_MODEL_BASE_URL="http://x/v1",
        SVAF_MODEL_API_KEY="k",
        SVAF_MODEL="m",
        SVAF_MODEL_SCOUT_AUDIO=value,
    )
    assert svaf_model.provider_config()["supports_audio"] is False


def test_provider_config_empty_role_overrides_fall_back_to_model(monkeypatch):
    _set_env(
        monkeypatch,
        SVAF_MODEL_BASE_URL="http://x/v1",
        SVAF_MODEL_API_KEY="k",
        SVAF_MODEL="m",
        SVAF_MODEL_SCOUT="  ",
        SVAF_MODEL_ANSWER="",
    )
    cfg = svaf_model.provider_config()
    assert cfg["scout_model"] == "m"
    assert cfg["answer_model"] == "m"


def test_provider_config_invalid_prices_are_ignored(monkeypatch):
    _set_env(
        monkeypatch,
        SVAF_MODEL_BASE_URL="http://x/v1",
        SVAF_MODEL_API_KEY="k",
        SVAF_MODEL="m",
        SVAF_MODEL_PRICE_IN="not-a-number",
        SVAF_MODEL_PRICE_OUT="",
    )
    cfg = svaf_model.provider_config()
    assert cfg["price_in"] is None
    assert cfg["price_out"] is None


# --- content part helpers ----------------------------------------------------


def test_image_part_builds_data_url():
    expected = base64.b64encode(b"jpegbytes").decode("ascii")
    assert svaf_model.image_part(b"jpegbytes") == {
        "type": "image_url",
        "image_url": {"url": f"data:image/jpeg;base64,{expected}"},
    }
    png = svaf_model.image_part(b"\x00\x01", mime="image/png")
    assert png["image_url"]["url"] == "data:image/png;base64,AAE="


def test_audio_part_builds_input_audio():
    assert svaf_model.audio_part(b"wavbytes") == {
        "type": "input_audio",
        "input_audio": {
            "data": base64.b64encode(b"wavbytes").decode("ascii"),
            "format": "wav",
        },
    }
    mp3 = svaf_model.audio_part(b"mp3", fmt="mp3")
    assert mp3["input_audio"]["format"] == "mp3"


# --- chat --------------------------------------------------------------------


def test_model_client_posts_openai_payload_and_parses_usage(make_client):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(
            200,
            json={
                "model": "m-2026",
                "choices": [{"message": {"content": '{"ok": true}'}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            },
        )

    client = make_client(handler, _cfg(api_key="sek"))
    out = client.chat(
        [
            {"role": "system", "content": "s"},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "look"},
                    svaf_model.image_part(b"jpegbytes"),
                ],
            },
        ]
    )
    assert out == {
        "content": '{"ok": true}',
        "model": "m-2026",
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }
    assert len(calls) == 1
    req = calls[0]
    assert req.method == "POST"
    assert str(req.url) == "http://x/v1/chat/completions"
    assert req.headers["authorization"] == "Bearer sek"
    body = json.loads(req.content)
    assert body["model"] == "m"
    assert len(body["messages"]) == 2
    part = body["messages"][1]["content"][1]
    assert part["type"] == "image_url"
    assert part["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert "max_tokens" not in body


def test_chat_model_override_max_tokens_and_model_fallback(make_client):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}]})

    client = make_client(handler, _cfg(base_url="http://x/v1/"))
    out = client.chat(
        [{"role": "user", "content": "q"}], model="scout-x", max_tokens=64
    )
    assert str(calls[0].url) == "http://x/v1/chat/completions"
    body = json.loads(calls[0].content)
    assert body["model"] == "scout-x"
    assert body["max_tokens"] == 64
    assert out["content"] == "hi"
    assert out["model"] == "scout-x"
    assert out["usage"] == {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
    }


def test_chat_concatenates_list_content_parts(make_client):
    def handler(request):
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": [
                                {"type": "text", "text": "part one "},
                                {"type": "image_url", "image_url": {"url": "data:,"}},
                                {"type": "text", "text": "part two"},
                            ]
                        }
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3},
            },
        )

    out = make_client(handler).chat([{"role": "user", "content": "q"}])
    assert out["content"] == "part one part two"
    assert out["usage"]["total_tokens"] == 3


def test_chat_none_content_is_empty_string(make_client):
    def handler(request):
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": None}}],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            },
        )

    out = make_client(handler).chat([{"role": "user", "content": "q"}])
    assert out["content"] == ""


def test_chat_usage_defaults_and_total_fallback(make_client):
    responses = iter(
        [
            {"choices": [{"message": {"content": "a"}}]},
            {
                "choices": [{"message": {"content": "b"}}],
                "usage": {"prompt_tokens": 7, "completion_tokens": 3},
            },
        ]
    )

    def handler(request):
        return httpx.Response(200, json=next(responses))

    client = make_client(handler)
    first = client.chat([{"role": "user", "content": "q"}])
    assert first["usage"] == {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
    }
    second = client.chat([{"role": "user", "content": "q"}])
    assert second["usage"] == {
        "prompt_tokens": 7,
        "completion_tokens": 3,
        "total_tokens": 10,
    }


def test_chat_http_error_raises_model_error(make_client):
    client = make_client(lambda r: httpx.Response(500, text="boom"))
    with pytest.raises(svaf_model.ModelError) as excinfo:
        client.chat([{"role": "user", "content": "hi"}])
    message = str(excinfo.value)
    assert message.startswith("model call failed:")
    assert "500" in message
    assert "boom" in message


def test_chat_timeout_raises_model_error(make_client):
    def handler(request):
        raise httpx.ReadTimeout("timed out")

    client = make_client(handler)
    with pytest.raises(svaf_model.ModelError) as excinfo:
        client.chat([{"role": "user", "content": "hi"}])
    assert str(excinfo.value).startswith("model call failed:")


def test_chat_transport_error_raises_model_error(make_client):
    def handler(request):
        raise httpx.ConnectError("connection refused")

    client = make_client(handler)
    with pytest.raises(svaf_model.ModelError) as excinfo:
        client.chat([{"role": "user", "content": "hi"}])
    assert str(excinfo.value).startswith("model call failed:")
    assert "connection refused" in str(excinfo.value)


def test_chat_invalid_json_body_raises_model_error(make_client):
    client = make_client(lambda r: httpx.Response(200, text="<html>oops</html>"))
    with pytest.raises(svaf_model.ModelError):
        client.chat([{"role": "user", "content": "hi"}])


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"choices": []},
        {"choices": [{}]},
        {"choices": [{"message": "nope"}]},
        {"choices": [{"message": {"content": 123}}]},
    ],
)
def test_chat_malformed_response_shape_raises_model_error(make_client, payload):
    client = make_client(lambda r: httpx.Response(200, json=payload))
    with pytest.raises(svaf_model.ModelError) as excinfo:
        client.chat([{"role": "user", "content": "hi"}])
    assert str(excinfo.value).startswith("model call failed:")


def test_chat_missing_config_raises_model_error_before_request():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": "x"}}]})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        for missing in ("base_url", "api_key", "model"):
            config = _cfg()
            config[missing] = ""
            client = svaf_model.ModelClient(config, client=http)
            with pytest.raises(svaf_model.ModelError):
                client.chat([{"role": "user", "content": "hi"}])
        assert calls == []
    finally:
        http.close()


def test_close_closes_only_owned_http_client():
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    injected = svaf_model.ModelClient(_cfg(), client=http)
    injected.close()
    assert not http.is_closed
    http.close()

    owned = svaf_model.ModelClient(_cfg())
    try:
        assert not owned.client.is_closed
        owned.close()
        assert owned.client.is_closed
    finally:
        owned.close()


# --- parse_json_content ------------------------------------------------------


@pytest.mark.parametrize(
    "content, expected",
    [
        ('{"a": 1}', {"a": 1}),
        ('```json\n{"a": 1}\n```', {"a": 1}),
        ('```\n{"a": {"b": [1, 2]}}\n```', {"a": {"b": [1, 2]}}),
        (
            'Sure, here is the action:\n{"action": "finish", "status": "done"}\nHope that helps!',
            {"action": "finish", "status": "done"},
        ),
        ('{"a": 1}{"b": 2}', {"a": 1}),
        ('  {"text": "brace } and { inside"}  ', {"text": "brace } and { inside"}),
    ],
)
def test_parse_json_content_extracts_object(content, expected):
    assert svaf_model.parse_json_content(content) == expected


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        "",
        "   ",
        "[1, 2, 3]",
        '```json\n{"a": \n```',
        "{broken",
    ],
)
def test_parse_json_content_invalid_raises_model_error(content):
    with pytest.raises(svaf_model.ModelError):
        svaf_model.parse_json_content(content)


# --- estimate_cost -----------------------------------------------------------


def test_estimate_cost_none_without_both_prices():
    usage = {"prompt_tokens": 1000, "completion_tokens": 500, "total_tokens": 1500}
    for config in (_cfg(), _cfg(price_in=0.5), _cfg(price_out=1.0)):
        client = svaf_model.ModelClient(config)
        try:
            assert client.estimate_cost(usage) is None
        finally:
            client.close()


def test_estimate_cost_computes_from_prices_per_million():
    client = svaf_model.ModelClient(_cfg(price_in=0.5, price_out=2.0))
    try:
        cost = client.estimate_cost(
            {"prompt_tokens": 1000, "completion_tokens": 500, "total_tokens": 1500}
        )
        assert cost == pytest.approx((1000 * 0.5 + 500 * 2.0) / 1_000_000)
        assert isinstance(cost, float)
        assert client.estimate_cost({}) == 0.0
    finally:
        client.close()
