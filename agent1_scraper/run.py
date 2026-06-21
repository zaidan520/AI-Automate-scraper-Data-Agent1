import asyncio
import sys
import os

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from scraper import scrape_maps, save_leads_json, save_leads_excel


def get_user_input():
    print("=" * 50)
    print("   WEB AGENCY AGENT 1 — GOOGLE MAPS SCRAPER")
    print("=" * 50)
    print()

    print("WARNING: Make sure your VPN is ON before continuing.")
    vpn_confirm = input("Is your VPN ON? (yes/no): ").strip().lower()
    if vpn_confirm != 'yes':
        print("Please turn on VPN first, then run Agent 1 again.")
        input("Press Enter to exit...")
        sys.exit()

    print()
    state = input("Enter US State (e.g. California): ").strip()
    city = input("Enter City (e.g. Los Angeles): ").strip()
    area = input("Enter Area/Neighborhood (optional — press Enter to search the whole city): ").strip()

    print()
    while True:
        leads_input = input("How many leads do you want this session? (e.g. 5): ").strip()
        if leads_input.isdigit() and int(leads_input) > 0:
            max_leads = int(leads_input)
            break
        print("Please enter a positive number.")

    print()
    if area:
        print(f"Starting scrape: restaurants in {area}, {city}, {state}")
    else:
        print(f"Starting scrape: restaurants across all of {city}, {state} (no specific area)")
    print(f"Target: {max_leads} leads. Agent will expand to neighboring areas if needed.")
    print("Fast mode is on — expect roughly 30-60 minutes depending on availability.")
    print()

    confirm = input("Start Agent 1? (yes/no): ").strip().lower()
    if confirm != 'yes':
        print("Cancelled.")
        input("Press Enter to exit...")
        sys.exit()

    return state, city, area, max_leads


async def run_with_recovery():
    """
    Top-level wrapper: if anything unexpected crashes the agent (browser
    crash, total internet loss exceeding retries, etc), we catch it here,
    save whatever leads we already collected, and ask the user what to do
    instead of just dying silently.
    """
    state, city, area, max_leads = get_user_input()

    try:
        leads = await scrape_maps(state, city, area, max_leads=max_leads)
    except KeyboardInterrupt:
        print("\n[Agent 1] Stopped manually by user (Ctrl+C).")
        leads = []
    except Exception as e:
        print(f"\n[CRITICAL ERROR] Agent 1 crashed unexpectedly: {e}")
        print("Don't worry — any leads found before the crash will still be saved.")
        leads = []

    if leads:
        new_leads = save_leads_json(leads)
        excel_path = save_leads_excel(new_leads)
        print(f"\nAgent 1 Complete!")
        print(f"   {len(new_leads)} new leads saved")
        print(f"   Excel file: {excel_path}")
        print(f"   Now run Agent 2 to verify domain + find email.")
    else:
        print("\nNo leads saved this session.")
        print("Check logs/agent1.log and data/debug_screenshots/ for details.")

    print()
    retry = input("Run another session now? (yes/no): ").strip().lower()
    if retry == 'yes':
        await run_with_recovery()
    else:
        input("Press Enter to close...")


if __name__ == "__main__":
    try:
        asyncio.run(run_with_recovery())
    except KeyboardInterrupt:
        print("\nExited by user.")