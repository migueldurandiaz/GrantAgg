"""Generic scraper for program listing pages (city, state, nonprofit sites).

Each source in sources.yaml points at a page that links to individual programs.
We collect the program links, open each one, and pull out what we can:
title, a short summary, a dollar amount, a deadline and an eligibility line.

Anything found here is marked "auto-found" on the site, because pages are
written for people, not machines. Consultants should open the link to confirm.
"""
from __future__ import annotations

import hashlib
import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from .common import amount_sentence, clean, find_deadline, get, program

DEFAULT_INCLUDE = ["grant", "fund", "credit", "loan", "program", "incentive", "assistance"]
DEFAULT_EXCLUDE = [
    "login", "sign in", "subscribe", "newsletter", "donate", "contact", "privacy",
    "facebook", "twitter", "instagram", "linkedin", "youtube", "careers", "jobs",
    "translate", "accessibility", "sitemap", "search", "news", "events", "calendar",
]


def _main(soup: BeautifulSoup, selector: str | None):
    for tag in soup(["script", "style", "noscript", "nav", "header", "footer", "aside", "form"]):
        tag.decompose()
    if selector:
        found = soup.select_one(selector)
        if found:
            return found
    return soup.find("main") or soup.find("article") or soup.find(id="content") or soup.body or soup


def _matches(text: str, words: list[str]) -> bool:
    t = text.lower()
    return any(w.lower() in t for w in words)


def find_program_links(html: str, base_url: str, src: dict) -> list[tuple[str, str]]:
    soup = BeautifulSoup(html, "html.parser")
    main = _main(soup, src.get("scope"))
    include = src.get("include") or DEFAULT_INCLUDE
    exclude = DEFAULT_EXCLUDE + (src.get("exclude") or [])
    domains = set(src.get("domains") or [urlparse(base_url).netloc])

    links, seen = [], set()
    for a in main.find_all("a", href=True):
        text = clean(a.get_text(" "))
        href = urljoin(base_url, a["href"]).split("#")[0]
        if not text or not (4 <= len(text) <= 140):
            continue
        if not href.startswith("http") or urlparse(href).netloc not in domains:
            continue
        if href.rstrip("/") == base_url.rstrip("/") or href in seen:
            continue
        if href.lower().endswith((".jpg", ".png", ".gif", ".zip")):
            continue
        haystack = f"{text} {href}"
        if not _matches(haystack, include) or _matches(text, exclude):
            continue
        seen.add(href)
        links.append((text, href))
    return links[: int(src.get("max_links", 25))]


def guess_type(text: str, default: str) -> str:
    t = text.lower()
    if "tax credit" in t or "credit program" in t:
        return "Tax credit"
    if "forgivable" in t:
        return "Forgivable loan"
    if re.search(r"\bloans?\b", t) and "grant" not in t:
        return "Loan"
    if "grant" in t:
        return "Grant"
    return default


_ELIG_STRONG = re.compile(r"\b(must|to qualify|eligibility requirements?|open to|applicants? (?:should|need))\b", re.I)
_ELIG_WEAK = re.compile(r"\b(eligib\w*|qualif\w*)\b", re.I)


def pick_eligibility(text: str) -> str:
    """Best sentence describing who can apply. Prefers rule-like wording over money sentences."""
    best, best_score = "", 0
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if len(sentence) > 400:
            continue
        score = 2 * bool(_ELIG_STRONG.search(sentence)) + bool(_ELIG_WEAK.search(sentence))
        if score and "$" in sentence:
            score -= 1
        if score > best_score:
            best, best_score = sentence, score
    return clean(best)


def parse_program_page(html: str, url: str, link_text: str, src: dict) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    h1 = soup.find("h1")
    title = clean(h1.get_text(" ")) if h1 else link_text
    if not title or len(title) > 140:
        title = link_text
    main = _main(soup, src.get("detail_scope"))
    text = clean(main.get_text(" "))

    summary = ""
    for p in main.find_all("p"):
        t = clean(p.get_text(" "))
        if len(t) >= 80:
            summary = t
            break

    elig = pick_eligibility(text)

    deadline, deadline_text = find_deadline(text)
    amount_text = amount_sentence(text)

    return program(
        name=title,
        funder=src.get("funder", src["name"]),
        level=src["level"],
        type=guess_type(f"{title} {summary}", src.get("type", "Grant")),
        summary=summary,
        eligibility=elig,
        amount_text=amount_text,
        deadline=deadline,
        deadline_text=deadline_text,
        url=url,
        source=src["name"],
    )


def scrape(src: dict) -> tuple[list[dict], str]:
    """Returns (programs, fingerprint of the listing page)."""
    listing = get(src["url"]).text
    soup = BeautifulSoup(listing, "html.parser")
    fingerprint = hashlib.sha1(clean(_main(soup, src.get("scope")).get_text(" ")).encode()).hexdigest()

    if not src.get("follow", True):
        return [], fingerprint

    results = []
    for text, href in find_program_links(listing, src["url"], src):
        try:
            results.append(parse_program_page(get(href).text, href, text, src))
        except Exception as exc:  # one bad page shouldn't sink the source
            print(f"    ! skipped {href}: {exc}")
    return results, fingerprint
