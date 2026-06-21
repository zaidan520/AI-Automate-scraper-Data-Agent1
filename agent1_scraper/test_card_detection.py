# """
# QUICK TEST SCRIPT — verifies the card detection fix on just 2-3 listings
# without running a full 30-60 minute session. Run this first before trying
# a full Agent 1 session, to confirm the fix actually works on your machine.

# Usage:
#     cd agent1_scraper
#     python test_card_detection.py
# """
# import asyncio
# from playwright.async_api import async_playwright
# from scraper import open_listing_and_wait_for_panel, process_listing


# async def main():
#     query = "pearland houston texas restaurants"
#     print(f"Testing card detection on: {query}")
#     print("A Chrome window will open. Watch it carefully.\n")

#     async with async_playwright() as p:
#         browser = await p.chromium.launch(headless=False, slow_mo=30)
#         context = await browser.new_context(
#             viewport={'width': 1300, 'height': 800},
#             permissions=['clipboard-read', 'clipboard-write']
#         )
#         page = await context.new_page()

#         await page.goto(f"https://www.google.com/maps/search/{query.replace(' ', '+')}")
#         await page.wait_for_selector('[role="feed"]', timeout=20000)
#         await asyncio.sleep(3)

#         listings = await page.query_selector_all('[role="feed"] [role="article"]')
#         if not listings:
#             listings = await page.query_selector_all('[role="feed"] > div > div[jsaction]')
#         if not listings:
#             listings = await page.query_selector_all('[role="feed"] > div > div')

#         print(f"Found {len(listings)} listings. Testing first 3...\n")

#         for i, listing in enumerate(listings[:3]):
#             print(f"--- Testing listing {i} ---")
#             card = await open_listing_and_wait_for_panel(page, listing, debug_label=f"test_{i}")

#             if card:
#                 print(f"  SUCCESS: card detected!")
#                 details, is_lead = await process_listing(page, card, context, debug_label=f"test_{i}")
#                 print(f"  Name: {details.get('name')}")
#                 print(f"  Has website: {details.get('has_website')}")
#                 print(f"  Address: {details.get('address')}")
#                 print(f"  Phone: {details.get('phone')}")
#             else:
#                 print(f"  FAILED: card was never detected")
#                 print(f"  Check logs/agent1.log for the polling details")
#                 print(f"  Check data/debug_screenshots/ for a screenshot")

#             print()
#             await asyncio.sleep(2)

#         print("Test complete. Browser will stay open for 30 seconds so you can look around.")
#         await asyncio.sleep(30)
#         await browser.close()


# if __name__ == "__main__":
#     asyncio.run(main())



"""
QUICK TEST SCRIPT — verifies the card detection fix on just 2-3 listings
without running a full 30-60 minute session. Run this first before trying
a full Agent 1 session, to confirm the fix actually works on your machine.

Usage:
    cd agent1_scraper
    python test_card_detection.py
"""
import asyncio
from playwright.async_api import async_playwright
from scraper import open_listing_and_wait_for_panel, process_listing


async def main():
    query = "pearland houston texas restaurants"
    print(f"Testing card detection on: {query}")
    print("A Chrome window will open. Watch it carefully.\n")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False, slow_mo=30)
        context = await browser.new_context(
            viewport={'width': 1300, 'height': 800},
            permissions=['clipboard-read', 'clipboard-write']
        )
        page = await context.new_page()

        await page.goto(f"https://www.google.com/maps/search/{query.replace(' ', '+')}")
        await page.wait_for_selector('[role="feed"]', timeout=20000)
        await asyncio.sleep(3)

        listings = await page.query_selector_all('[role="feed"] [role="article"]')
        if not listings:
            listings = await page.query_selector_all('[role="feed"] > div > div[jsaction]')
        if not listings:
            listings = await page.query_selector_all('[role="feed"] > div > div')

        print(f"Found {len(listings)} listings. Testing first 3...\n")

        for i, listing in enumerate(listings[:3]):
            print(f"--- Testing listing {i} ---")
            card = await open_listing_and_wait_for_panel(page, listing, debug_label=f"test_{i}")

            if card:
                print(f"  SUCCESS: card detected!")
                details, is_lead = await process_listing(page, card, context, debug_label=f"test_{i}")
                print(f"  Name: {details.get('name')}")
                print(f"  Has website: {details.get('has_website')}")
                print(f"  Address: {details.get('address')}")
                print(f"  Phone: {details.get('phone')}")
            else:
                print(f"  FAILED: card was never detected")
                print(f"  Check logs/agent1.log for the polling details")
                print(f"  Check data/debug_screenshots/ for a screenshot")

            print()
            await asyncio.sleep(2)

        print("Test complete. Browser will stay open for 30 seconds so you can look around.")
        await asyncio.sleep(30)
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())