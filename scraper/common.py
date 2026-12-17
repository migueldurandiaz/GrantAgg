"""Shared helpers: fetching, the program record format, and text extraction."""
from __future__ import annotations

import hashlib
import re
import time
from datetime import date, datetime

import requests

USER_AGENT = (
    "SBDC-Grant-Aggregator/1.0 (Temple University Small Business Development Center; "
    "weekly check of public funding pages)"
)
TIMEOUT = 30
POLITE_DELAY = 1.5  # seconds between requests to the same site

_session = requests.Session()
_session.headers.update({"User-Agent": USER_AGENT})

TYPES = ["Grant", "Tax credit", "Forgivable loan", "Loan", "R&D funding", "Other"]
LEVELS = ["City", "State", "Federal", "Private"]


def get(url: str, **kw) -> requests.Response:
    resp = _session.get(url, timeout=TIMEOUT, **kw)
    resp.raise_for_status()
    time.sleep(POLITE_DELAY)
    return resp


def post_json(url: str, payload: dict) -> dict:
    resp = _session.post(url, json=payload, timeout=TIMEOUT)
    resp.raise_for_status()
    time.sleep(POLITE_DELAY)
    return resp.json()


def make_id(*parts: str) -> str:
    raw = "|".join(p.strip().lower() for p in parts if p)
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


def program(
    *,
    name: str,
    url: str,
    source: str,
    level: str,
    type: str,
    funder: str = "",
    summary: str = "",
    eligibility: str = "",
    amount_text: str = "",
    amount_min: float | None = None,
    amount_max: float | None = None,
    deadline: str | None = None,
    deadline_text: str = "",
    verified: bool = False,
    id: str | None = None,
) -> dict:
    """Build one program record. Every source returns records in this shape."""
    if amount_text and amount_min is None and amount_max is None:
        amount_min, amount_max = amount_range(amount_text)
    return {
        "id": id or make_id(source, name, url),
        "name": clean(name),
        "funder": clean(funder),
        "level": level,
        "type": type,
        "summary": clean(summary)[:600],
        "eligibility": clean(eligibility)[:600],
        "amount_text": clean(amount_text),
        "amount_min": amount_min,
        "amount_max": amount_max,
        "deadline": deadline,
        "deadline_text": clean(deadline_text),
        "url": url,
        "source": source,
        "verified": verified,
    }


def clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


# ---------- money ----------

_MONEY = re.compile(
    r"\$\s?(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(k|thousand|m|million)?\b",
    re.IGNORECASE,
)


def _to_number(num: str, unit: str | None) -> float:
    value = float(num.replace(",", ""))
    unit = (unit or "").lower()
    if unit in ("k", "thousand"):
        value *= 1_000
    elif unit in ("m", "million"):
        value *= 1_000_000
    return value


def find_amounts(text: str) -> list[float]:
    return [_to_number(n, u) for n, u in _MONEY.findall(text or "")]


def amount_range(text: str) -> tuple[float | None, float | None]:
    nums = find_amounts(text)
    if not nums:
        return None, None
    return min(nums), max(nums)


_AMOUNT_CONTEXT = re.compile(
    r"[^.]*\b(grant|award|up to|maximum|forgivable|loan|credit|funding|receive)\b[^.]*\$[^.]*\.",
    re.IGNORECASE,
)


def amount_sentence(text: str) -> str:
    """Return the first sentence that mentions money in a funding context."""
    m = _AMOUNT_CONTEXT.search(text or "")
    if m:
        return clean(m.group(0))[:200]
    m = re.search(r"[^.]*\$\d[^.]*\.", text or "")
    return clean(m.group(0))[:200] if m else ""


# ---------- dates ----------

_MONTHS = (
    "january|february|march|april|may|june|july|august|september|october|november|december|"
    "jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec"
)
_DATE_WORDY = re.compile(rf"\b({_MONTHS})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(20\d\d)\b", re.I)
_DATE_SLASH = re.compile(r"\b(\d{1,2})/(\d{1,2})/(20\d\d)\b")
_DEADLINE_WORDS = re.compile(
    r"(deadline|due|apply by|applications? (?:close|closes|are accepted until|must be)|closes?|"
    r"until|no later than|submit by)",
    re.I,
)


def parse_date(text: str) -> date | None:
    text = text or ""
    m = _DATE_WORDY.search(text)
    if m:
        mon = m.group(1)[:3].lower()
        try:
            return datetime.strptime(f"{mon} {m.group(2)} {m.group(3)}", "%b %d %Y").date()
        except ValueError:
            pass
    m = _DATE_SLASH.search(text)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
        except ValueError:
            pass
    return None


def find_deadline(text: str) -> tuple[str | None, str]:
    """Find a date that sits near deadline wording. Returns (ISO date, sentence)."""
    for sentence in re.split(r"(?<=[.!?])\s+", text or ""):
        if _DEADLINE_WORDS.search(sentence):
            d = parse_date(sentence)
            if d:
                return d.isoformat(), clean(sentence)[:200]
    return None, ""


def us_date_to_iso(value: str | None) -> str | None:
    """'08/31/2026' or '2026-08-31...' -> '2026-08-31'."""
    if not value:
        return None
    value = str(value).strip()
    for candidate in (value, value[:10], value[:19]):
        for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%b %d, %Y"):
            try:
                return datetime.strptime(candidate, fmt).date().isoformat()
            except ValueError:
                continue
    d = parse_date(value)
    if d:
        return d.isoformat()
    m = re.match(r"(\d{4}-\d{2}-\d{2})", value)
    return m.group(1) if m else None
