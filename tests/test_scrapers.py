"""Tests run offline against saved sample pages, so they pass without internet."""
import unittest
from datetime import date, timedelta
from unittest import mock

from scraper import common, grants_gov, pages, run, sbir

LISTING = """
<html><body>
<header><a href="/login">Sign in</a><a href="/grants-news">Grants news</a></header>
<nav><a href="/programs/nav-grant">Nav grant program</a></nav>
<main>
  <h1>Business financial support</h1>
  <a href="/programs/storefront-improvement-program/">Storefront Improvement Program</a>
  <a href="https://www.phila.gov/programs/the-catalyst-fund/">Small Business Catalyst Fund</a>
  <a href="/contact-us/">Contact us about funding</a>
  <a href="https://www.facebook.com/grants">Grants on Facebook</a>
  <a href="/about/">About the department</a>
  <a href="/programs/storefront-improvement-program/#apply">Storefront (apply)</a>
</main>
<footer><a href="/privacy">Privacy</a></footer>
</body></html>
"""

DETAIL = """
<html><body><main>
<h1>Storefront Improvement Program</h1>
<p>Short intro.</p>
<p>The Storefront Improvement Program reimburses business owners for exterior improvements to their buildings on commercial corridors.</p>
<p>Eligible businesses can receive a grant of up to $15,000 in matching funds.</p>
<p>Applicants must be located in Philadelphia and current on City taxes.</p>
<p>The application deadline is August 31, 2026.</p>
</main></body></html>
"""

SRC = {
    "name": "Test source", "url": "https://www.phila.gov/financial-support/", "level": "City",
    "type": "Grant", "domains": ["www.phila.gov"], "include": ["grant", "fund", "program", "storefront"],
}


class TextHelpers(unittest.TestCase):
    def test_amounts(self):
        self.assertEqual(common.amount_range("grants from $10,000 to $50,000"), (10000, 50000))
        self.assertEqual(common.amount_range("up to $2.5 million"), (2_500_000, 2_500_000))
        self.assertEqual(common.amount_range("$5k per job"), (5000, 5000))
        self.assertEqual(common.amount_range("no money here"), (None, None))

    def test_deadline(self):
        iso, sentence = common.find_deadline("Lots of info. The application deadline is August 31, 2026. Thanks.")
        self.assertEqual(iso, "2026-08-31")
        self.assertIn("deadline", sentence)
        self.assertEqual(common.find_deadline("Founded on May 1, 1999.")[0], None)
        self.assertEqual(common.find_deadline("Applications are due 3/19/2027.")[0], "2027-03-19")

    def test_us_date(self):
        self.assertEqual(common.us_date_to_iso("08/31/2026"), "2026-08-31")
        self.assertEqual(common.us_date_to_iso("2026-08-31T00:00:00"), "2026-08-31")
        self.assertIsNone(common.us_date_to_iso(""))


class PageScraper(unittest.TestCase):
    def test_finds_only_program_links(self):
        links = pages.find_program_links(LISTING, SRC["url"], SRC)
        urls = [u for _, u in links]
        self.assertEqual(urls, [
            "https://www.phila.gov/programs/storefront-improvement-program/",
            "https://www.phila.gov/programs/the-catalyst-fund/",
        ])

    def test_parses_detail_page(self):
        p = pages.parse_program_page(DETAIL, "https://www.phila.gov/programs/storefront-improvement-program/", "Storefront", SRC)
        self.assertEqual(p["name"], "Storefront Improvement Program")
        self.assertEqual(p["amount_max"], 15000)
        self.assertEqual(p["deadline"], "2026-08-31")
        self.assertIn("must be located in Philadelphia", p["eligibility"])
        self.assertTrue(p["summary"].startswith("The Storefront Improvement Program"))
        self.assertEqual(p["type"], "Grant")
        self.assertFalse(p["verified"])

    def test_scrape_end_to_end(self):
        def fake_get(url, **kw):
            m = mock.Mock()
            m.text = LISTING if url == SRC["url"] else DETAIL
            return m
        with mock.patch.object(pages, "get", fake_get):
            items, fp = pages.scrape(SRC)
        self.assertEqual(len(items), 2)
        self.assertTrue(fp)

    def test_type_guess(self):
        self.assertEqual(pages.guess_type("Job Creation Tax Credit", "Grant"), "Tax credit")
        self.assertEqual(pages.guess_type("Forgivable loans for growth", "Grant"), "Forgivable loan")
        self.assertEqual(pages.guess_type("Commercial real estate loan", "Grant"), "Loan")


