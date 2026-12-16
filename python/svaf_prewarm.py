"""Warm the optional neural vector model in the background."""

from __future__ import annotations

import threading
import time


def prewarm() -> dict:
    started = time.perf_counter()
    from svaf_vector import active_provider, _load_model

    provider = active_provider()
    loaded = False
    if provider == "st":
        _load_model()
        loaded = True
    return {
        "provider": provider,
        "loaded": loaded,
        "seconds": round(time.perf_counter() - started, 3),
    }


def start_prewarm() -> threading.Thread:
    thread = threading.Thread(
        target=prewarm, name="svaf-prewarm", daemon=True
    )
    thread.start()
    return thread
