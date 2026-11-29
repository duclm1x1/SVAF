"""
SVAF Reader — AI Query Interface
Load a .svaf.json file and query it efficiently.
Designed for AI consumption: minimal tokens, structured access.
"""

import json
import bisect
from pathlib import Path
from typing import Optional


class SVAFReader:
    def __init__(self, path: str):
        self.path = Path(path)
        self._doc: dict = {}
        self._events: list[dict] = []
        self._index_times: list[int] = []
        self.load(path)

    def load(self, path: str):
        self._doc = json.loads(Path(path).read_text(encoding="utf-8"))
        self._events = self._doc.get("events", [])
        self._index_times = [e["t_start"] for e in self._events]

    # ── Metadata ──────────────────────────────────────────────────────────────

    @property
    def duration_ms(self) -> int:
        return self._doc["source"].get("duration_ms", 0)

    @property
    def duration_str(self) -> str:
        s = self.duration_ms // 1000
        return f"{s//3600:02d}:{(s%3600)//60:02d}:{s%60:02d}"

    @property
    def token_count(self) -> int:
        return len(json.dumps(self._doc, ensure_ascii=False)) // 4

    @property
    def manifest(self) -> dict:
        return self._doc.get("manifest", {})

    # ── Seek ─────────────────────────────────────────────────────────────────

    def seek(self, t_ms: int) -> Optional[dict]:
        """Return the event active at timestamp t_ms."""
        if not self._events:
            return None
        i = bisect.bisect_right(self._index_times, t_ms) - 1
        i = max(0, min(i, len(self._events) - 1))
        return self._events[i]

    def scene_at(self, t_ms: int) -> Optional[dict]:
        """Return nearest scene-type event to t_ms."""
        scenes = [e for e in self._events if e.get("type") == "scene"]
        if not scenes:
            return self.seek(t_ms)
        nearest = min(scenes, key=lambda e: abs(e["t_start"] - t_ms))
        return nearest

    # ── Search ────────────────────────────────────────────────────────────────

    def search(self, tag: str) -> list[dict]:
        """Find all events whose visual tags contain the given tag."""
        tag_lower = tag.lower()
        return [
            e for e in self._events
            if e.get("visual") and
            any(tag_lower in t.lower() for t in e["visual"].get("tags", []))
        ]

    def search_transcript(self, keyword: str) -> list[dict]:
        """Find all events whose audio transcript contains keyword."""
        kw = keyword.lower()
        return [
            e for e in self._events
            if e.get("audio") and kw in e["audio"].get("transcript", "").lower()
        ]

    def search_text(self, keyword: str) -> list[dict]:
        """Find all events whose on-screen OCR/vision text contains keyword."""
        kw = keyword.lower()
        matches = []
        for event in self._events:
            text = (event.get("text") or {}).get("onscreen", "").lower()
            visual_text = (event.get("visual") or {}).get("onscreen_text", []) or []
            if kw in text or any(kw in item.lower() for item in visual_text):
                matches.append(event)
        return matches

    def scenes(self) -> list[dict]:
        """Return all scene-type events."""
        return [e for e in self._events if e.get("type") == "scene"]

    # ── Summary ───────────────────────────────────────────────────────────────

    def summarize(self) -> str:
        """Compact summary of full video content. Under 2k tokens."""
        src = self._doc.get("source", {})
        mf = self._doc.get("manifest", {})
        lines = [
            f"Video: {src.get('input', '?')}",
            f"Duration: {self.duration_str} | Format: {src.get('format', '?')} | "
            f"Language: {mf.get('language_detected', '?')}",
            f"Events: {mf.get('total_events', 0)} "
            f"(scenes: {mf.get('scenes', 0)}, deltas: {mf.get('deltas', 0)})",
            "",
            "=== Scene Summary ===",
        ]
        for evt in self._events:
            if evt.get("type") != "scene":
                continue
            t_str = _ms_to_str(evt["t_start"])
            visual = evt.get("visual", {})
            audio = evt.get("audio", {})
            text = evt.get("text", {})
            desc = visual.get("description", "") or "[no visual description]"
            transcript = audio.get("transcript", "") if audio else ""
            onscreen = text.get("onscreen", "") if text else ""
            tags = ", ".join(visual.get("tags", [])) if visual else ""
            line = f"[{t_str}] {desc}"
            if tags:
                line += f" | tags: {tags}"
            if onscreen:
                line += f'\n         text: "{onscreen[:160]}"'
            if transcript:
                line += f'\n         audio: "{transcript[:120]}"'
            lines.append(line)

        return "\n".join(lines)

    def to_prompt(self) -> str:
        """Format SVAF as AI-ready text block for inclusion in prompts."""
        src = self._doc.get("source", {})
        mf = self._doc.get("manifest", {})
        lines = [
            "<video_content>",
            f"  source: {src.get('input', '?')}",
            f"  duration: {self.duration_str}",
            f"  language: {mf.get('language_detected', '?')}",
            "  events:",
        ]
        for evt in self._events:
            t_str = _ms_to_str(evt["t_start"])
            visual = evt.get("visual", {})
            audio = evt.get("audio", {})
            text = evt.get("text", {})
            desc = visual.get("description", "") if visual else ""
            transcript = audio.get("transcript", "") if audio else ""
            onscreen = text.get("onscreen", "") if text else ""
            tags = visual.get("tags", []) if visual else []
            entry = f"    [{t_str}] type={evt['type']}"
            if desc:
                entry += f" | {desc}"
            if tags:
                entry += f" | tags: {', '.join(tags)}"
            if onscreen:
                entry += f' | text: "{onscreen[:180]}"'
            if transcript:
                entry += f' | audio: "{transcript[:150]}"'
            lines.append(entry)
        lines.append("</video_content>")
        return "\n".join(lines)

    def __repr__(self) -> str:
        return (
            f"SVAFReader({self.path.name}, duration={self.duration_str}, "
            f"events={len(self._events)}, ~{self.token_count:,} tokens)"
        )


def _ms_to_str(ms: int) -> str:
    s = ms // 1000
    return f"{s//3600:02d}:{(s%3600)//60:02d}:{s%60:02d}"


# ── CLI usage ─────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("Usage: python svaf_reader.py <path.svaf.json> [command]")
        print("Commands: summary (default) | prompt | token_count | scenes")
        sys.exit(1)

    path = sys.argv[1]
    cmd = sys.argv[2] if len(sys.argv) > 2 else "summary"

    r = SVAFReader(path)
    print(f"Loaded: {r}")

    if cmd == "summary":
        print(r.summarize())
    elif cmd == "prompt":
        print(r.to_prompt())
    elif cmd == "token_count":
        print(f"Token estimate: ~{r.token_count:,}")
    elif cmd == "scenes":
        for s in r.scenes():
            t = _ms_to_str(s["t_start"])
            desc = (s.get("visual") or {}).get("description", "")
            print(f"[{t}] {desc}")
