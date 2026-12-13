"""Leading country flag and emoji sticker extraction matching upstream Flag.kt."""

from __future__ import annotations

import unicodedata

_REGIONAL_START = 0x1F1E6
_REGIONAL_END = 0x1F1FF
_RAINBOW_FLAG = "🏳️‍🌈"
_RAINBOW_ALT = "🏳‍🌈"
_TRANS_FLAG = "🏳️‍⚧️"
_TRANS_ALT = "🏳‍⚧️"


def country_code_to_flag(code: str) -> str:
    c = code.strip().upper()
    if len(c) != 2 or not c.isalpha():
        return ""
    return chr(_REGIONAL_START + ord(c[0]) - ord("A")) + chr(
        _REGIONAL_START + ord(c[1]) - ord("A")
    )


def _is_regional_indicator(ch: str) -> bool:
    return _REGIONAL_START <= ord(ch) <= _REGIONAL_END


def _is_emoji_start(ch: str) -> bool:
    cp = ord(ch)
    if (
        0x1F300 <= cp <= 0x1FAFF
        or 0x2600 <= cp <= 0x27BF
        or 0x1F000 <= cp <= 0x1F02F
    ):
        return True
    return unicodedata.category(ch) == "So" and cp > 0x2000


def _consume_emoji_cluster(text: str, start: int) -> int:
    """Return end index of one emoji grapheme cluster starting at start."""
    n = len(text)
    i = start
    if i >= n:
        return i
    i += 1
    while i < n:
        cp = ord(text[i])
        if cp in (0xFE0E, 0xFE0F) or 0x1F3FB <= cp <= 0x1F3FF:
            i += 1
        elif cp == 0x200D and i + 1 < n:
            i += 2
            while i < n and (ord(text[i]) in (0xFE0E, 0xFE0F) or 0x1F3FB <= ord(text[i]) <= 0x1F3FF):
                i += 1
        else:
            break
    return i


def split_leading_flag_and_stickers(
    title: str, extract_stickers: bool = True
) -> tuple[str | None, list[str], str]:
    """Split leading flag emoji and up to 2 sticker emojis from server display name."""
    s = title.lstrip()
    flag: str | None = None

    for pride in (_RAINBOW_FLAG, _RAINBOW_ALT, _TRANS_FLAG, _TRANS_ALT):
        if s.startswith(pride):
            flag = pride
            s = s[len(pride) :].lstrip(" -·|\t")
            break

    if flag is None and len(s) >= 2 and _is_regional_indicator(s[0]) and _is_regional_indicator(s[1]):
        flag = s[:2]
        s = s[2:].lstrip(" -·|\t")

    stickers: list[str] = []
    if extract_stickers:
        while len(stickers) < 2 and s and _is_emoji_start(s[0]):
            if len(s) >= 2 and _is_regional_indicator(s[0]) and _is_regional_indicator(s[1]):
                break
            end = _consume_emoji_cluster(s, 0)
            stickers.append(s[:end])
            s = s[end:].lstrip(" -·|\t")

    clean_title = s.strip() or title.strip()
    return flag, stickers, clean_title
