"""Lightweight Vietnamese query expansion for English video indexes.

This is not a translation model. It maps common Vietnamese question terms to
English retrieval terms and keeps Latin entities from the original question
("Orion", "Lombank", ...). For production multilingual retrieval, point
`SVAF_VECTOR_MODEL` at a multilingual embedding model.
"""

from __future__ import annotations

import re

_VI_CHARS = set("ăâđêôơưàảãáạằẳẵắặầẩẫấậèẻẽéẹềểễếệìỉĩíịòỏõóọồổỗốộờởỡớợùủũúụừửữứựỳỷỹýỵ")
_VI_WORDS = {"không", "gì", "của", "nào", "đang", "có", "là", "thế", "mấy"}

_GLOSSARY = (
    ("ba phần", "three parts"),
    ("mấy phần", "parts"),
    ("ngân hàng", "bank"),
    ("bị cướp", "rob bank"),
    ("cướp", "rob bank"),
    ("cảnh sát", "police"),
    ("tiếng súng", "gunshot gunfire"),
    ("súng", "gun"),
    ("âm nhạc", "music"),
    ("âm thanh", "sound"),
    ("đang phát", "playing"),
    ("tên lửa", "rocket"),
    ("phi hành gia", "astronaut"),
    ("mặt trăng", "moon"),
    ("vũ trụ", "space"),
    ("tàu vũ trụ", "spacecraft"),
    ("hạ cánh", "landing"),
    ("phóng", "launch"),
    ("cửa hàng", "store"),
    ("xe tải", "truck"),
    ("hầm", "vault"),
    ("con tin", "hostage"),
    ("báo động", "alarm"),
    ("văn bản", "text"),
    ("trên màn hình", "on screen"),
    ("lời nói", "speech"),
)


def is_vietnamese(text: str) -> bool:
    lowered = text.casefold()
    return any(ch in _VI_CHARS for ch in lowered) or any(
        word in lowered.split() for word in _VI_WORDS
    )


def expand_question(text: str) -> str:
    """Return English retrieval terms for a Vietnamese question."""
    if not is_vietnamese(text):
        return text
    lowered = text.casefold()
    mapped = []
    remaining = text
    for phrase, english in _GLOSSARY:
        if phrase in lowered:
            mapped.append(english)
            remaining = re.sub(
                re.escape(phrase), " ", remaining, flags=re.IGNORECASE
            )
    latin = []
    for token in remaining.split():
        clean = token.strip("?!.,;:()[]\"'")
        if (
            re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]+", clean)
            and (clean[0].isupper() or any(ch.isdigit() for ch in clean))
        ):
            latin.append(clean)
    words = latin + [part for item in mapped for part in item.split()]
    seen = set()
    unique = []
    for word in words:
        key = word.casefold()
        if key in seen:
            continue
        seen.add(key)
        unique.append(word)
    return " ".join(unique) if unique else text
