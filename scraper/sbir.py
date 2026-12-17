"""SBIR/STTR solicitations from the SBIR.gov public API.

Docs: https://www.sbir.gov/api/solicitation
SBIR.gov warns its API is sometimes down for maintenance; when it fails, the
run keeps last week's SBIR results instead of wiping them.
"""
from __future__ import annotations

from .common import get, program, us_date_to_iso

API_URL = "https://api.www.sbir.gov/public/api/solicitations"
PAGE = 100


def scrape() -> list[dict]:
    rows, start = [], 0
    while True:
        # SBIR.gov rejects unfamiliar user agents (403), so identify as a regular browser + JSON client
        resp = get(
            API_URL,
            params={"open": 1, "rows": PAGE, "start": start, "format": "json"},
            headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36",
                     "Accept": "application/json"},
        )
        page = resp.json()
        if isinstance(page, dict):  # some versions wrap the list
            page = page.get("data") or page.get("results") or []
        rows.extend(page)
        if len(page) < PAGE or start > 1000:
            break
        start += PAGE

    results = []
    for s in rows:
        status = str(s.get("current_status", "")).lower()
        if status and status not in ("open", "future"):
            continue
        due = s.get("close_date") or s.get("application_due_date")
        if isinstance(due, list):
            due = due[0] if due else None
        deadline = us_date_to_iso(due)
        program_name = s.get("program") or "SBIR/STTR"
        phase = s.get("phase") or ""
        results.append(
            program(
                id=f"sbir-{s.get('solicitation_number') or s.get('solicitation_id') or s.get('solicitation_title')}",
                name=s.get("solicitation_title", "SBIR/STTR solicitation"),
                funder=s.get("agency", "") + (f" – {s['branch']}" if s.get("branch") else ""),
                level="Federal",
                type="R&D funding",
                summary=f"{program_name} {phase}".strip() + " solicitation. Small businesses compete for R&D funding on the listed topics.",
                eligibility="U.S. small businesses (generally under 500 employees) doing R&D; see solicitation for topic rules.",
                deadline=deadline,
                deadline_text="Opens later" if status == "future" else "",
                url=s.get("solicitation_agency_url") or s.get("sbir_solicitation_link") or "https://www.sbir.gov/topics",
                source="SBIR.gov",
            )
        )
    return results
