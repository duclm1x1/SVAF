"""Small deterministic text canonicalization shared by store and graph."""

from __future__ import annotations

import re
import unicodedata

_WORD_NUMBERS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
    "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
    "hundred": 100, "thousand": 1000,
}


def _parse_word_number(tokens: list[str]) -> int | None:
    total = 0
    current = 0
    for token in tokens:
        value = _WORD_NUMBERS.get(token)
        if value is None:
            return None
        if value == 100:
            current = max(1, current) * 100
        elif value == 1000:
            total += max(1, current) * 1000
            current = 0
        else:
            current += value
    return total + current


def canonicalize_text(value: str) -> str:
    text = unicodedata.normalize("NFC", str(value)).casefold().strip()
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    words = text.split()
    output: list[str] = []
    index = 0
    while index < len(words):
        matched = None
        for length in range(min(4, len(words) - index), 0, -1):
            phrase = words[index:index + length]
            number = _parse_word_number(phrase)
            if number is not None:
                matched = (str(number), length)
                break
        if matched:
            output.append(matched[0])
            index += matched[1]
        else:
            output.append(words[index])
            index += 1
    return re.sub(r"\s+", " ", " ".join(output)).strip()


def canonical_name(value: str) -> str:
    text = canonicalize_text(value)
    text = re.sub(r"[,;:]+", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip(" .,:;!?\"'()[]{}")
