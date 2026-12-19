"""SVAF Runner (System B): model-driven scout/read/answer loops.

The runner reads provider settings from ``SVAF_MODEL_*`` (or an explicit
``model_config``) and talks to an OpenAI-compatible chat model through
:class:`svaf_model.ModelClient` using JSON actions instead of vendor
tool-calling. Budgets are enforced atomically by the store; coverage gaps are
never reported as complete.
"""

from __future__ import annotations

import asyncio
import json
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

import svaf_protocol
import svaf_scout
from svaf_model import (
    ModelClient,
    ModelError,
    audio_part,
    image_part,
    parse_json_content,
    provider_config,
)
from svaf_protocol import BudgetExhausted, ProtocolError, coverage_view, map_index
from svaf_store import SVAFStore, StoreError

SCOUT_PROMPT = (
    "svaf-scout-v1: You are the SVAF scout. Inspect the assigned video segment "
    "by replying with exactly one JSON action per turn. Actions: "
    '{"action":"frames","mode":"frames"|"sheet","points":[ms|"mm:ss"],'
    '"spans":[[a,b]],"count":n} to request frames or a contact sheet; '
    '{"action":"audio","spans":[[a,b]]} to hear audio; '
    '{"action":"search","query":str} to search the index; '
    '{"action":"record","observations":[...]} to record evidence-bound '
    'observations (content observations need "modality","kind","t_start_ms",'
    '"t_end_ms","text","evidence_ids"; cover notes need "kind":"cover"|"empty",'
    '"layer":"visual"|"audio"|"text", an integer span inside the segment and '
    'cited evidence covering every shot/clip at the declared granularity); '
    '{"action":"finish","status":"done"|"partial","summary":{...}} to end the '
    "segment. Rules: cite evidence_ids only from previous tool results; "
    "record cover notes for every planned layer at the declared granularity; "
    "finish with status partial if unsure or a planned layer is missing; "
    "reply ONLY JSON with no prose."
)

ANSWER_PROMPT = (
    "svaf-answer-v1: You answer a question about a video using the SVAF map "
    "and the scout's recorded observations. Reply ONLY with one JSON object: "
    '{"answer": str, "claims": [{"text": str, "t_start_ms": int, '
    '"t_end_ms": int, "observation_ids": [int], "evidence_ids": [str]}], '
    '"not_covered": [str]}. Cite observation ids shown as obs#<id> in the '
    "map and/or served evidence ids; times are milliseconds within the video "
    "duration with t_start_ms <= t_end_ms. List anything not supported by the "
    "observations in not_covered. Do not invent observations or evidence."
)

DEFAULT_READ_BUDGET = {
    "job": dict(svaf_scout.DEFAULT_JOB_BUDGET),
    "segment": dict(svaf_scout.DEFAULT_SEGMENT_BUDGET),
}


class RunnerError(RuntimeError):
    """Runner job or execution error."""


class RunnerConfigError(RunnerError):
    """Missing or invalid model provider configuration."""


MODEL_NOT_CONFIGURED_MESSAGE = (
    "model provider not configured: set "
    "SVAF_MODEL_BASE_URL/SVAF_MODEL_API_KEY/SVAF_MODEL"
)


def _merge_budget(budget: dict | None) -> dict:
    """Overlay partial job/segment budget overrides onto defaults."""
    if budget is None:
        budget = {}
    if not isinstance(budget, dict):
        raise RunnerConfigError("budget must be an object")
    job_over = budget.get("job") or {}
    seg_over = budget.get("segment") or {}
    if not isinstance(job_over, dict) or not isinstance(seg_over, dict):
        raise RunnerConfigError("budget.job and budget.segment must be objects")
    return {
        "job": {**svaf_scout.DEFAULT_JOB_BUDGET, **job_over},
        "segment": {**svaf_scout.DEFAULT_SEGMENT_BUDGET, **seg_over},
    }


def _resolve_model_config(
    model_config: dict | None, *, require_endpoint: bool = True
) -> dict:
    config = model_config if model_config is not None else provider_config()
    if not config:
        raise RunnerConfigError(
            "model provider not configured: set SVAF_MODEL_BASE_URL, "
            "SVAF_MODEL_API_KEY, SVAF_MODEL"
        )
    if not isinstance(config, dict):
        raise RunnerConfigError("model provider config must be an object")
    resolved = dict(config)
    base_model = resolved.get("model")
    if not resolved.get("scout_model"):
        resolved["scout_model"] = base_model
    if not resolved.get("answer_model"):
        resolved["answer_model"] = base_model
    resolved.setdefault("supports_audio", False)
    resolved.setdefault("price_in", None)
    resolved.setdefault("price_out", None)
    for role in ("scout_model", "answer_model"):
        value = resolved.get(role)
        if not isinstance(value, str) or not value.strip():
            raise RunnerConfigError(
                f"model provider config requires non-empty {role} (or model)"
            )
    if require_endpoint:
        missing = [
            key
            for key in ("base_url", "api_key", "model")
            if not isinstance(resolved.get(key), str)
            or not resolved[key].strip()
        ]
        if missing:
            raise RunnerConfigError(
                "model provider config missing required keys: "
                + ", ".join(missing)
            )
    return resolved


def _warn(warnings: list[str], message: str) -> None:
    if message not in warnings:
        warnings.append(message)


def _close_client(client) -> None:
    close = getattr(client, "close", None)
    if callable(close):
        try:
            close()
        except Exception:  # noqa: BLE001 - best-effort cleanup
            pass


