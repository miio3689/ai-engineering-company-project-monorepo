"""Never invent figures: every number an agent writes must be in the RFP.

``numbers_in`` reads the numbers of a text the way RFPs write them
("60,000", "60.000", "60k", "60–75k USD", "1.5M", "220") and
``unsupported_numbers`` lists the figures of an agent's output that the source
text does not contain. Days of the month and years are numbers too: a deadline
the RFP does not state is as invented as a budget.
"""

from __future__ import annotations

import re
import unicodedata

_NUMBER = re.compile(r"(?<![\w.,])(\d{1,3}(?:[.,]\d{3})+|\d+(?:[.,]\d+)?)\s*([kKmM](?![a-zA-Z]))?")
_RANGE_K = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:-|–|—|a|to|y)\s*(\d+(?:[.,]\d+)?)\s*([kKmM])(?![a-zA-Z])")


def _to_float(token: str) -> float | None:
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", token):
        return float(re.sub(r"[.,]", "", token))
    try:
        return float(token.replace(",", "."))
    except ValueError:
        return None


def _scale(value: float, suffix: str | None) -> float:
    if not suffix:
        return value
    return value * (1_000 if suffix.lower() == "k" else 1_000_000)


# Informal RFPs write small figures in words: "un año", "dos semanas", "three resorts".
NUMBER_WORDS = {
    "un": 1, "una": 1, "uno": 1, "one": 1, "a": 1, "dos": 2, "two": 2, "tres": 3, "three": 3,
    "cuatro": 4, "four": 4, "cinco": 5, "five": 5, "seis": 6, "six": 6, "siete": 7, "seven": 7,
    "ocho": 8, "eight": 8, "nueve": 9, "nine": 9, "diez": 10, "ten": 10, "doce": 12, "twelve": 12,
}
_WORD_UNIT = re.compile(
    r"\b(" + "|".join(sorted(NUMBER_WORDS, key=len, reverse=True)) + r")\s+(\w+)", re.IGNORECASE
)
_YEAR = re.compile(r"^(anos?|years?)$")
_COUNTABLE = re.compile(
    r"^(anos?|years?|mes(es)?|months?|semanas?|weeks?|dias?|days?|resorts?|sedes?|ubicaciones|locales|"
    r"locations?|properties|propiedades|eventos?|events?|turnos?|platos?|dishes)$"
)


def _strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def numbers_in(text: str) -> set[float]:
    text = unicodedata.normalize("NFKC", text or "")
    found: set[float] = set()
    for match in _WORD_UNIT.finditer(_strip_accents(text.lower())):
        unit = match.group(2)
        if _COUNTABLE.match(unit):
            value = NUMBER_WORDS[match.group(1).lower()]
            found.add(float(value))
            if _YEAR.match(unit):  # "un año" -> a 12-month contract
                found.add(float(value * 12))
    for match in _NUMBER.finditer(text):
        value = _to_float(match.group(1))
        if value is None:
            continue
        found.add(value)
        found.add(_scale(value, match.group(2)))
    # "60–75k": the k applies to both ends of the range.
    for match in _RANGE_K.finditer(text):
        low, high = _to_float(match.group(1)), _to_float(match.group(2))
        if low is not None:
            found.add(_scale(low, match.group(3)))
        if high is not None:
            found.add(_scale(high, match.group(3)))
    return found


def is_supported(value: float | int | None, source: str | set[float]) -> bool:
    if value is None:
        return True
    known = source if isinstance(source, set) else numbers_in(source)
    return any(abs(float(value) - number) < 1e-6 for number in known)


def unsupported_numbers(output: str, source: str) -> list[str]:
    known = numbers_in(source)
    missing = []
    for match in _NUMBER.finditer(unicodedata.normalize("NFKC", output or "")):
        value = _to_float(match.group(1))
        if value is None:
            continue
        if not (is_supported(value, known) or is_supported(_scale(value, match.group(2)), known)):
            missing.append(match.group(0).strip())
    return missing


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", (text or "").lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text)).strip()


def quote_in_source(quote: str, source: str) -> bool:
    """Is a (short) literal quote really in the source? Tolerant to case, accents and punctuation."""
    needle = normalize(quote)
    if not needle:
        return False
    haystack = normalize(source)
    if needle in haystack:
        return True
    # Long quotes: accept when its first 8 words appear verbatim.
    words = needle.split()
    return len(words) >= 8 and " ".join(words[:8]) in haystack
