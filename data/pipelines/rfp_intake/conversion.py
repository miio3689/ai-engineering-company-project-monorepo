"""PDF -> Markdown (MarkItDown) and readability / cost metrics of the result.

The PDF is converted as soon as it arrives, before any agent reads it: Markdown
is a fraction of the tokens and carries no layout noise. The Markdown is saved
next to the PDF (``data/raw/rfp/<ticket_id>.md``) and in PostgreSQL, so later
parts never parse the PDF again.

Readability uses ``py-readability-metrics`` on the Markdown, as a processing
cost signal, not as a literary grade: Flesch-Kincaid and Gunning Fog plus the
size (words, sentences, estimated tokens). The library's formulas are
calibrated for English; for Spanish documents the absolute grade is
approximate, but the comparison between documents (longer, denser -> more
expensive) still holds. ``cost_band`` turns that into low / medium / high.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

# Sentence splitter for the readability library. Its default (NLTK punkt)
# downloads tokenizer data at runtime; a regex splitter works offline, in the
# worker and in CI, and handles Spanish punctuation (¿?¡!).
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+|\n{2,}")


def _split_sentences(text: str, language: str = "english") -> list[str]:
    return [part.strip() for part in _SENTENCE_END.split(text) if part and part.strip()]


def pdf_to_markdown(pdf_path: Path) -> str:
    """Text of the PDF as Markdown. Empty string when the PDF has no text layer."""
    from markitdown import MarkItDown

    result = MarkItDown(enable_plugins=False).convert(str(pdf_path))
    text = getattr(result, "markdown", None) or getattr(result, "text_content", "") or ""
    return normalize_markdown(text)


def normalize_markdown(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\x0c", "\n")
    # pdfminer writes glyphs without a Unicode mapping (list bullets) as "(cid:127)".
    text = re.sub(r"\(cid:\d+\)\s*", "- ", text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _plain_text(markdown: str) -> str:
    text = re.sub(r"[#*_`>|]+", " ", markdown)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    return re.sub(r"[ \t]+", " ", text)


def estimate_tokens(text: str) -> int:
    # ~4 characters per token for Latin-script text on BPE tokenizers.
    return max(1, round(len(text) / 4)) if text else 0


def detect_language(text: str) -> str:
    words = re.findall(r"[a-záéíóúñ]+", text.lower())
    spanish = sum(w in {"de", "la", "el", "que", "los", "las", "para", "con", "por", "una", "del"} for w in words)
    english = sum(w in {"the", "of", "and", "to", "for", "with", "our", "a", "is", "will", "by"} for w in words)
    return "es" if spanish >= english else "en"


def readability_metrics(markdown: str) -> dict[str, Any]:
    """Size and readability of the converted document + a processing-cost band."""
    plain = _plain_text(markdown)
    words = re.findall(r"\w+", plain)
    sentences = _split_sentences(plain)
    metrics: dict[str, Any] = {
        "words": len(words),
        "sentences": len(sentences),
        "characters": len(markdown),
        "estimated_tokens": estimate_tokens(markdown),
        "language": detect_language(plain),
        "library": "py-readability-metrics",
        "flesch_kincaid_grade": None,
        "flesch_reading_ease": None,
        "gunning_fog": None,
        "note": None,
    }
    # The library refuses texts under 100 words: a short letter is cheap anyway.
    if len(words) >= 100:
        try:
            from readability import Readability
            from readability.text import analyzer

            analyzer.sent_tokenize = _split_sentences  # offline sentence splitting
            scores = Readability(plain)
            metrics["flesch_kincaid_grade"] = round(scores.flesch_kincaid().score, 2)
            metrics["flesch_reading_ease"] = round(scores.flesch().score, 2)
            metrics["gunning_fog"] = round(scores.gunning_fog().score, 2)
        except Exception as exc:  # metrics are informative: never block the intake
            metrics["note"] = f"métricas de legibilidad no disponibles ({type(exc).__name__})"
    else:
        metrics["note"] = "documento de menos de 100 palabras: legibilidad no calculada"
    metrics["cost_band"] = cost_band(metrics)
    return metrics


def cost_band(metrics: dict[str, Any]) -> str:
    """low / medium / high processing cost, from size first and density second.

    Every agent (classifier, extractor, orchestrator, one worker per department,
    synthesizer) reads part of the document, so tokens scale the cost almost
    linearly; a dense text (Gunning Fog >= 16) moves it one band up.
    """
    tokens = metrics.get("estimated_tokens") or 0
    band = 0 if tokens < 1500 else 1 if tokens < 6000 else 2
    fog = metrics.get("gunning_fog")
    if fog is not None and fog >= 16:
        band = min(band + 1, 2)
    return ("bajo", "medio", "alto")[band]