class _OwnerLease:
    """Owner lease keeper with a background heartbeat thread."""

    def __init__(
        self,
        store: SVAFStore,
        job_id: str,
        owner_id: str,
        ttl_ms: int,
        warnings: list[str],
    ) -> None:
        self.store = store
        self.job_id = job_id
        self.owner_id = owner_id
        self.ttl_ms = max(1, int(ttl_ms))
        self.warnings = warnings
        self.lost = threading.Event()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def renew(self) -> bool:
        with self._lock:
            if self.lost.is_set():
                return False
            try:
                ok = bool(
                    self.store.scout_renew_owner(
                        self.job_id, self.owner_id, ttl_ms=self.ttl_ms
                    )
                )
            except Exception as exc:  # noqa: BLE001 - treat as lease loss
                _warn(
                    self.warnings,
                    f"owner lease renewal failed: {type(exc).__name__}: {exc}",
                )
                self.lost.set()
                return False
            if not ok:
                _warn(self.warnings, "owner lease lost: renewal failed")
                self.lost.set()
            return ok

    def start(self) -> None:
        interval = max(0.01, self.ttl_ms / 4000.0)

        def _heartbeat() -> None:
            while not self._stop.is_set():
                if not self.renew():
                    return
                if self._stop.wait(interval):
                    return

        self._thread = threading.Thread(
            target=_heartbeat, name="svaf-owner-heartbeat", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)


def _json_text(payload) -> str:
    return json.dumps(payload, ensure_ascii=False)


def _response_content(response) -> str:
    if isinstance(response, str):
        return response
    if isinstance(response, dict):
        content = response.get("content")
        return content if isinstance(content, str) else ""
    return ""


def _response_usage(response) -> dict:
    if isinstance(response, dict) and isinstance(response.get("usage"), dict):
        return response["usage"]
    return {}


def _usage_tokens(usage: dict) -> int:
    if not isinstance(usage, dict):
        return 0
    total = usage.get("total_tokens")
    if total is not None:
        try:
            return max(0, int(total))
        except (TypeError, ValueError):
            pass
    try:
        prompt = max(0, int(usage.get("prompt_tokens") or 0))
        completion = max(0, int(usage.get("completion_tokens") or 0))
    except (TypeError, ValueError):
        return 0
    return prompt + completion


def _estimate_cost(client, model_config: dict, usage: dict) -> float | None:
    estimator = getattr(client, "estimate_cost", None)
    if callable(estimator):
        try:
            cost = estimator(usage)
        except Exception:  # noqa: BLE001 - cost is best effort
            cost = None
        if cost is not None:
            try:
                return float(cost)
            except (TypeError, ValueError):
                pass
    price_in = model_config.get("price_in")
    price_out = model_config.get("price_out")
    if price_in is None or price_out is None:
        return None
    try:
        prompt = int(usage.get("prompt_tokens") or 0)
        completion = int(usage.get("completion_tokens") or 0)
        return (prompt * float(price_in) + completion * float(price_out)) / 1_000_000
    except (TypeError, ValueError):
        return None


def _image_part_from_item(item: dict) -> dict | None:
    path = item.get("path")
    if not path:
        return None
    try:
        data = Path(str(path)).read_bytes()
    except OSError:
        return None
    return image_part(data, str(item.get("mime") or "image/jpeg"))


def _audio_part_from_item(item: dict) -> dict | None:
    path = item.get("path")
    if not path:
        return None
    try:
        data = Path(str(path)).read_bytes()
    except OSError:
        return None
    return audio_part(data, "wav")


def _media_reply(payload: dict, media_parts: list[dict]):
    text = _json_text(payload)
    if not media_parts:
        return text
    return [{"type": "text", "text": text}, *media_parts]


def _public_items(items: list[dict], keys: tuple[str, ...]) -> list[dict]:
    result = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        result.append({key: item[key] for key in keys if key in item})
    return result


def _read_segment_usage(store: SVAFStore, job_id: str, segment_id: str) -> dict:
    try:
        job = store.scout_get_job(job_id)
    except StoreError:
        return {}
    segment = next(
        (seg for seg in job.get("segments") or []
         if seg.get("segment_id") == segment_id),
        None,
    )
    if segment is None:
        return {}
    return dict((segment.get("stats") or {}).get("usage") or {})


def _parse_pairs(raw, *, label: str) -> list[tuple[int, int]]:
    if not isinstance(raw, list):
        raise ProtocolError("invalid", f"{label} must be a list")
    parsed: list[tuple[int, int]] = []
    for span in raw:
        if not isinstance(span, (list, tuple)) or len(span) != 2:
            raise ProtocolError("invalid", f"invalid span: {span!r}")
        parsed.append((
            svaf_protocol.parse_ts(span[0]),
            svaf_protocol.parse_ts(span[1]),
        ))
    return parsed


def _parse_points(raw) -> list[int]:
    if not isinstance(raw, list):
        raise ProtocolError("invalid", "points must be a list")
    return [svaf_protocol.parse_ts(value) for value in raw]


# ── Scout segment loop ───────────────────────────────────────────────────────


