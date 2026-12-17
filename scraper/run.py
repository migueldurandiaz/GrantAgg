"""Weekly job: pull every source, merge with hand-checked programs, write docs/programs.json.

Run locally:   python -m scraper.run
Offline test:  python -m scraper.run --offline   (skips the network, rebuilds from curated + last run)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import yaml

from . import grants_gov, pages, sbir
from .common import make_id, program

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "programs.json"
CURATED = ROOT / "data" / "curated.yaml"
SOURCES = ROOT / "sources.yaml"

NEW_DAYS = 14          # badge programs first seen in the last N days
DROP_CLOSED_DAYS = 30  # remove programs this many days after their deadline
STALE_DAYS = 45        # drop auto-found programs not seen for this long


def _today() -> date:
    return datetime.now(timezone.utc).date()


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def load_previous() -> dict:
    if OUT.exists():
        try:
            return json.loads(OUT.read_text())
        except json.JSONDecodeError:
            pass
    return {"programs": [], "sources": []}


def load_curated() -> list[dict]:
    data = yaml.safe_load(CURATED.read_text()) or {}
    out = []
    for p in data.get("programs", []):
        deadline = p.get("deadline")
        out.append(
            program(
                id="curated-" + make_id(p["name"]),
                name=p["name"],
                funder=p.get("funder", ""),
                level=p["level"],
                type=p["type"],
                summary=p.get("summary", ""),
                eligibility=p.get("eligibility", ""),
                amount_text=p.get("amount_text", ""),
                deadline=str(deadline) if deadline else None,
                deadline_text=p.get("deadline_text", ""),
                url=p["url"],
                source="Hand-checked",
                verified=True,
            )
            | {"checked": str(p.get("checked", ""))}
        )
    return out


def run_sources(cfg: dict, offline: bool, previous: dict) -> tuple[list[dict], list[dict]]:
    """Returns (programs, source status rows). A failed source keeps last run's programs."""
    prev_programs = previous.get("programs", [])
    prev_status = {s["name"]: s for s in previous.get("sources", [])}
    found, status = [], []
    today = _today().isoformat()

    jobs = []
    for src in cfg.get("pages", []):
        jobs.append((src["name"], src["url"], src["level"], lambda s=src: pages.scrape(s)))
    apis = cfg.get("apis", {})
    if apis.get("grants_gov"):
        jobs.append(("Grants.gov", "https://www.grants.gov", "Federal", lambda: (grants_gov.scrape(), None)))
    if apis.get("sbir"):
        jobs.append(("SBIR.gov", "https://www.sbir.gov/topics", "Federal", lambda: (sbir.scrape(), None)))

    for name, url, level, job in jobs:
        before = prev_status.get(name, {})
        row = {"name": name, "url": url, "level": level}
        if offline:
            kept = [p for p in prev_programs if p.get("source") == name]
            found.extend(kept)
            status.append(before | row | {"status": before.get("status", "not run yet"), "count": len(kept)})
            continue
        print(f"→ {name}")
        try:
            items, fingerprint = job()
            for p in items:
                p["last_seen"] = today
            found.extend(items)
            changed = bool(fingerprint and before.get("fingerprint") and fingerprint != before["fingerprint"])
            row |= {
                "status": "ok",
                "count": len(items),
                "fingerprint": fingerprint or before.get("fingerprint"),
                "last_ok": today,
                "last_changed": today if changed else before.get("last_changed"),
                "error": None,
            }
            print(f"   {len(items)} programs" + ("  (page changed)" if changed else ""))
        except Exception as exc:
            kept = [p for p in prev_programs if p.get("source") == name]
            found.extend(kept)
            row |= {
                "status": "failed",
                "count": len(kept),
                "fingerprint": before.get("fingerprint"),
                "last_ok": before.get("last_ok"),
                "last_changed": before.get("last_changed"),
                "error": str(exc)[:200],
            }
            print(f"   ! failed ({exc}); kept {len(kept)} from last run")
        status.append(row)
    return found, status


def merge(curated: list[dict], found: list[dict], previous: dict) -> list[dict]:
    today = _today()
    first_seen = {p["id"]: p.get("first_seen") for p in previous.get("programs", [])}
    curated_urls = {p["url"].rstrip("/") for p in curated}
    curated_names = {_norm(p["name"]) for p in curated}

    merged, seen = [], set()
    for p in curated + found:
        p = dict(p)  # don't modify the caller's records
        if p["id"] in seen:
            continue
        if not p["verified"]:
            # skip auto-found duplicates of hand-checked programs
            if _norm(p["name"]) in curated_names:
                continue
            if p["url"].rstrip("/") in curated_urls and len(p["name"]) < 6:
                continue
            last_seen = p.get("last_seen")
            if last_seen and date.fromisoformat(last_seen) < today - timedelta(days=STALE_DAYS):
                continue
        seen.add(p["id"])
        p["first_seen"] = first_seen.get(p["id"]) or today.isoformat()
        # nothing is "new" on the very first run
        p["is_new"] = bool(first_seen) and date.fromisoformat(p["first_seen"]) >= today - timedelta(days=NEW_DAYS)

        if p.get("deadline"):
            d = date.fromisoformat(p["deadline"])
            if d < today - timedelta(days=DROP_CLOSED_DAYS):
                continue
            p["status"] = "Closed" if d < today else "Open"
        elif "opens later" in (p.get("deadline_text") or "").lower() or "forecast" in (p.get("deadline_text") or "").lower():
            p["status"] = "Upcoming"
        else:
            p["status"] = "Rolling / check"
        merged.append(p)

    order = {"Open": 0, "Rolling / check": 1, "Upcoming": 2, "Closed": 3}
    merged.sort(key=lambda p: (order[p["status"]], p.get("deadline") or "9999", p["name"]))
    return merged


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="skip network; rebuild from curated + last run")
    args = ap.parse_args(argv)

    cfg = yaml.safe_load(SOURCES.read_text()) or {}
    previous = load_previous()
    curated = load_curated()
    found, status = run_sources(cfg, args.offline, previous)
    programs = merge(curated, found, previous)

    out = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "count": len(programs),
        "sources": status,
        "programs": programs,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False))
    failed = [s["name"] for s in status if s.get("status") == "failed"]
    print(f"\nWrote {len(programs)} programs to {OUT.relative_to(ROOT)}")
    if failed:
        print("Failed sources (kept last run's data): " + ", ".join(failed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
