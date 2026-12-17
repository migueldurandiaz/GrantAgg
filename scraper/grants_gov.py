"""Federal grants from the Grants.gov public API (no key needed).

Docs: https://www.grants.gov/api/common/search2
Most Grants.gov listings are for nonprofits and governments, so we only ask for
opportunities open to for-profit businesses.
"""
from __future__ import annotations

from .common import post_json, program, us_date_to_iso

SEARCH_URL = "https://api.grants.gov/v1/api/search2"
FETCH_URL = "https://api.grants.gov/v1/api/fetchOpportunity"

# Grants.gov eligibility codes: 23 = Small businesses,
# 22 = For-profit organizations other than small businesses.
ELIGIBILITIES = "23|22"
MAX_RESULTS = 600  # before filtering out research grants
MAX_DETAIL_LOOKUPS = 60  # fetchOpportunity calls per run (for amounts/eligibility)


def _search() -> list[dict]:
    hits, start = [], 0
    while len(hits) < MAX_RESULTS:
        body = post_json(
            SEARCH_URL,
            {
                "rows": 100,
                "startRecordNum": start,
                "oppStatuses": "forecasted|posted",
                "eligibilities": ELIGIBILITIES,
            },
        )
        data = body.get("data") or {}
        page = data.get("oppHits") or []
        hits.extend(page)
        if len(page) < 100 or len(hits) >= int(data.get("hitCount") or 0):
            break
        start += 100
    return hits[:MAX_RESULTS]


def _details(opp_id) -> dict:
    try:
        body = post_json(FETCH_URL, {"opportunityId": int(opp_id)})
    except Exception:
        return {}
    return (body.get("data") or {}).get("synopsis") or {}


def _money(value) -> float | None:
    try:
        v = float(str(value).replace(",", "").replace("$", ""))
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None


import re

# University-style research grants technically allow for-profits but don't fit SBDC clients.
SKIP_AGENCY_PREFIXES = ("HHS-NIH",)
SKIP_TITLE = re.compile(
    r"\((?:R|U|K|P|F|T|S|G|D)\d{2}\b|clinical trial|fellowship|cooperative agreement for (?:research|training)"
    r"|graduate|postdoctoral|dissertation|research centers?",
    re.I,
)


def is_relevant(hit: dict) -> bool:
    agency = (hit.get("agencyCode") or hit.get("agency") or "").upper()
    if agency.startswith(SKIP_AGENCY_PREFIXES) or "National Institutes of Health" in (hit.get("agencyName") or ""):
        return False
    return not SKIP_TITLE.search(hit.get("title") or "")


def scrape() -> list[dict]:
    results = []
    for i, hit in enumerate(h for h in _search() if is_relevant(h)):
        opp_id = hit.get("id")
        syn = _details(opp_id) if i < MAX_DETAIL_LOOKUPS else {}
        floor, ceiling = _money(syn.get("awardFloor")), _money(syn.get("awardCeiling"))
        if floor and ceiling:
            amount_text = f"${floor:,.0f} – ${ceiling:,.0f}"
        elif ceiling:
            amount_text = f"Up to ${ceiling:,.0f}"
        else:
            amount_text = ""
        close = us_date_to_iso(hit.get("closeDate"))
        results.append(
            program(
                id=f"grantsgov-{opp_id}",
                name=hit.get("title", ""),
                funder=hit.get("agencyName") or hit.get("agency") or "Federal agency",
                level="Federal",
                type="Grant",
                summary=syn.get("synopsisDesc", "") or "",
                eligibility=syn.get("applicantEligibilityDesc", "") or "Open to for-profit businesses (per Grants.gov).",
                amount_text=amount_text,
                amount_min=floor,
                amount_max=ceiling,
                deadline=close,
                deadline_text="" if close else ("Forecasted" if hit.get("oppStatus") == "forecasted" else ""),
                url=f"https://www.grants.gov/search-results-detail/{opp_id}",
                source="Grants.gov",
            )
        )
    return results