def scout_segment_loop(
    index: str | Path,
    *,
    job_id: str,
    segment_id: str,
    run_id: int,
    model_config: dict,
    client,
    budget: dict,
    max_rounds: int | None = None,
    warnings: list | None = None,
    renew_lease=None,
) -> dict:
    """Drive one claimed runner segment to a recorded finish via JSON actions."""
    if warnings is None:
        warnings = []
    store = SVAFStore.open(Path(index))
    finish_result: dict | None = None
    final_reason: str | None = None
    rounds = 0

    def finish(status: str, summary: dict | None) -> dict:
        nonlocal final_reason
        if renew_lease is not None:
            try:
                lease_ok = bool(renew_lease())
            except Exception:  # noqa: BLE001 - treat as lease loss
                lease_ok = False
            if not lease_ok:
                raise RunnerError("owner lease lost before segment finish")
        result = svaf_scout.finish_segment(
            index, job_id, segment_id, status=status, summary=summary
        )
        final_reason = result.get("reason") or (
            summary.get("reason") if isinstance(summary, dict) else None
        )
        return result

    try:
        job = store.scout_get_job(job_id)
        segment = next(
            (seg for seg in job.get("segments") or []
             if seg.get("segment_id") == segment_id),
            None,
        )
        if segment is None:
            raise RunnerError(f"unknown scout segment: {segment_id}")
        a = int(segment["t_start_ms"])
        b = int(segment["t_end_ms"])
        layers = list(job.get("layers") or [])
        granularity = dict(job.get("granularity") or {})
        preset = job.get("preset") or "brief"
        job_budget = job.get("budget") or budget or _merge_budget(None)

        try:
            segment_map = map_index(
                index,
                run_id=run_id,
                focus=(a, b),
                token_budget=1500,
                preset=preset,
            )
        except BudgetExhausted as exc:
            finish_result = finish(
                "partial", {"reason": "budget_exhausted", "error": str(exc)}
            )
            return {
                "segment_id": segment_id,
                "status": finish_result.get("status"),
                "rounds": rounds,
                "coerced": bool(finish_result.get("coerced")),
                "reason": final_reason,
                "usage": _read_segment_usage(store, job_id, segment_id),
            }
        except ProtocolError as exc:
            warnings.append(f"segment {segment_id}: segment map failed: {exc}")
            segment_map = {"content": f"map unavailable: {exc}", "images": []}

        header = [
            f"segment: [{a}, {b}] (t_start_ms={a}, t_end_ms={b})",
            f"segment_id: {segment_id}",
            f"run_id: {run_id}",
            f"planned layers: {', '.join(layers)}",
            f"granularity: {_json_text(granularity)}",
            f"budget: {_json_text(job_budget)}",
            f"preset: {preset}",
            "Reply with one JSON action. Cite evidence_id values only from tool "
            "results. Record cover notes for every planned layer at the "
            "declared granularity; finish partial if unsure.",
            "",
            str(segment_map.get("content") or ""),
        ]
        user_parts: list[dict] = [{"type": "text", "text": "\n".join(header)}]
        for image in segment_map.get("images") or []:
            if not isinstance(image, dict):
                continue
            part = _image_part_from_item(image)
            if part is not None:
                user_parts.append(part)
        messages: list[dict] = [
            {"role": "system", "content": SCOUT_PROMPT},
            {"role": "user", "content": user_parts},
        ]

        invalid_streak = 0
        while True:
            if max_rounds is not None and rounds >= int(max_rounds):
                finish_result = finish("partial", {"reason": "max_rounds"})
                break
            if not store.scout_try_add_usage(
                job_id, {"rounds": 1}, segment_id=segment_id
            ):
                finish_result = finish("partial", {"reason": "budget_exhausted"})
                break
            rounds += 1

            try:
                response = client.chat(
                    messages, model=model_config["scout_model"]
                )
            except Exception as exc:  # noqa: BLE001 - never crash the job
                message = f"model call failed: {type(exc).__name__}: {exc}"
                warnings.append(f"segment {segment_id}: {message}")
                finish_result = finish(
                    "partial", {"reason": "model_error", "error": message}
                )
                break

            usage = _response_usage(response)
            tokens = _usage_tokens(usage)
            cost = _estimate_cost(client, model_config, usage)
            if not store.scout_try_add_usage(
                job_id,
                {"tokens": tokens, "cost_usd": float(cost or 0.0)},
                segment_id=segment_id,
            ):
                finish_result = finish("partial", {"reason": "budget_exhausted"})
                break

            content = _response_content(response)
            try:
                action = parse_json_content(content)
                if not isinstance(action, dict):
                    raise ModelError("model output JSON is not an object")
            except ModelError as exc:
                invalid_streak += 1
                messages.append({"role": "assistant", "content": content})
                messages.append({
                    "role": "user",
                    "content": _json_text({
                        "error": "invalid_json",
                        "message": "invalid JSON; reply ONLY with one JSON action "
                                   f"object ({exc})",
                    }),
                })
                if invalid_streak >= 2:
                    warnings.append(
                        f"segment {segment_id}: invalid model output after 2 "
                        f"attempts: {exc}"
                    )
                    finish_result = finish(
                        "partial", {"reason": "invalid_model_output"}
                    )
                    break
                continue
            invalid_streak = 0

            name = action.get("action")
            if name == "frames":
                try:
                    mode = (
                        action.get("mode")
                        if action.get("mode") is not None else "frames"
                    )
                    if mode not in ("frames", "sheet"):
                        raise ProtocolError(
                            "invalid", f"invalid frames mode: {mode!r}"
                        )
                    max_points = 24 if mode == "frames" else 64
                    raw_count = (
                        action.get("count")
                        if action.get("count") is not None else 1
                    )
                    if isinstance(raw_count, bool) or not isinstance(
                        raw_count, (int, str)
                    ):
                        raise ProtocolError(
                            "invalid", f"invalid count: {raw_count!r}"
                        )
                    try:
                        count = int(raw_count)
                    except (TypeError, ValueError):
                        raise ProtocolError(
                            "invalid", f"invalid count: {raw_count!r}"
                        ) from None
                    if count < 1 or count > max_points:
                        raise ProtocolError(
                            "invalid",
                            f"invalid count: {count} (must be 1..{max_points})",
                        )
                    raw_points = action.get("points")
                    if raw_points is not None:
                        if not isinstance(raw_points, list):
                            raise ProtocolError(
                                "invalid", "points must be a list"
                            )
                        if len(raw_points) > max_points:
                            raise ProtocolError(
                                "invalid",
                                f"too many points: {len(raw_points)} "
                                f"(max {max_points})",
                            )
                    raw_spans = action.get("spans")
                    if raw_spans is not None:
                        if not isinstance(raw_spans, list):
                            raise ProtocolError(
                                "invalid", "spans must be a list"
                            )
                        if len(raw_spans) > max_points:
                            raise ProtocolError(
                                "invalid",
                                f"too many spans: {len(raw_spans)} "
                                f"(max {max_points})",
                            )
                    requested = (len(raw_points) if raw_points else 0) + (
                        len(raw_spans) * count if raw_spans else 0
                    )
                    if requested > max_points:
                        raise ProtocolError(
                            "invalid",
                            f"frames request too large: {requested} timestamps "
                            f"(max {max_points}); lower count or split the request",
                        )
                    points = (
                        _parse_points(raw_points)
                        if raw_points is not None else None
                    )
                    spans = (
                        _parse_pairs(raw_spans, label="spans")
                        if raw_spans is not None else None
                    )
                    long_edge = (
                        action.get("long_edge")
                        if action.get("long_edge") is not None
                        else 1280
                    )
                    served = svaf_protocol.serve_frames(
                        index,
                        run_id=run_id,
                        points=points,
                        spans=spans,
                        mode=mode,
                        count=count,
                        long_edge=long_edge,
                    )
                except BudgetExhausted as exc:
                    messages.append({
                        "role": "user",
                        "content": _json_text({
                            "error": "budget_exhausted", "message": str(exc),
                        }),
                    })
                    continue
                except ProtocolError as exc:
                    messages.append({
                        "role": "user",
                        "content": _json_text({
                            "error": exc.code, "message": str(exc),
                        }),
                    })
                    continue
                raw_items = [
                    item for item in served.get("items") or []
                    if isinstance(item, dict)
                ]
                items = _public_items(
                    raw_items,
                    ("evidence_id", "kind", "t_start_ms", "t_end_ms",
                     "grain", "samples"),
                )
                media_parts = [
                    part for part in (
                        _image_part_from_item(item) for item in raw_items
                    ) if part is not None
                ]
                messages.append({
                    "role": "user",
                    "content": _media_reply({"items": items}, media_parts),
                })
                continue

            if name == "audio":
                if not model_config.get("supports_audio"):
                    messages.append({
                        "role": "user",
                        "content": _json_text({
                            "error": "audio_not_supported",
                            "message": "model config lacks audio input; use finish "
                                       "partial with gap or another accepted evidence",
                        }),
                    })
                    continue
                try:
                    spans = action.get("spans")
                    if spans is not None:
                        spans = _parse_pairs(spans, label="spans")
                    at = action.get("at")
                    if at is not None:
                        at = svaf_protocol.parse_ts(at)
                    served = svaf_protocol.serve_audio(
                        index,
                        run_id=run_id,
                        spans=spans,
                        at=at,
                        window_ms=(
                            action.get("window_ms")
                            if action.get("window_ms") is not None else 5000
                        ),
                        max_seconds=(
                            action.get("max_seconds")
                            if action.get("max_seconds") is not None else 30.0
                        ),
                    )
                except BudgetExhausted as exc:
                    messages.append({
                        "role": "user",
                        "content": _json_text({
                            "error": "budget_exhausted", "message": str(exc),
                        }),
                    })
                    continue
                except ProtocolError as exc:
                    messages.append({
                        "role": "user",
                        "content": _json_text({
                            "error": exc.code, "message": str(exc),
                        }),
                    })
                    continue
                raw_items = [
                    item for item in served.get("items") or []
                    if isinstance(item, dict)
                ]
                items = _public_items(
                    raw_items,
                    ("evidence_id", "kind", "t_start_ms", "t_end_ms",
                     "grain", "samples"),
                )
                media_parts = [
                    part for part in (
                        _audio_part_from_item(item) for item in raw_items
                    ) if part is not None
                ]
                messages.append({
                    "role": "user",
                    "content": _media_reply({"items": items}, media_parts),
                })
                continue

            if name == "search":
                try:
                    kwargs: dict = {}
                    if action.get("at") is not None:
                        kwargs["at"] = svaf_protocol.parse_ts(action["at"])
                    if action.get("top_k") is not None:
                        kwargs["top_k"] = action["top_k"]
                    result = svaf_protocol.search_index(
                        index, action.get("query"), **kwargs
                    )
                except ProtocolError as exc:
                    messages.append({
                        "role": "user",
                        "content": _json_text({
                            "error": exc.code, "message": str(exc),
                        }),
                    })
                    continue
                messages.append({"role": "user", "content": _json_text(result)})
                continue

            if name == "record":
                try:
                    result = svaf_protocol.record_observations(
                        index,
                        run_id=run_id,
                        observations=action.get("observations"),
                    )
                except ProtocolError as exc:
                    messages.append({
                        "role": "user",
                        "content": _json_text({
                            "error": exc.code, "message": str(exc),
                        }),
                    })
                    continue
                messages.append({"role": "user", "content": _json_text(result)})
                continue

            if name == "finish":
                status = action.get("status") or "partial"
                summary = action.get("summary")
                try:
                    finish_result = finish(status, summary)
                except ProtocolError as exc:
                    messages.append({
                        "role": "user",
                        "content": _json_text({
                            "error": exc.code, "message": str(exc),
                        }),
                    })
                    continue
                break

            messages.append({
                "role": "user",
                "content": _json_text({
                    "error": "invalid_action",
                    "message": f"unknown action: {name!r}",
                }),
            })

        if finish_result is None:
            finish_result = finish("partial", {"reason": "max_rounds"})

        usage = _read_segment_usage(store, job_id, segment_id)
        return {
            "segment_id": segment_id,
            "status": finish_result.get("status"),
            "rounds": rounds,
            "coerced": bool(finish_result.get("coerced")),
            "reason": final_reason,
            "usage": usage,
        }
    finally:
        store.close()


