"""Duplicate detection, factual-claim checks and safety checks for scripts.

Nothing here calls an external service, so it is free, fast and deterministic.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata

SENSITIVE_NICHES = {"finance", "cryptocurrency", "crypto", "forex", "trading", "forex and trading education",
                    "news", "news and explainers", "business"}
FINANCE_NICHES = {"finance", "cryptocurrency", "crypto", "forex", "trading", "forex and trading education"}
DEFAULT_FINANCE_DISCLAIMER = ("Educational content only. This is not financial advice. "
                              "Markets carry risk; do your own research.")

BANNED_PATTERNS = [
    (r"\bguaranteed?\s+(profit|returns?|income|gains?)\b", "promises guaranteed returns"),
    (r"\brisk[- ]free\b", "claims something is risk-free"),
    (r"\b\d{2,4}\s?%\s+(daily|weekly|monthly)\s+(returns?|profit)", "promises unrealistic periodic returns"),
    (r"\bget rich quick\b", "get-rich-quick claim"),
    (r"\b(can'?t|cannot|won'?t)\s+lose\b", "claims no possibility of loss"),
    (r"\b(buy|sell)\s+now\b.*\b(before|or)\b", "high-pressure trading call to action"),
    (r"\b(cure[sd]?|miracle)\b", "medical/miracle claim"),
]

_STOP = set("""a an the and or but if then of to in on at for from by with about as is are was were be been being it its
this that these those you your we our they their he she his her them i me my not no do does did can could should would
will just so very more most into over under than too also how what why when where which who whom""".split())

NUMBER_CLAIM = re.compile(
    r"(?<![\w.])(?:[$€£¥]\s?)?\d[\d,]*(?:\.\d+)?\s?(?:%|percent|per cent|k\b|m\b|bn\b|million|billion|trillion|x\b)?",
    re.IGNORECASE)
YEAR = re.compile(r"^(19|20)\d{2}$")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def tokens(text: str) -> list[str]:
    return [t for t in normalize(text).split() if t not in _STOP]


def fingerprint(text: str) -> str:
    return hashlib.sha256(" ".join(sorted(set(tokens(text)))).encode()).hexdigest()[:32]


def shingles(text: str, k: int = 3) -> set[str]:
    toks = tokens(text)
    if len(toks) < k:
        return {" ".join(toks)} if toks else set()
    return {" ".join(toks[i:i + k]) for i in range(len(toks) - k + 1)}


def jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def topic_similarity(a: str, b: str) -> float:
    return jaccard(set(tokens(a)), set(tokens(b)))


def max_similarity(text: str, others: list[str], k: int = 3) -> tuple[float, int | None]:
    sh = shingles(text, k)
    best, idx = 0.0, None
    for i, o in enumerate(others):
        sc = jaccard(sh, shingles(o, k))
        if sc > best:
            best, idx = sc, i
    return best, idx


def numeric_claims(text: str) -> list[str]:
    out = []
    for m in NUMBER_CLAIM.finditer(text):
        val = m.group(0).strip()
        digits = re.sub(r"[^\d.]", "", val)
        if not digits or digits in {"1", "2", "3", "4", "5", "6", "7", "8", "9", "10"}:
            continue  # list counters ("3 tips") are not factual claims
        out.append(val)
    return out


def _num_key(s: str) -> str:
    return re.sub(r"[^\d.]", "", s).rstrip(".")


def unsupported_claims(text: str, sources: list[dict]) -> list[str]:
    """Numeric claims that do not appear in any attached source title/summary."""
    source_text = " ".join(f"{s.get('title', '')} {s.get('summary', '')}" for s in sources)
    source_nums = {_num_key(n) for n in NUMBER_CLAIM.findall(source_text)}
    flagged = []
    for c in numeric_claims(text):
        key = _num_key(c)
        if YEAR.match(key) and not any(sym in c for sym in "%$€£"):
            continue  # a bare year is a date, not a statistic
        if key not in source_nums:
            flagged.append(c)
    return flagged


def safety_issues(text: str) -> list[str]:
    low = text.lower()
    return [reason for pat, reason in BANNED_PATTERNS if re.search(pat, low)]


def check_script(full_text: str, niche: str, sources: list[dict], previous_texts: list[str],
                 dup_threshold: float = 0.45) -> dict:
    niche_l = (niche or "").lower()
    sim, _ = max_similarity(full_text, previous_texts)
    claims = numeric_claims(full_text)
    unsupported = unsupported_claims(full_text, sources) if niche_l in SENSITIVE_NICHES else []
    issues = safety_issues(full_text)
    hold_reasons = []
    if sim >= dup_threshold:
        hold_reasons.append(f"Too similar to an earlier script (similarity {sim:.2f})")
    if unsupported:
        hold_reasons.append("Unverified figures in a sensitive niche: " + ", ".join(unsupported[:6]))
    hold_reasons += [f"Safety: {i}" for i in issues]
    return {
        "duplicate_similarity": round(sim, 3),
        "numeric_claims": claims,
        "unsupported_claims": unsupported,
        "safety_issues": issues,
        "needs_disclaimer": niche_l in FINANCE_NICHES,
        "hold_reasons": hold_reasons,
        "passed": not hold_reasons,
    }
