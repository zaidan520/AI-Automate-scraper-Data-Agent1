# AI Web Agency — Lead Pipeline (Agent 1 + Agent 2)

## Folder Structure

```
project/
├── agent1_scraper/
│   ├── scraper.py              <- core scraping logic (Google Maps)
│   ├── run.py                  <- entry point, run this to start Agent 1
│   ├── config.py                <- timing, niche modes, expansion settings
│   ├── human_behavior.py       <- random delays, slow scroll, mouse move
│   └── test_card_detection.py  <- test on 2-3 listings before a full run
│
├── agent2_enricher/
│   ├── enricher.py              <- core enrichment logic (Google + FB/IG)
│   ├── run_agent2.py            <- entry point, run this to start Agent 2
│   ├── config.py                <- FB/IG visit caps, cooldown settings
│   ├── human_behavior.py        <- same random delay helpers, shared logic
│   └── test_enrich_one.py       <- test on 1-2 leads before a full run
│
├── data/                         <- created automatically, shared by both agents
│   ├── raw_leads.json           <- Agent 1's output (all leads, all days)
│   ├── leads_DDMMYYYY.xlsx       <- Agent 1's daily Excel export
│   ├── enriched_leads.json      <- Agent 2's output (emails, socials added)
│   ├── enriched_leads_DDMMYYYY.xlsx <- Agent 2's daily Excel export
│   └── debug_screenshots/       <- saved automatically when something fails
│
├── logs/                         <- created automatically
│   ├── agent1.log
│   └── agent2.log
│
└── requirements.txt

## Setup (once per PC)

```bash
pip install -r requirements.txt
playwright install chromium
```

## Daily Run Order

**Step 1 — Agent 1 (Google Maps scraper)**
```bash
cd agent1_scraper
python run.py
```
- Pick a niche (restaurants, plumbers, HVAC, dentists, etc.)
- Agent tells you the collection mode (no-website-only vs. collect-all)
- Enter state, city, and optionally a specific area
- Leave area blank to search the whole city
- Saves to `data/raw_leads.json` and `data/leads_<date>.xlsx`

**Step 2 — Agent 2 (Email/social enrichment)**
```bash
cd agent2_enricher
python run_agent2.py
```
- Reads only TODAY's leads from `raw_leads.json` by default
- Re-verifies website status via Google search
- Finds Facebook/Instagram pages via Google (not blind guessing)
- Visits them logged out, reads bio for email
- Backs off automatically if a login wall appears
- Saves to `data/enriched_leads.json` and `data/enriched_leads_<date>.xlsx`

## Before Trusting a Full Session

Always run the test script first on a new PC or after any code change:
```bash
cd agent1_scraper && python test_card_detection.py
cd agent2_enricher && python test_enrich_one.py
```

## Safety Notes

- Agent 1: keep VPN on, 3-7 second delays between actions, stays well under
  Google Maps' detection thresholds at 5-10 leads/day per machine.
- Agent 2: stays logged out of Facebook/Instagram always. Capped at 15
  visits per platform per session. If it hits a login wall, it stops
  using that platform for the rest of the session automatically — don't
  override this by running it back-to-back for hours.
- **Google CAPTCHA ("I'm not a robot" page)**: Both agents check for this
  on every Google page load. If it appears, the agent STOPS completely —
  it will not retry on its own. You'll see a clear message in the
  terminal asking you to solve the CAPTCHA manually in the visible
  Chrome window, then press Enter to let the agent continue. This is
  intentional: auto-retrying into a CAPTCHA wall makes the block last
  longer, not shorter. Don't walk away from a session for hours assuming
  it's still running — check back periodically in case it's paused
  waiting for you.
- Across 10 PCs: stagger your Agent 1 sessions through the day (each PC
  on its own VPN connection / time slot) rather than running all 10 at
  the exact same minute.