# ── Scout job orchestration ──────────────────────────────────────────────────


def _progress_counts(segments: list[dict]) -> dict:
    progress = {"queued": 0, "claimed": 0, "done": 0, "partial": 0, "failed": 0}
    for seg in segments:
        state = seg.get("status")
        if state in progress:
            progress[state] += 1
    return progress


def run_scout_job(
    index: str | Path,
    job_id: str,
    *,
    model_config: dict | None = None,
    client=None,
    workers: int = 1,
    lease_ms: int = 120_000,
    owner_ttl_ms: int = 60_000,
) -> dict:
    """Run all claimable segments of a runner-mode scout job with an owner lease.

    Workers claim segments lazily (one at a time, when free), a background
    heartbeat renews the owner lease while model calls run, and the owner lease
    is renewed again before every segment finish and before job finalization.
    If the lease is lost, claiming/finalization stops and warnings are returned.
    """
    resolved = _resolve_model_config(model_config, require_endpoint=client is None)
    owns_client = client is None
    if owns_client:
        client = ModelClient(resolved)
    store = SVAFStore.open(Path(index))
    warnings: list[str] = []
    lease: _OwnerLease | None = None
    try:
        job = store.scout_get_job(job_id)
        if job.get("mode") != "runner":
            raise RunnerError("not a runner job")
        owner = f"runner-{uuid.uuid4().hex[:8]}"
        ttl_ms = max(1, int(owner_ttl_ms))
        if not store.scout_acquire_owner(job_id, owner, ttl_ms=ttl_ms):
            raise RunnerError("job owned by another runner")
        lease = _OwnerLease(store, job_id, owner, ttl_ms, warnings)
        lease.start()
        try:
            pool_size = max(1, int(workers))
            job_budget = job.get("budget") or _merge_budget(None)

            def worker_loop(slot_index: int) -> list[dict]:
                worker_id = f"{owner}:{slot_index}"
                completed: list[dict] = []
                while not lease.lost.is_set():
                    if not lease.renew():
                        break
                    try:
                        claim = store.scout_claim_segment(
                            job_id,
                            worker_id=worker_id,
                            mode="runner",
                            lease_ms=lease_ms,
                            perceiver=resolved["scout_model"],
                            skill_version="svaf-runner-1",
                        )
                    except Exception as exc:  # noqa: BLE001
                        _warn(
                            warnings,
                            f"worker {slot_index}: claim failed: "
                            f"{type(exc).__name__}: {exc}",
                        )
                        break
                    if claim is None:
                        break
                    segment = claim["segment"]
                    seg_id = segment["segment_id"]
                    seg_run_id = claim["run_id"]
                    seg_budget = claim.get("budget") or job_budget
                    try:
                        result = scout_segment_loop(
                            index,
                            job_id=job_id,
                            segment_id=seg_id,
                            run_id=seg_run_id,
                            model_config=resolved,
                            client=client,
                            budget=seg_budget,
                            warnings=warnings,
                            renew_lease=lease.renew,
                        )
                        completed.append(result)
                    except Exception as exc:  # noqa: BLE001 - isolate failures
                        message = f"{type(exc).__name__}: {exc}"
                        if lease.lost.is_set():
                            _warn(
                                warnings,
                                f"segment {seg_id}: owner lease lost; "
                                f"segment not finished ({message})",
                            )
                            completed.append({
                                "segment_id": seg_id,
                                "status": "lease_lost",
                                "error": message,
                            })
                            break
                        _warn(warnings, f"segment {seg_id} failed: {message}")
                        if lease.renew():
                            try:
                                svaf_scout.finish_segment(
                                    index,
                                    job_id,
                                    seg_id,
                                    status="failed",
                                    summary={"reason": f"error: {message}"},
                                )
                            except Exception:  # noqa: BLE001
                                pass
                        completed.append({
                            "segment_id": seg_id,
                            "status": "failed",
                            "error": message,
                        })
                return completed

            with ThreadPoolExecutor(max_workers=pool_size) as pool:
                futures = [
                    pool.submit(worker_loop, slot)
                    for slot in range(pool_size)
                ]
                for future in futures:
                    try:
                        future.result()
                    except Exception as exc:  # noqa: BLE001
                        _warn(
                            warnings,
                            f"worker failed: {type(exc).__name__}: {exc}",
                        )
            lease.stop()

            fresh = store.scout_get_job(job_id)
            segments = fresh.get("segments") or []
            progress = _progress_counts(segments)
            all_done = bool(segments) and all(
                seg.get("status") == "done" for seg in segments
            )
            computed_status = "done" if all_done else "partial"
            lease_ok = not lease.lost.is_set() and lease.renew()
            if lease_ok:
                if not fresh.get("finished_at") or fresh.get("status") != computed_status:
                    store.scout_update_job(
                        job_id, status=computed_status, finished=True
                    )
                    fresh = store.scout_get_job(job_id)
                status = computed_status
            else:
                _warn(
                    warnings,
                    "owner lease lost; skipped job finalization",
                )
                status = fresh.get("status") or computed_status
            return {
                "job_id": job_id,
                "status": status,
                "progress": progress,
                "usage": dict((fresh.get("stats") or {}).get("usage") or {}),
                "warnings": list(warnings),
            }
        finally:
            if lease is not None:
                lease.stop()
            try:
                store.scout_release_owner(job_id, owner)
            except Exception:  # noqa: BLE001 - best-effort cleanup
                pass
    finally:
        store.close()
        if owns_client:
            _close_client(client)


