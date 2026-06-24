import asyncio
import sys
import os

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from enricher import run_agent2, save_enriched_json, save_enriched_excel


def get_user_input():
    print("=" * 50)
    print("   WEB AGENCY AGENT 2 — EMAIL & SOCIAL ENRICHMENT")
    print("=" * 50)
    print()
    print("This reads leads from data/raw_leads.json (saved by Agent 1)")
    print("and tries to find an email via Google re-check, then Facebook,")
    print("then Instagram — for leads that don't already have an email.")
    print()
    print("WARNING: Agent 2 visits Facebook and Instagram pages directly,")
    print("logged out. It backs off automatically if a login wall appears,")
    print("but please don't run it back-to-back for hours — Facebook/")
    print("Instagram detect automated browsing faster than Google Maps.")
    print()

    # BUG HISTORY: a real run hit an infinite "Please enter a positive
    # number" loop followed by EOFError. Root cause was NOT in the
    # enrichment logic at all — input() was receiving empty strings
    # repeatedly (most likely from a paste containing blank lines, or the
    # terminal/stdin not being a normal interactive session), and the old
    # while True loop had no limit and no EOFError handling, so it spun
    # forever and then crashed with a raw traceback once stdin ran dry.
    #
    # FIX: cap retries at 10 attempts with a clear message, and catch
    # EOFError specifically so a broken input stream exits cleanly with
    # an explanation instead of a confusing traceback.
    max_leads = None
    for attempt in range(10):
        try:
            leads_input = input("How many leads to process this session? (e.g. 15): ").strip()
        except EOFError:
            print()
            print("[ERROR] No input received from the terminal (EOF).")
            print("This usually means the script isn't running in a normal")
            print("interactive terminal, or something pasted blank lines.")
            print("Try running this script directly: python run_agent2.py")
            print("then type a number and press Enter — don't paste multiple lines.")
            input("Press Enter to exit...")
            sys.exit(1)

        if leads_input.isdigit() and int(leads_input) > 0:
            max_leads = int(leads_input)
            break
        print(f"Please enter a positive number. ({9 - attempt} attempts left)")

    if max_leads is None:
        print()
        print("[ERROR] Too many invalid attempts. Exiting.")
        input("Press Enter to exit...")
        sys.exit(1)

    print()
    try:
        scope = input("Process only TODAY's scraped leads? (yes/no — 'no' processes all pending history): ").strip().lower()
    except EOFError:
        scope = 'yes'  # safe default if stdin is broken at this point
    today_only = (scope != 'no')

    print()
    try:
        confirm = input("Start Agent 2? (yes/no): ").strip().lower()
    except EOFError:
        print("[ERROR] No input received. Exiting.")
        sys.exit(1)

    if confirm != 'yes':
        print("Cancelled.")
        input("Press Enter to exit...")
        sys.exit()

    return max_leads, today_only


async def main():
    max_leads, today_only = get_user_input()

    try:
        enriched = await run_agent2(max_leads_this_session=max_leads, today_only=today_only)
    except KeyboardInterrupt:
        print("\n[Agent 2] Stopped manually by user (Ctrl+C).")
        enriched = []
    except Exception as e:
        print(f"\n[CRITICAL ERROR] Agent 2 crashed unexpectedly: {e}")
        enriched = []

    if enriched:
        save_enriched_json(enriched)
        excel_path = save_enriched_excel(enriched)

        found_count = sum(1 for l in enriched if l.get('email'))
        review_count = sum(1 for l in enriched if l.get('needs_manual_review'))

        print(f"\nAgent 2 Complete!")
        print(f"   {len(enriched)} leads processed")
        print(f"   {found_count} emails found")
        print(f"   {review_count} flagged for manual review (website found on recheck)")
        print(f"   Excel file: {excel_path}")
        print(f"   Now run Agent 3 to draft personalized outreach emails.")
    else:
        print("\nNo leads enriched this session.")
        print("Check logs/agent2.log and data/debug_screenshots/ for details.")

    input("\nPress Enter to close...")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nExited by user.")