"""
QUICK TEST SCRIPT — tests Agent 2 on 1-2 leads using a single page,
matching the simplified one-page architecture of enricher.py.

Usage:
    cd agent2_enricher
    python test_enrich_one.py
"""
import asyncio
import urllib.request
from playwright.async_api import async_playwright
from enricher import enrich_lead, load_agent1_leads
from config import HEADLESS, SLOW_MO

CDP_URL = "http://localhost:9222"

async def main():
    leads = load_agent1_leads()
    if not leads:
        print("No leads found in data/raw_leads.json. Run Agent 1 first.")
        return

    candidates = [l for l in leads if not l.get('email') and not l.get('has_website')]
    if not candidates:
        print("No leads without email/website found to test on.")
        return

    test_leads = candidates[:2]
    print(f"Testing Agent 2 on {len(test_leads)} lead(s):")
    for l in test_leads:
        print(f"  - {l.get('name')} ({l.get('city')}, {l.get('state')})")
    print()

    session_state = {
        'fb_visits_used': 0,
        'ig_visits_used': 0,
        'fb_blocked': False,
        'ig_blocked': False,
    }

    def chrome_ready():
        try:
            urllib.request.urlopen(f"{CDP_URL}/json/version", timeout=2)
            return True
        except Exception:
            return False

    using_real_chrome = chrome_ready()
    print(f"Real Chrome on debug port: {using_real_chrome}")
    print()

    async with async_playwright() as p:
        if using_real_chrome:
            browser = await p.chromium.connect_over_cdp(CDP_URL)
            context = browser.contexts[0] if browser.contexts else await browser.new_context()
            owns = False
        else:
            browser = await p.chromium.launch(headless=HEADLESS, slow_mo=SLOW_MO)
            context = await browser.new_context()
            owns = True

        page = await context.new_page()

        for lead in test_leads:
            enriched, missing = await enrich_lead(page, lead, session_state)
            print(f"\n--- Result for {lead.get('name')} ---")
            print(f"  Email:        {enriched.get('email')}")
            print(f"  Email source: {enriched.get('email_source')}")
            print(f"  Facebook URL: {enriched.get('facebook_url')}")
            print(f"  Instagram URL:{enriched.get('instagram_url')}")
            print(f"  Phone:        {enriched.get('phone')}")
            print(f"  Website found on recheck: {enriched.get('website_reverify_has_site')}")
            print(f"  Missing info: {missing}")
            print()

        print("Test complete. Browser stays open 20s so you can inspect.")
        await asyncio.sleep(20)

        if owns:
            await browser.close()
        else:
            await page.close()

if __name__ == "__main__":
    asyncio.run(main())