# ── Read / answer ────────────────────────────────────────────────────────────


def _append_scout_warnings(
    index: str | Path, job_id: str, warnings: list[str]
) -> None:
    try:
        status = svaf_scout.job_status(str(index), job_id)
    except Exception:  # noqa: BLE001 - status is diagnostic
        return
    for segment in status.get("segments") or []:
        state = segment.get("status")
        if state not in ("partial", "failed"):
            continue
        reason = (segment.get("stats") or {}).get("reason")
        if reason == "invalid_model_output":
            _warn(
                warnings,
                f"scout segment {segment.get('segment_id')}: invalid model output",
            )
        elif reason:
            _warn(
                warnings,
                f"scout segment {segment.get('segment_id')} ended {state}: {reason}",
            )
        else:
            _warn(
                warnings,
                f"scout segment {segment.get('segment_id')} ended {state}",
            )


def _served_row(store: SVAFStore, evidence_id) -> dict | None:
    if not isinstance(evidence_id, str) or not evidence_id:
        return None
    with store._lock:
        row = store._conn.execute(
            """
            SELECT id, kind, layer, t_start_ms, t_end_ms
            FROM served_evidence
            WHERE id = ? AND media_id = ?
            """,
            (evidence_id, store.media_id),
        ).fetchone()
    return dict(row) if row is not None else None


