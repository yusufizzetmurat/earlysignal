"""Turkish text normalisation and sentence segmentation for KAP disclosures."""

import re
import unicodedata

_INVISIBLE = re.compile("[­​‌‍⁠﻿]")
_SPACES = re.compile(r"[ \t  -   　]+")
_BLANK_LINES = re.compile(r"\n\s*\n+")

# Abbreviations that end with a period but do not end a sentence.
_ABBREVIATIONS = frozenset(
    {
        "a.ş", "aş", "t.a.ş", "tic", "san", "ltd", "şti", "vb", "vs", "bkz", "örn", "yy",
        "dr", "prof", "doç", "av", "müh", "md", "no", "nolu", "s", "sy", "abd", "t.c",
        "mad", "fık", "ek", "say", "c", "inc", "corp", "co", "ab", "sn",
    }
)  # fmt: skip
_UPPER_START = "A-ZÇĞİÖŞÜÂÎÛ0-9\"'“‘(\\["
_BOUNDARY = re.compile(rf"(?<=[.!?…])\s+(?=[{_UPPER_START}])")
_LAST_TOKEN = re.compile(r"(\S+)\.$")


def turkish_lower(text: str) -> str:
    return text.replace("İ", "i").replace("I", "ı").lower()


def fold(text: str) -> str:
    """For matching only: Turkish-lowercase, then dotless ı to i (KAP writes "BIST" and "Bist",
    which lowercase to "bıst" and "bist")."""
    return turkish_lower(text).replace("ı", "i")


# KAP sometimes serves an apostrophe as "?" between letters: "A.Ş.?nin", "SPK?nın"
_LOST_APOSTROPHE = re.compile(r"(?<=[\w.])\?(?=\w)")


def fix_apostrophes(text: str) -> str:
    return _LOST_APOSTROPHE.sub("'", text)


def normalise_text(text: str) -> str:
    if not text:
        return ""
    cleaned = fix_apostrophes(unicodedata.normalize("NFC", text))
    cleaned = _INVISIBLE.sub("", cleaned)
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _SPACES.sub(" ", cleaned)
    cleaned = "\n".join(line.strip() for line in cleaned.split("\n"))
    cleaned = _BLANK_LINES.sub("\n\n", cleaned)
    return cleaned.strip()


def split_sentences(text: str) -> list[str]:
    """Split normalised Turkish text into sentences. Line breaks always end a sentence."""
    sentences: list[str] = []
    for line in normalise_text(text).split("\n"):
        if not line:
            continue
        pending = ""
        for piece in _BOUNDARY.split(line):
            pending = f"{pending} {piece}" if pending else piece
            if not _ends_with_abbreviation(pending):
                sentences.append(pending)
                pending = ""
        if pending:
            sentences.append(pending)
    return sentences


def _ends_with_abbreviation(fragment: str) -> bool:
    match = _LAST_TOKEN.search(fragment)
    if match is None:
        return False
    token = turkish_lower(match.group(1)).strip("(\"'“")
    # "Madde 3." and list items ("1. Açılış") keep the sentence open; years and amounts ("2026.",
    # "500.000.") can end one.
    is_ordinal = token.isdigit() and len(token) <= 2
    return token in _ABBREVIATIONS or is_ordinal or (len(token) == 1 and token.isalpha())