class FederalApis(unittest.TestCase):
    def test_grants_gov(self):
        search = {"data": {"hitCount": 1, "oppHits": [{
            "id": 358687, "title": "Rural Business Development", "agencyName": "USDA",
            "closeDate": "08/31/2026", "oppStatus": "posted"}]}}
        detail = {"data": {"synopsis": {"awardFloor": "10000", "awardCeiling": "500000",
                                        "synopsisDesc": "Helps rural small businesses.",
                                        "applicantEligibilityDesc": "Small businesses."}}}
        with mock.patch.object(grants_gov, "post_json", side_effect=[search, detail]):
            items = grants_gov.scrape()
        self.assertEqual(len(items), 1)
        p = items[0]
        self.assertEqual(p["deadline"], "2026-08-31")
        self.assertEqual((p["amount_min"], p["amount_max"]), (10000, 500000))
        self.assertEqual(p["url"], "https://www.grants.gov/search-results-detail/358687")

    def test_sbir(self):
        rows = [
            {"solicitation_title": "DOE SBIR Phase I", "solicitation_number": "DE-FOA-1", "program": "SBIR",
             "phase": "Phase I", "agency": "DOE", "current_status": "open", "close_date": "2027-02-01",
             "solicitation_agency_url": "https://science.osti.gov/sbir"},
            {"solicitation_title": "Old one", "current_status": "closed"},
        ]
        resp = mock.Mock(); resp.json.return_value = rows
        with mock.patch.object(sbir, "get", return_value=resp):
            items = sbir.scrape()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["deadline"], "2027-02-01")
        self.assertEqual(items[0]["type"], "R&D funding")


class Merge(unittest.TestCase):
    def test_merge_rules(self):
        today = date.today()
        curated = run.load_curated()
        self.assertGreater(len(curated), 10)
        auto = [
            common.program(name="Storefront Improvement Program", url="https://x/sip", source="Test", level="City", type="Grant"),
            common.program(name="Brand new grant", url="https://x/new", source="Test", level="City", type="Grant",
                           deadline=(today + timedelta(days=20)).isoformat()),
            common.program(name="Long gone grant", url="https://x/old", source="Test", level="City", type="Grant",
                           deadline=(today - timedelta(days=90)).isoformat()),
            common.program(name="Just closed", url="https://x/closed", source="Test", level="City", type="Grant",
                           deadline=(today - timedelta(days=3)).isoformat()),
        ]
        previous = {"programs": [{"id": "older", "first_seen": "2026-01-01"}]}
        merged = run.merge(curated, auto, previous)
        self.assertFalse(run.merge(curated, auto[:2], {"programs": []})[0]["is_new"])  # first run: nothing new
        names = [p["name"] for p in merged]
        self.assertEqual(names.count("Storefront Improvement Program"), 1)  # duplicate of curated dropped
        self.assertIn("Brand new grant", names)
        self.assertNotIn("Long gone grant", names)
        closed = next(p for p in merged if p["name"] == "Just closed")
        self.assertEqual(closed["status"], "Closed")
        self.assertTrue(next(p for p in merged if p["name"] == "Brand new grant")["is_new"])

    def test_failed_source_keeps_last_run(self):
        prev = {"programs": [common.program(name="Kept grant", url="https://x/k", source="Grants.gov",
                                            level="Federal", type="Grant")], "sources": []}
        cfg = {"pages": [], "apis": {"grants_gov": True}}
        with mock.patch.object(grants_gov, "scrape", side_effect=RuntimeError("down")):
            found, status = run.run_sources(cfg, False, prev)
        self.assertEqual([p["name"] for p in found], ["Kept grant"])
        self.assertEqual(status[0]["status"], "failed")


class RealWorldFixes(unittest.TestCase):
    def test_generic_site_title_skipped(self):
        html = """<html><head><meta property="og:title" content="Storefront Improvement Program | Programs | City of Philadelphia"></head>
        <body><header><h1>City of Philadelphia</h1></header><main><h2>About</h2>
        <p>Storefront Improvement Program</p><ul><li>Get up to $15,000 in matching funds for your storefront.</li></ul></main></body></html>"""
        p = pages.parse_program_page(html, "https://www.phila.gov/programs/sip/", "Storefront", SRC)
        self.assertEqual(p["name"], "Storefront Improvement Program")
        self.assertEqual(p["amount_max"], 15000)
        self.assertTrue(p["amount_text"].startswith("Get up to"))

    def test_child_link_fallback(self):
        base = "https://www.phila.gov/services/tax-credits/business-tax-credits/"
        html = f"""<html><body><nav><a href="{base}job-creation-tax-credit/">Job Creation Tax Credit</a>
        <a href="https://www.phila.gov/services/tax-credits/resident-tax-credits/eitc/">EITC</a></nav>
        <main><div id="app"></div></main></body></html>"""
        src = dict(SRC, url=base, include=["credit"])
        links = pages.find_program_links(html, base, src)
        self.assertEqual([u for _, u in links], [base + "job-creation-tax-credit/"])

    def test_grants_gov_skips_research_grants(self):
        self.assertFalse(grants_gov.is_relevant({"title": "Cancer Trials (R01 Clinical Trial Required)", "agencyCode": "HHS-NIH11"}))
        self.assertFalse(grants_gov.is_relevant({"title": "Something (R21)", "agencyCode": "DOE"}))
        self.assertTrue(grants_gov.is_relevant({"title": "Rural Business Development Grants", "agencyCode": "USDA-RBCS"}))


if __name__ == "__main__":
    unittest.main()