def _validate_claim(
    store: SVAFStore,
    raw,
    *,
    ordinal: int,
    duration: int,
    warnings: list[str],
) -> dict | None:
    def drop(message: str) -> None:
        warnings.append(f"claim {ordinal} dropped: {message}")
        return None

    if not isinstance(raw, dict):
        return drop("not an object")
    text = raw.get("text")
    if not isinstance(text, str) or not text.strip():
        return drop("empty text")
    start = raw.get("t_start_ms")
    end = raw.get("t_end_ms")
    if (
        isinstance(start, bool) or not isinstance(start, int)
        or isinstance(end, bool) or not isinstance(end, int)
    ):
        return drop("t_start_ms and t_end_ms must be integers")
    if start < 0 or end < start or end > duration:
        return drop(f"time range [{start}, {end}] outside [0, {duration}]")

    raw_obs_ids = raw.get("observation_ids")
    if raw_obs_ids is None:
        raw_obs_ids = []
    if not isinstance(raw_obs_ids, list):
        return drop("observation_ids must be a list")
    obs_ids: list[int] = []
    for value in raw_obs_ids:
        if isinstance(value, bool):
            return drop(f"invalid observation_id {value!r}")
        if isinstance(value, int):
            oid = value
        elif isinstance(value, str) and value.strip().isdigit():
            oid = int(value.strip())
        else:
            return drop(f"invalid observation_id {value!r}")
        obs = store.observation(oid)
        if obs is None or obs.get("status") != "active":
            return drop(f"unknown observation_id {oid}")
        if oid not in obs_ids:
            obs_ids.append(oid)

    raw_evidence = raw.get("evidence_ids")
    if raw_evidence is None:
        raw_evidence = []
    if not isinstance(raw_evidence, list):
        return drop("evidence_ids must be a list")
    evidence_ids: list[str] = []

    def add_evidence(evidence_id) -> None:
        if (
            isinstance(evidence_id, str)
            and evidence_id not in evidence_ids
            and _served_row(store, evidence_id) is not None
        ):
            evidence_ids.append(evidence_id)

    for evidence_id in raw_evidence:
        add_evidence(evidence_id)
    for oid in obs_ids:
        for ref in store.evidence_for(oid):
            add_evidence(ref.get("id"))
    if not evidence_ids:
        return drop("no valid served evidence_ids")
    return {
        "text": text.strip(),
        "t_start_ms": start,
        "t_end_ms": end,
        "observation_ids": obs_ids,
        "evidence_ids": evidence_ids,
    }


