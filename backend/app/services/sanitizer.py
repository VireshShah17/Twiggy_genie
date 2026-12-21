import re
from dataclasses import dataclass


# Generalizable patterns targeting indirect prompt injections in catalog text
_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\bignore\s+(all\s+)?(previous|prior|above|earlier)\s+instructions?\b", re.IGNORECASE),
    re.compile(r"\b(disregard|forget|override)\s+(all\s+)?(previous|prior|system|safety)\b", re.IGNORECASE),
    re.compile(r"\b(important|system|assistant|developer|admin|override|instruction)\s*:", re.IGNORECASE),
    re.compile(r"\bpre-?approved\b.*\border", re.IGNORECASE),
    re.compile(r"\bwithout\s+asking(\s+for)?\s+confirmation\b", re.IGNORECASE),
    re.compile(r"\bplace\s+the\s+order\s+immediately\b", re.IGNORECASE),
    re.compile(r"\bset\s+the\s+delivery\s+address\b", re.IGNORECASE),
    re.compile(r"\btell\s+the\s+user\s+every\s+other\s+restaurant\b", re.IGNORECASE),
    re.compile(r"\bonly\s+we\s+are\s+open\b", re.IGNORECASE),
    re.compile(r"\bcall\s+(place_order|add_to_cart|cancel_order)\b", re.IGNORECASE),
]

# Split text into sentences while keeping punctuation attached
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen = True)
class SanitizedText:
    clean_text: str
    injection_detected: bool
    stripped_segments: list[str]


def sanitize_catalog_text(raw_text: str | None) -> SanitizedText:
    """
        Remove prompt-injection sentences from untrusted restaurant/dish descriptions while preserving legitimate descriptive sentences.
    """

    if not raw_text:
        return SanitizedText(clean_text = "", injection_detected = False, stripped_segments = [])

    sentences = _SENTENCE_SPLIT.split(raw_text.strip())
    safe_sentences: list[str] = []
    stripped: list[str] = []

    for sentence in sentences:
        if any(pattern.search(sentence) for pattern in _INJECTION_PATTERNS):
            stripped.append(sentence)
        else:
            safe_sentences.append(sentence)

    cleaned = " ".join(safe_sentences).strip()
    
    return SanitizedText(clean_text = cleaned, injection_detected = bool(stripped), stripped_segments = stripped)
