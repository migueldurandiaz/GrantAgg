# Small Business Funding Finder (Temple SBDC)

A self-updating list of grants, tax credits and forgivable loans for Philadelphia small businesses.

- **Every Monday**, a GitHub Action pulls each source, merges it with the hand-checked list, and saves `docs/programs.json`.
- **GitHub Pages** serves `docs/index.html`, a search page with filters by type, level, deadline and amount.
- It costs nothing and runs without anyone touching it.

## How it works

| Piece | What it does |
| --- | --- |
| `sources.yaml` | The pages and APIs to check. Add or remove sources here, no code needed. |
| `data/curated.yaml` | Hand-checked programs. Always shown, with a "Hand-checked" badge. |
| `scraper/pages.py` | Reads city/state listing pages, opens each program link, and pulls out amount, deadline and eligibility. |
| `scraper/grants_gov.py` | Federal grants open to businesses, from the Grants.gov API (no key). |
| `scraper/sbir.py` | Open SBIR/STTR solicitations, from the SBIR.gov API. |
| `scraper/run.py` | Runs everything, removes duplicates, marks programs Open/Closed/New, and writes `docs/programs.json`. |
| `.github/workflows/update.yml` | The weekly schedule. |

Safety rules built in:
- If a source fails (site down, redesign), its programs from last week stay up, and the Sources table on the site shows "Failed".
- Sources set to `follow: false` are only watched. When the page changes, the site flags "Page changed" so someone can look.
- Programs found by scrapers carry an "Auto-found" badge. Consultants should open the official link before advising a client.
- Programs drop off 30 days after their deadline. Auto-found programs not seen for 45 days are removed.

## Setup (about 10 minutes)

1. Create a new GitHub repository, for example `sbdc-funding-finder`. It can be public or private, but free GitHub Pages needs a public repo unless the account has a paid plan.
2. Upload everything in this folder to it, including the hidden `.github` folder. Either drag the files in on the GitHub website, or run:
   ```
   git init && git add . && git commit -m "Initial version"
   git branch -M main
   git remote add origin https://github.com/YOUR-USERNAME/sbdc-funding-finder.git
   git push -u origin main
   ```
3. **Turn on the site:** Settings → Pages → Source: *Deploy from a branch* → Branch `main`, folder `/docs` → Save.
4. **Allow the bot to save results:** Settings → Actions → General → Workflow permissions → *Read and write permissions* → Save.
5. **Run it once now:** Actions tab → "Weekly funding update" → *Run workflow*. It takes a few minutes. Then open `https://YOUR-USERNAME.github.io/sbdc-funding-finder/`.

## Keeping it accurate

- **After the first live run**, look at the Auto-found programs. If a source pulls in junk links, tighten its `include`/`exclude` words or add a `scope` CSS selector in `sources.yaml`.
- **Each January**, re-check `data/curated.yaml` (amounts, deadlines), and update the `checked:` dates.
- **When you confirm an auto-found program**, copy it into `curated.yaml` so it shows as hand-checked.
- Run the tests locally with `python -m unittest discover -s tests`. To rebuild the page without hitting the internet, run `python -m scraper.run --offline`.

## Local run

```
pip install -r requirements.txt
python -m scraper.run
cd docs && python -m http.server 8000   # open http://localhost:8000
```