def read_video(
    source: str | Path,
    *,
    question: str | None = None,
    output_dir: str | Path | None = None,
    preset: str = "brief",
    scout: bool = True,
    budget: dict | None = None,
    model_config: dict | None = None,
    client=None,
    workers: int = 1,
    owner_ttl_ms: int = 60_000,
) -> dict:
    """Scout a video with the configured model, answer the question, persist claims."""
    resolved = _resolve_model_config(model_config, require_endpoint=client is None)
    owns_client = client is None
    if owns_client:
        client = ModelClient(resolved)
    warnings: list[str] = []
    try:
        opened = svaf_protocol.open_source(
            source,
            output_dir=output_dir,
            perceiver=resolved["answer_model"],
            skill_version="svaf-runner-1",
        )
        index = opened["index"]
        answer_run = int(opened["run_id"])
        job_id: str | None = None

        if scout:
            merged = _merge_budget(budget)
            job = svaf_scout.start_job(
                index, mode="runner", preset=preset, budget=merged
            )
            job_id = job["job_id"]
            try:
                scout_result = run_scout_job(
                    index,
                    job_id,
                    model_config=resolved,
                    client=client,
                    workers=workers,
                    owner_ttl_ms=owner_ttl_ms,
                )
                for message in scout_result.get("warnings") or []:
                    _warn(warnings, str(message))
            except Exception as exc:  # noqa: BLE001 - answer with gaps instead
                warnings.append(
                    f"scout job failed: {type(exc).__name__}: {exc}"
                )
            _append_scout_warnings(index, job_id, warnings)

        try:
            answer_map = map_index(
                index,
                run_id=answer_run,
                question=question,
                token_budget=3000,
                preset="brief",
            )
        except Exception as exc:  # noqa: BLE001 - answer from partial context
            warnings.append(
                f"answer map failed: {type(exc).__name__}: {exc}"
            )
            answer_map = {"content": "", "images": []}

        question_text = (question or "").strip() or "Summarize the video."
        answer_input = (
            f"question: {question_text}\n\n"
            f"{answer_map.get('content') or ''}\n\n"
            "Reply ONLY with a JSON object: {\"answer\": str, \"claims\": "
            "[{\"text\": str, \"t_start_ms\": int, \"t_end_ms\": int, "
            "\"observation_ids\": [int], \"evidence_ids\": [str]}], "
            "\"not_covered\": [str]}"
        )
        answer_parts: list[dict] = [{"type": "text", "text": answer_input}]
        for image in answer_map.get("images") or []:
            if not isinstance(image, dict):
                continue
            part = _image_part_from_item(image)
            if part is not None:
                answer_parts.append(part)
        messages: list[dict] = [
            {"role": "system", "content": ANSWER_PROMPT},
            {"role": "user", "content": answer_parts},
        ]

        answer_tokens = 0
        answer_cost: float | None = None
        had_error = False
        parsed = None

        def record_answer_usage(response) -> None:
            nonlocal answer_tokens, answer_cost
            usage = _response_usage(response)
            answer_tokens += _usage_tokens(usage)
            cost = _estimate_cost(client, resolved, usage)
            if cost is not None:
                answer_cost = (answer_cost or 0.0) + float(cost)

        try:
            response = client.chat(messages, model=resolved["answer_model"])
        except Exception as exc:  # noqa: BLE001 - no crash on model errors
            warnings.append(
                f"answer model call failed: {type(exc).__name__}: {exc}"
            )
            had_error = True
            response = None
        if response is not None:
            record_answer_usage(response)
            content = _response_content(response)
            try:
                parsed = parse_json_content(content)
                if not isinstance(parsed, dict):
                    raise ModelError("model output JSON is not an object")
            except ModelError as exc:
                warnings.append(f"answer invalid model output: {exc}")
                messages.append({"role": "assistant", "content": content})
                messages.append({
                    "role": "user",
                    "content": "invalid JSON; reply ONLY with the answer JSON object",
                })
                try:
                    retry = client.chat(
                        messages, model=resolved["answer_model"]
                    )
                except Exception as exc2:  # noqa: BLE001
                    warnings.append(
                        f"answer model retry failed: "
                        f"{type(exc2).__name__}: {exc2}"
                    )
                    had_error = True
                    retry = None
                if retry is not None:
                    record_answer_usage(retry)
                    try:
                        parsed = parse_json_content(_response_content(retry))
                        if not isinstance(parsed, dict):
                            raise ModelError(
                                "model output JSON is not an object"
                            )
                    except ModelError as exc2:
                        warnings.append(
                            f"answer invalid model output after retry: {exc2}"
                        )
                        parsed = None
                if parsed is None:
                    had_error = True

        answer_text = ""
        raw_claims: list = []
        if isinstance(parsed, dict):
            raw_answer = parsed.get("answer")
            if isinstance(raw_answer, str):
                answer_text = raw_answer.strip()
            maybe_claims = parsed.get("claims")
            if maybe_claims is None:
                raw_claims = []
            elif isinstance(maybe_claims, list):
                raw_claims = maybe_claims
            else:
                warnings.append("answer claims field is not a list; ignoring claims")

        claims_out: list[dict] = []
        citations: list[dict] = []
        coverage: dict = {}
        store = SVAFStore.open(Path(index))
        try:
            duration = int(
                (store.media or {}).get("duration_ms")
                or opened.get("duration_ms")
                or 0
            )
            seen_evidence: set[str] = set()
            for ordinal, raw_claim in enumerate(raw_claims, start=1):
                clean = _validate_claim(
                    store,
                    raw_claim,
                    ordinal=ordinal,
                    duration=duration,
                    warnings=warnings,
                )
                if clean is None:
                    continue
                start = clean["t_start_ms"]
                end = clean["t_end_ms"]
                try:
                    observation_id = store.add_observation(
                        None,
                        media_id=store.media_id,
                        run_id=answer_run,
                        raw_t_start_ms=start,
                        raw_t_end_ms=end,
                        modality="claim",
                        kind="answer_claim",
                        payload={
                            "text": clean["text"],
                            "observation_ids": clean["observation_ids"],
                            "evidence_ids": clean["evidence_ids"],
                            "question": question,
                        },
                        confidence=0.6,
                        confidence_kind="model_score",
                        extractor="perceiver",
                        extractor_version="1",
                        model=resolved["answer_model"],
                        time_precision="point" if start == end else "range",
                        evidence_ids=clean["evidence_ids"],
                    )
                except StoreError as exc:
                    warnings.append(
                        f"claim {ordinal} dropped: store error: {exc}"
                    )
                    continue
                claims_out.append({
                    "observation_id": int(observation_id),
                    "text": clean["text"],
                    "t_start_ms": start,
                    "t_end_ms": end,
                    "evidence_ids": list(clean["evidence_ids"]),
                })
                for evidence_id in clean["evidence_ids"]:
                    if evidence_id in seen_evidence:
                        continue
                    seen_evidence.add(evidence_id)
                    row = _served_row(store, evidence_id)
                    if row is not None:
                        citations.append({
                            "evidence_id": evidence_id,
                            "kind": row.get("kind"),
                            "t_start_ms": int(row["t_start_ms"]),
                            "t_end_ms": int(row["t_end_ms"]),
                        })
            coverage = coverage_view(store)
        finally:
            store.close()
        gaps = {
            layer: [list(gap) for gap in (entry or {}).get("gaps") or []]
            for layer, entry in coverage.items()
        }

        scout_usage: dict = {}
        if job_id:
            try:
                scout_usage = dict(
                    (
                        svaf_scout.job_status(index, job_id)["job"].get("stats")
                        or {}
                    ).get("usage")
                    or {}
                )
            except Exception as exc:  # noqa: BLE001 - diagnostic only
                warnings.append(f"scout job status unavailable: {exc}")

        status = "answered" if answer_text and not had_error else "partial"
        return {
            "status": status,
            "answer": answer_text,
            "claims": claims_out,
            "citations": citations,
            "coverage": coverage,
            "gaps": gaps,
            "index": str(index),
            "svaf_path": str(opened.get("svaf_path") or index),
            "answer_run_id": answer_run,
            "job_id": job_id,
            "models": {
                "scout": resolved["scout_model"] if scout else None,
                "answer": resolved["answer_model"],
            },
            "usage": {
                "scout": scout_usage,
                "answer": {
                    "tokens": answer_tokens,
                    "cost_usd": answer_cost,
                },
            },
            "warnings": warnings,
        }
    finally:
        if owns_client:
            _close_client(client)


# ── HTTP /v1 surface ─────────────────────────────────────────────────────────

_RUNNER_JOBS: dict[str, dict] = {}


def _v1_error(status_code: int, message: str) -> JSONResponse:
    return JSONResponse(
        {"status": "error", "error": message}, status_code=status_code
    )


async def _v1_json_object(
    request: Request,
) -> tuple[dict | None, JSONResponse | None]:
    try:
        raw = await request.body()
        payload = json.loads(raw.decode("utf-8")) if raw else None
    except (UnicodeDecodeError, ValueError):
        return None, _v1_error(400, "invalid JSON body")
    if not isinstance(payload, dict):
        return None, _v1_error(400, "JSON body must be an object")
    return payload, None


def _v1_exception_response(exc: Exception) -> JSONResponse:
    if isinstance(exc, RunnerConfigError):
        message = str(exc)
        if "provider" in message:
            message = MODEL_NOT_CONFIGURED_MESSAGE
        return _v1_error(400, message)
    if isinstance(exc, ProtocolError):
        return _v1_error(400, str(exc))
    if isinstance(exc, ModelError):
        return _v1_error(502, str(exc))
    if isinstance(exc, RunnerError):
        return _v1_error(400, str(exc))
    return _v1_error(500, f"{type(exc).__name__}: {exc}")


