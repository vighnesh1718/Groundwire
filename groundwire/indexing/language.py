from __future__ import annotations

import re

_STOPWORDS: dict[str, set[str]] = {
    "en": {
        "the", "and", "for", "with", "that", "this", "from", "are", "was", "have",
        "not", "but", "into", "when", "where", "which", "will", "can", "your", "about",
    },
    "es": {
        "el", "la", "los", "las", "de", "del", "que", "en", "para", "por",
        "con", "una", "uno", "como", "más", "mas", "pero", "sobre", "entre", "esta",
    },
    "fr": {
        "le", "la", "les", "des", "une", "dans", "pour", "avec", "sur", "est",
        "sont", "que", "qui", "pas", "plus", "par", "nous", "vous", "cette", "aux",
    },
    "de": {
        "der", "die", "das", "und", "ist", "sind", "mit", "für", "fur", "von",
        "auf", "ein", "eine", "nicht", "auch", "dem", "den", "des", "sich", "über",
    },
    "pt": {
        "os", "as", "uma", "com", "para", "por", "não", "nao", "mais", "como",
        "dos", "das", "que", "em", "na", "no", "pelo", "pela", "seu", "sua",
    },
    "it": {
        "il", "lo", "gli", "le", "che", "con", "per", "una", "uno", "sono",
        "del", "della", "nella", "non", "più", "piu", "come", "questo", "questa", "tra",
    },
}

_FRESHNESS_TERMS_RE = re.compile(
    r"\b(latest|recent|recently|newest|today|breaking|news|changelog|release\s+notes|current|this\s+week|this\s+month|202[5-9]|203\d)\b",
    flags=re.IGNORECASE,
)


def detect_language(text: str) -> str:
    """Detect a document's probable ISO 639-1 language code using zero-dep script/stopword rules."""
    sample = (text or "").strip()[:4000]
    if len(sample) < 20:
        return "unknown"

    devanagari = hiragana_katakana = hangul = cjk = cyrillic = arabic = letters = 0
    for ch in sample:
        code = ord(ch)
        if ch.isalpha():
            letters += 1
        if 0x0900 <= code <= 0x097F:
            devanagari += 1
        elif (0x3040 <= code <= 0x30FF) or (0x31F0 <= code <= 0x31FF):
            hiragana_katakana += 1
        elif 0xAC00 <= code <= 0xD7AF or 0x1100 <= code <= 0x11FF:
            hangul += 1
        elif 0x4E00 <= code <= 0x9FFF:
            cjk += 1
        elif 0x0400 <= code <= 0x04FF:
            cyrillic += 1
        elif 0x0600 <= code <= 0x06FF:
            arabic += 1

    if letters == 0:
        return "unknown"

    if devanagari / letters >= 0.25:
        return "hi"
    if hiragana_katakana >= 3:
        return "ja"
    if hangul / letters >= 0.25:
        return "ko"
    if cjk / letters >= 0.25:
        return "zh"
    if cyrillic / letters >= 0.25:
        return "ru"
    if arabic / letters >= 0.25:
        return "ar"

    tokens = re.findall(r"[^\W\d_]+", sample.casefold(), flags=re.UNICODE)
    if not tokens:
        return "unknown"

    best_lang = "unknown"
    best_hits = 0
    second_hits = 0
    for lang, words in _STOPWORDS.items():
        hits = sum(1 for token in tokens if token in words)
        if hits > best_hits:
            second_hits = best_hits
            best_hits = hits
            best_lang = lang
        elif hits > second_hits:
            second_hits = hits

    if best_hits >= 2 and best_hits > second_hits:
        return best_lang
    return "en" if best_hits >= 1 and best_lang == "en" else "unknown"


_SUPPORTED_TANTIVY_STEMMERS = {
    "en", "es", "fr", "de", "pt", "it", "ru", "nl", "sv", "fi", "da", "no",
}


def stemmer_tokenizer_for_language(language: str | None) -> str:
    """Return a built-in Tantivy stemmer tokenizer name when supported, else 'default'."""
    code = (language or "").strip().casefold()
    if code in _SUPPORTED_TANTIVY_STEMMERS:
        return f"{code}_stem"
    return "default"


def query_wants_freshness(query: str) -> bool:
    """Return True when the query signals recency intent (e.g., 'latest', 'news', '2026')."""
    if not query or not query.strip():
        return False
    return bool(_FRESHNESS_TERMS_RE.search(query))