def _v1_parse_layers(value) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return value
    raise ProtocolError(
        "invalid", "layers must be a list of strings or a comma-separated string"
    )


async def _v1_read(request: Request) -> JSONResponse:
    body, error = await _v1_json_object(request)
    if error is not None:
        return error
    source = body.get("source")
    if not isinstance(source, str) or not source.strip():
        return _v1_error(400, "source is required (non-empty string)")
    question = body.get("question")
    if question is not None and not isinstance(question, str):
        return _v1_error(400, "question must be a string")
    output_dir = body.get("output_dir")
    if output_dir is not None and not isinstance(output_dir, str):
        return _v1_error(400, "output_dir must be a string")
    preset = body.get("preset") or "brief"
    if preset not in ("brief", "rich"):
        return _v1_error(400, "preset must be 'brief' or 'rich'")
    scout = body.get("scout", True)
    if not isinstance(scout, bool):
        return _v1_error(400, "scout must be a boolean")
    budget = body.get("budget")
    if budget is not None and not isinstance(budget, dict):
        return _v1_error(400, "budget must be an object")
    try:
        result = await asyncio.to_thread(
            read_video,
            source,
            question=question,
            output_dir=output_dir,
            preset=preset,
            scout=scout,
            budget=budget,
        )
    except Exception as exc:  # noqa: BLE001 - always answer with JSON errors
        return _v1_exception_response(exc)
    return JSONResponse(result)


def _run_runner_job(index: str, job_id: str, workers: int) -> None:
    entry = _RUNNER_JOBS.get(job_id)
    if entry is None:
        return
    try:
        entry["result"] = run_scout_job(index, job_id, workers=workers)
    except Exception as exc:  # noqa: BLE001 - surfaced by GET /v1/jobs
        entry["error"] = f"{type(exc).__name__}: {exc}"


async def _v1_scout(request: Request) -> JSONResponse:
    body, error = await _v1_json_object(request)
    if error is not None:
        return error
    source = body.get("source")
    index = body.get("index")
    if source is not None and (
        not isinstance(source, str) or not source.strip()
    ):
        return _v1_error(400, "source must be a non-empty string")
    if index is not None and (
        not isinstance(index, str) or not index.strip()
    ):
        return _v1_error(400, "index must be a non-empty string")
    if not source and not index:
        return _v1_error(400, "source or index is required")
    output_dir = body.get("output_dir")
    if output_dir is not None and not isinstance(output_dir, str):
        return _v1_error(400, "output_dir must be a string")
    preset = body.get("preset") or "brief"
    if preset not in ("brief", "rich"):
        return _v1_error(400, "preset must be 'brief' or 'rich'")
    budget = body.get("budget")
    if budget is not None and not isinstance(budget, dict):
        return _v1_error(400, "budget must be an object")
    workers = body.get("workers", 1)
    if workers is None:
        workers = 1
    if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
        return _v1_error(400, "workers must be a positive integer")
    try:
        layers = _v1_parse_layers(body.get("layers"))
    except ProtocolError as exc:
        return _v1_error(400, str(exc))
    if provider_config() is None:
        return _v1_error(400, MODEL_NOT_CONFIGURED_MESSAGE)
    try:
        if index:
            index_path = Path(index)
            if index_path.suffix != ".svaf" or not index_path.is_file():
                return _v1_error(400, f"index not found: {index}")
            resolved_index = str(index_path)
        else:
            opened = await asyncio.to_thread(
                svaf_protocol.open_source,
                source,
                output_dir=output_dir,
                perceiver="runner-scout",
                skill_version="svaf-runner-1",
            )
            resolved_index = str(opened["index"])
        job = svaf_scout.start_job(
            resolved_index,
            mode="runner",
            preset=preset,
            layers=layers,
            budget=budget,
        )
    except Exception as exc:  # noqa: BLE001 - always answer with JSON errors
        return _v1_exception_response(exc)
    job_id = job["job_id"]
    entry = {
        "job_id": job_id,
        "index": resolved_index,
        "thread": None,
        "result": None,
        "error": None,
    }
    thread = threading.Thread(
        target=_run_runner_job,
        args=(resolved_index, job_id, workers),
        name=f"svaf-runner-{job_id}",
        daemon=True,
    )
    entry["thread"] = thread
    _RUNNER_JOBS[job_id] = entry
    thread.start()
    return JSONResponse(
        {"job_id": job_id, "index": resolved_index, "status": "running"},
        status_code=202,
    )


async def _v1_job(request: Request) -> JSONResponse:
    job_id = request.path_params.get("job_id") or ""
    index = request.query_params.get("index")
    entry = _RUNNER_JOBS.get(job_id)
    if not index:
        if entry is None or not entry.get("index"):
            return _v1_error(400, "index query parameter is required")
        index = entry["index"]
    if not Path(index).is_file():
        return _v1_error(400, f"index not found: {index}")
    try:
        status = await asyncio.to_thread(
            svaf_scout.job_status, index, job_id
        )
    except ProtocolError as exc:
        if exc.code == "not_found":
            return _v1_error(404, str(exc))
        return _v1_error(400, str(exc))
    except Exception as exc:  # noqa: BLE001 - always answer with JSON errors
        return _v1_exception_response(exc)
    if entry is not None:
        thread = entry.get("thread")
        result = entry.get("result")
        status["runner"] = {
            "alive": bool(thread.is_alive()) if thread is not None else False,
            "error": entry.get("error"),
            "result_status": (
                result.get("status") if isinstance(result, dict) else None
            ),
        }
    return JSONResponse(status)


def build_v1_routes() -> list[Route]:
    """Return the System B HTTP routes (mounted beside ``/mcp``)."""
    return [
        Route("/v1/read", _v1_read, methods=["POST"]),
        Route("/v1/scout", _v1_scout, methods=["POST"]),
        Route("/v1/jobs/{job_id}", _v1_job, methods=["GET"]),
    ]
