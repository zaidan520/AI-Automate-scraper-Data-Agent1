# import asyncio
# import random
# import re
# import json
# import logging
# import os
# import time
# import urllib.parse
# from datetime import datetime
# from playwright.async_api import async_playwright, TimeoutError as PWTimeout
# from human_behavior import random_wait, human_mouse_move
# from config import (
#     HEADLESS, SLOW_MO, MAX_INTERNET_RETRIES, RETRY_WAIT_SECONDS,
#     DEBUG_SCREENSHOTS, AGENT2_MAX_FB_VISITS_PER_SESSION,
#     AGENT2_MAX_IG_VISITS_PER_SESSION, AGENT2_COOLDOWN_AFTER_LOGIN_WALL_MINUTES,
#     AGENT2_MIN_DELAY, AGENT2_MAX_DELAY
# )

# os.makedirs('../logs', exist_ok=True)
# os.makedirs('../data/debug_screenshots', exist_ok=True)

# logging.basicConfig(
#     filename='../logs/agent2.log',
#     level=logging.INFO,
#     format='%(asctime)s - %(message)s'
# )

# EMAIL_REGEX = r'[\w.\-]+@[\w.\-]+\.\w{2,4}'


# def clean_name_for_search(raw_name: str) -> str:
#     """
#     Strips emoji, scissors ✂, registered/trademark symbols, and any other
#     non-ASCII noise from a business name before using it in a Google query.

#     Why this matters: Google search with "V S Hair Salon ✂ los angeles california"
#     (the raw Maps name, in double quotes) returns mismatched or zero results because
#     the emoji is treated as a literal search token. Removing non-word characters and
#     normalising whitespace gives Google the best chance of finding the right business.

#     We do NOT wrap the cleaned name in quotes here — that's the caller's choice.
#     Quoting a slightly-off name (e.g. "V S Hair Salon") still hurts recall;
#     callers should decide whether to quote based on context.
#     """
#     # Remove anything that isn't a plain letter, digit, space, apostrophe, or hyphen
#     cleaned = re.sub(r"[^\w\s'\-]", '', raw_name, flags=re.UNICODE)
#     # Collapse runs of whitespace left behind after stripping
#     cleaned = re.sub(r'\s+', ' ', cleaned).strip()
#     return cleaned
# DIRECTORY_DOMAINS = ['yelp.com', 'tripadvisor.com', 'facebook.com', 'instagram.com',
#                       'doordash.com', 'grubhub.com', 'ubereats.com', 'google.com',
#                       'zomato.com', 'opentable.com', 'goo.gl', 'linktr.ee']
# DOMAIN_TEXT_REGEX = r'\b[a-zA-Z0-9-]+\.(?:com|net|org|co|io|menu|restaurant)\b'

# # Phrases that indicate Facebook/Instagram served a login wall instead of
# # the actual page content. Checked on EVERY direct visit before we try to
# # read anything else. This is the single most important safety check in
# # this whole file — if we don't catch this, we risk hammering a wall
# # repeatedly, which is what gets IPs flagged.

# # Signals that Google has served a CAPTCHA / "unusual traffic" wall instead
# # of real search results. Checked after EVERY Google search call (the
# # reverify_website and find_social_url functions both hit Google). This is
# # the most important new safety check in this file — without it, the agent
# # would keep reading garbage off the CAPTCHA page and may auto-retry
# # straight into the wall, making the block worse instead of clearing it.
# GOOGLE_CAPTCHA_SIGNALS = [
#     "our systems have detected unusual traffic",
#     "i'm not a robot",
#     "/sorry/index",  # appears in the URL itself when redirected
# ]


# async def is_google_captcha(page):
#     """
#     Checks both the page URL and visible text for Google's CAPTCHA wall.
#     Checking the URL first is cheap and catches the redirect immediately
#     (google.com/sorry/index?continue=...), before even trying to read text.
#     """
#     try:
#         if "/sorry/index" in page.url:
#             return True
#     except Exception:
#         pass

#     try:
#         page_text = (await page.inner_text('body')).lower()
#     except Exception:
#         return False

#     return any(signal in page_text for signal in GOOGLE_CAPTCHA_SIGNALS)


# async def wait_for_human_to_solve_captcha(page):
#     """
#     Genuinely halts the agent — no auto-retry, no timeout, no guessing.
#     Waits for the human to press Enter after solving the CAPTCHA manually
#     in the visible browser window, WITHOUT blocking the asyncio event loop.

#     BUG HISTORY: the original version called input() directly inside this
#     async function. input() is a SYNCHRONOUS, blocking call — while it's
#     waiting, the entire asyncio event loop is frozen, including
#     Playwright's background message-pump task that keeps the connection
#     to the browser process alive. A CAPTCHA can easily take 10-30+ real
#     seconds to solve by hand. On Windows specifically, freezing the event
#     loop for that long caused the underlying browser connection to die
#     silently — confirmed by the real log: every action immediately BEFORE
#     the freeze worked, and the very next page.goto() call afterward
#     (visiting Facebook) failed with "Target page, context or browser has
#     been closed" on all 3 retry attempts. The freeze, not the FB visit
#     itself, was the actual failure.

#     FIX: run input() in a separate thread via asyncio's executor, and
#     `await` that thread's result. This keeps the event loop running
#     normally — Playwright's background tasks keep functioning — while
#     still genuinely blocking progress until Enter is pressed.
#     """
#     print()
#     print("=" * 60)
#     print("  GOOGLE CAPTCHA DETECTED — AGENT PAUSED")
#     print("=" * 60)
#     print("  Google is showing a 'I'm not a robot' / unusual traffic page.")
#     print("  The agent has STOPPED. It will NOT retry automatically —")
#     print("  retrying right now would only make the block worse.")
#     print()
#     print("  What to do:")
#     print("  1. Look at the Chrome window the agent opened.")
#     print("  2. Solve the CAPTCHA manually (check the box / select images).")
#     print("  3. Once the real Google page loads normally, come back here.")
#     print("  4. Press Enter below to let the agent continue.")
#     print("=" * 60)

#     loop = asyncio.get_event_loop()
#     await loop.run_in_executor(
#         None,
#         input,
#         "  Press Enter once the CAPTCHA is solved and the page looks normal... "
#     )

#     print("  Resuming...")
#     print()
#     logging.warning("CAPTCHA hit — paused for human, resumed after manual solve.")
#     # Small settle delay after resuming, so the very next action doesn't
#     # fire the instant Enter is pressed.
#     await asyncio.sleep(2)


# # ---------------------------------------------------------------------------
# # SAFE NAVIGATION — same retry pattern as Agent 1's safe_goto
# # ---------------------------------------------------------------------------
# async def safe_goto(page, url, retries=MAX_INTERNET_RETRIES, check_captcha=False,
#                     wait_until='domcontentloaded', extra_wait=2.0):
#     """
#     Navigate to a URL safely with retries.

#     wait_until='domcontentloaded'  — fires as soon as the HTML is parsed,
#         before images/scripts finish loading. This is what we want for
#         Facebook and Instagram: the Intro card text is in the initial HTML,
#         NOT loaded by a secondary XHR. Using 'load' or 'networkidle' makes
#         Playwright wait for every ad pixel and analytics script to finish —
#         Facebook never fully satisfies that, so the page times out and gets
#         killed, which was the [FATAL] crash seen in logs.

#     extra_wait  — seconds to sleep after navigation before the caller reads
#         the page. Gives React/Vue time to render dynamic content that arrives
#         just after DOMContentLoaded. 2s is enough for Facebook's Intro card;
#         callers that need more (e.g. after popup dismiss) pass a higher value.

#     check_captcha=True should only be passed for Google search URLs.
#     """
#     for attempt in range(1, retries + 1):
#         try:
#             await page.goto(url, timeout=30000, wait_until=wait_until)
#             # Breathe — let the page settle after initial parse
#             if extra_wait > 0:
#                 await asyncio.sleep(extra_wait)

#             if check_captcha and await is_google_captcha(page):
#                 await wait_for_human_to_solve_captcha(page)
#                 await page.goto(url, timeout=30000, wait_until=wait_until)
#                 await asyncio.sleep(extra_wait)
#                 if await is_google_captcha(page):
#                     print("  [CAPTCHA] Still showing after solve attempt. Pausing again.")
#                     await wait_for_human_to_solve_captcha(page)
#                     await page.goto(url, timeout=30000, wait_until=wait_until)
#                     await asyncio.sleep(extra_wait)

#             return True
#         except Exception as e:
#             err_str = str(e)
#             if "has been closed" in err_str or "Target page, context or browser has been closed" in err_str:
#                 print(f"  [FATAL] Page/context/browser was closed unexpectedly "
#                       f"(attempt {attempt}/{retries}). This page object can't "
#                       f"recover — the browser connection itself is gone.")
#                 logging.error(f"Page closed unexpectedly on goto({url}): {e}")
#                 return False
#             print(f"  [NETWORK ERROR] attempt {attempt}/{retries}: {e}")
#             logging.error(f"goto failed attempt {attempt}: {e}")
#             await asyncio.sleep(RETRY_WAIT_SECONDS)
#     return False


# # ---------------------------------------------------------------------------
# # STEP 1 — RE-VERIFY WEBSITE STATUS VIA GOOGLE SEARCH
# # ---------------------------------------------------------------------------
# async def reverify_website(page, business_name, city, state):
#     """
#     Independent second opinion on whether this business has a website,
#     using a plain Google search instead of re-visiting Google Maps.

#     NOW ALSO: scrapes the Knowledge Panel "Profiles" section on the same
#     page — the Instagram/Facebook/TikTok buttons Google shows on the right
#     sidebar. This means one Google search does the job of three.

#     QUERY FORMAT — confirmed via real screenshot: "{name} {city}" alone
#     (NO state) is what reliably triggers Google's Knowledge Panel with
#     the Profiles row. Adding the state name dilutes the query enough that
#     Google often falls back to plain web results instead of recognizing
#     it as a specific local business lookup — the panel either doesn't
#     appear at all, or appears for a less specific/wrong match. state is
#     still accepted as a parameter (kept for compatibility with callers)
#     but must never be added to the search string itself.

#     Returns (has_website: bool, domain_found: str or None, profiles: dict)
#     profiles is a dict like {'facebook': url, 'instagram': url} — empty if
#     the Knowledge Panel didn't show profile links for this business.
#     """
#     clean_name = clean_name_for_search(business_name)
#     query = f'{clean_name} {city}'  # name + city ONLY — no state, see docstring
#     search_url = f"https://www.google.com/search?q={urllib.parse.quote(query)}"

#     ok = await safe_goto(page, search_url, check_captcha=True)
#     if not ok:
#         logging.warning(f"Could not load Google search for re-verify: {business_name}")
#         return False, None, {}

#     await random_wait(2, 4)

#     # Grab Knowledge Panel profile links while we're already on this page —
#     # no extra search needed for Facebook/Instagram.
#     profiles = await scrape_knowledge_panel_profiles(page)
#     if profiles:
#         found = ', '.join(f"{k}: {v}" for k, v in profiles.items())
#         print(f"    [KP] Knowledge Panel profiles found: {found}")

#     try:
#         body_text = await page.inner_text('body')
#     except Exception:
#         body_text = ""

#     domain_candidates = re.findall(DOMAIN_TEXT_REGEX, body_text, re.IGNORECASE)
#     real_domains = [d for d in domain_candidates
#                     if not any(dir_d in d.lower() for dir_d in DIRECTORY_DOMAINS)]

#     if real_domains:
#         return True, real_domains[0], profiles
#     return False, None, profiles


# async def click_knowledge_panel_profile_button(page, platform):
#     """
#     Finds and CLICKS the actual Facebook/Instagram profile button in the
#     Google Knowledge Panel (the "Profiles" row — see the real screenshot
#     this was built from), then reads the resulting address bar URL.

#     This is the approach you described directly: don't extract and parse
#     raw href attributes (which can be wrapped in google.com/url redirects,
#     tracking params, or other noise) — just click the button like a human
#     would, let the browser actually navigate, and read page.url for the
#     real, final, resolved destination. Chrome resolves the click target
#     itself; we don't have to.

#     Returns the resolved URL string, or None if no such button exists on
#     this page (common for smaller businesses with no Knowledge Panel).
#     """
#     label_text = platform  # "facebook" or "instagram"

#     button = None
#     try:
#         # Google renders each profile icon as an <a> whose visible text or
#         # aria-label is exactly the platform name ("Facebook", "Instagram").
#         # This matches what's visible in the actual Knowledge Panel screenshot.
#         candidates = await page.query_selector_all('a')
#         for el in candidates:
#             try:
#                 text = (await el.inner_text() or "").strip().lower()
#             except Exception:
#                 text = ""
#             if text == label_text:
#                 button = el
#                 break
#             aria = (await el.get_attribute('aria-label') or "").strip().lower()
#             if aria == label_text:
#                 button = el
#                 break
#     except Exception as e:
#         logging.warning(f"Error searching for {platform} button: {e}")
#         return None

#     if not button:
#         return None

#     print(f"    [PANEL] Found {platform.title()} button in Knowledge Panel. Clicking it...")

#     # Click and wait for actual navigation, exactly like a human clicking
#     # the button would. This may open the destination in the SAME tab
#     # (Google's panel links usually do) — we capture the resolved URL
#     # straight from the address bar afterward.
#     try:
#         async with page.expect_navigation(timeout=10000):
#             await button.click()
#     except Exception:
#         # Some Knowledge Panel links open via JS without a full navigation
#         # event Playwright can wait on cleanly. Give it a moment, then
#         # just check the URL directly — if it changed, the click worked.
#         await asyncio.sleep(2)

#     resolved_url = page.url
#     if f'{platform}.com' in resolved_url.lower():
#         print(f"    [PANEL] Resolved {platform.title()} URL from address bar: {resolved_url}")
#         return resolved_url

#     # Click didn't actually navigate to the platform (e.g. it opened a
#     # Google interstitial or did nothing) — treat as not found rather
#     # than guessing.
#     logging.warning(f"{platform} button click did not resolve to a {platform}.com URL. "
#                      f"Address bar showed: {resolved_url}")
#     return None


# async def scrape_knowledge_panel_profiles(page) -> dict:
#     """
#     After a Google search returns a Knowledge Panel with a Profiles row,
#     clicks the Facebook/Instagram buttons one at a time and reads the
#     resolved address-bar URL after each click — see
#     click_knowledge_panel_profile_button for the full reasoning.

#     IMPORTANT: clicking navigates the page itself, so after checking a
#     platform we must navigate BACK to the search results before checking
#     the next platform, or the second click will have nothing to click on.

#     Returns a dict like:
#         {'facebook': 'https://facebook.com/sofrehpersian',
#          'instagram': 'https://instagram.com/sofrehpersian'}
#     Any platform not found is simply absent from the dict.
#     """
#     profiles = {}
#     search_results_url = page.url  # remember where we started, to navigate back

#     for platform in ('facebook', 'instagram'):
#         resolved = await click_knowledge_panel_profile_button(page, platform)
#         if resolved:
#             profiles[platform] = resolved.split('?')[0].split('&')[0]

#         # Navigate back to the search results so the next platform's
#         # button is available to click. Only needed if we actually
#         # navigated away (resolved is not None) or might have.
#         try:
#             await safe_goto(page, search_results_url, check_captcha=True)
#             await random_wait(1, 2)
#         except Exception:
#             pass

#     return profiles



# async def find_social_url(page, business_name, city, platform):
#     """
#     Fallback path, used only when reverify_website's Knowledge Panel scrape
#     (scrape_knowledge_panel_profiles) didn't already provide this
#     platform's link. Runs a platform-specific search and scans the
#     results list for a matching link.
#     """
#     clean_name = clean_name_for_search(business_name)
#     query = f'{clean_name} {city} {platform}'
#     search_url = f"https://www.google.com/search?q={urllib.parse.quote(query)}"

#     ok = await safe_goto(page, search_url, check_captcha=True)
#     if not ok:
#         return None

#     await random_wait(2, 4)

#     return await _scan_result_links_for_platform(page, platform)


# async def _scan_result_links_for_platform(page, platform):
#     """
#     Fallback path: scans the already-loaded results page (no new search,
#     no new page load) for any link pointing to the platform's domain.
#     Used only when the Knowledge Panel didn't already give us this
#     platform's link.
#     """
#     try:
#         links = await page.eval_on_selector_all(
#             'a',
#             """(elements, platform) => elements
#                 .map(e => e.href)
#                 .filter(href => href && (href.includes(platform + '.com') || href.includes('google.com/url')))
#             """,
#             platform
#         )
#     except Exception:
#         links = []

#     for link in links:
#         resolved = unwrap_and_clean(link, platform)
#         if resolved:
#             return resolved
#     return None


# def unwrap_and_clean(link, platform):
#     """
#     Unwraps a Google /url?q=... redirect if present, validates the result
#     is actually hosted on the target platform's domain (not just a
#     substring match anywhere in the URL), strips tracking params, and
#     rejects generic non-profile paths like /login or /help.
#     """
#     if 'google.com/url' in link:
#         try:
#             qs = urllib.parse.urlparse(link).query
#             params = urllib.parse.parse_qs(qs)
#             real = params.get('q', [None])[0]
#             link = real
#         except Exception:
#             return None

#     if not link:
#         return None

#     try:
#         host = urllib.parse.urlparse(link).netloc.lower()
#     except Exception:
#         return None

#     if not (host.endswith(f'{platform}.com') or host == f'{platform}.com'):
#         return None

#     if any(bad in link for bad in ['/login', '/help', '/policies', '/legal',
#                                       f'{platform}.com/share', f'{platform}.com/sharer']):
#         return None

#     return link.split('?')[0].split('&')[0]


# # ---------------------------------------------------------------------------
# # LOGIN WALL DETECTION — the critical safety check
# # ---------------------------------------------------------------------------
# async def is_login_wall(page, platform='generic'):
#     """
#     Returns True only when the page is a FULL login wall — i.e. the business
#     content is NOT accessible without logging in.

#     Facebook always shows a login bar at the top of public pages (email/phone
#     + password fields in the header). This is NOT a login wall — the page
#     content is still there. We must not treat it as one or we'll back off on
#     every single Facebook visit.

#     The reliable signal for a true Facebook wall is the ABSENCE of the page's
#     timeline/bio content combined with the presence of wall phrases.  For
#     Instagram, the modal popup is a genuine wall since it blocks all content.
#     """
#     try:
#         page_text = (await page.inner_text('body')).lower()
#     except Exception:
#         return False

#     # Phrases that only appear on a genuine full-page login wall (not just
#     # the persistent top login bar that Facebook shows on all public pages).
#     FB_HARD_WALL_SIGNALS = [
#         "you must log in to continue",
#         "log in to see more from",
#         "this content isn't available",
#         "to see more from",
#         "see more of",         # "See more of [Page] on Facebook. Log In."
#         "log in or create",
#     ]

#     IG_WALL_SIGNALS = [
#         "sign up to see photos", "sign up to see", "sign in to instagram",
#         "sign up for instagram", "log in to instagram",
#         "to see photos and videos", "see instagram photos",
#         "join instagram to", "log in • instagram",
#     ]

#     GENERIC_WALL_SIGNALS = [
#         "log in to continue", "you must log in", "log into facebook",
#         "log in or sign up", "create new account",
#     ]

#     if platform == 'facebook':
#         signals = FB_HARD_WALL_SIGNALS
#     elif platform == 'instagram':
#         signals = IG_WALL_SIGNALS
#     else:
#         signals = GENERIC_WALL_SIGNALS

#     return any(signal in page_text for signal in signals)


# # ---------------------------------------------------------------------------
# # STEP 3 — VISIT FACEBOOK PAGE DIRECTLY, LOGGED OUT, READ BIO FOR EMAIL
# # ---------------------------------------------------------------------------
# async def _dismiss_facebook_popup(page):
#     """
#     Dismiss the Facebook login popup/modal that appears over public pages.
#     Tries Escape first, then looks for a close button by multiple selectors
#     Facebook uses (they change these frequently). Waits a beat after each
#     attempt so the DOM settles before the caller reads page content.
#     """
#     try:
#         await page.keyboard.press('Escape')
#         await asyncio.sleep(1.0)
#     except Exception:
#         pass

#     # Facebook renders the close button with several different aria-labels
#     # depending on the page type and A/B test bucket the user is in.
#     close_selectors = [
#         '[aria-label="Close"]',
#         'div[aria-label="Close"]',
#         '[data-testid="dialog-close-button"]',
#         'div[role="button"][tabindex="0"] svg',   # generic X icon button
#     ]
#     for sel in close_selectors:
#         try:
#             btn = await page.query_selector(sel)
#             if btn:
#                 await btn.click()
#                 await asyncio.sleep(0.8)
#                 break
#         except Exception:
#             continue

#     # Final settle — give React time to re-render the page without the modal
#     await asyncio.sleep(1.2)


# async def _resolve_facebook_page_url(page, fb_url):
#     """
#     Previously this tried to redirect /people/<username>/<id>/ URLs to
#     facebook.com/<username> — but that redirect attempt itself was crashing
#     because page.goto() with a short timeout was failing on Facebook's slow
#     load and throwing an exception that killed the page.

#     Reality check from actual screenshots: the /people/ URL DOES load the
#     business page with the full Intro card showing email, phone, address.
#     There is no need to redirect. Just stay on the page that already loaded.

#     This function now only does one thing: if we somehow ended up with a
#     truly empty or invalid URL, return the original. Otherwise return as-is.
#     """
#     return fb_url


# async def extract_email_from_facebook(page, fb_url, session_state):
#     """
#     Opens Facebook in a NEW TAB so the Google page is never navigated away
#     from. Reads the Intro card, closes the tab, returns results.
#     Returns (email: str or None, hit_login_wall: bool, phone: str or None)
#     """
#     if session_state.get('fb_blocked'):
#         return None, True, None

#     if session_state['fb_visits_used'] >= AGENT2_MAX_FB_VISITS_PER_SESSION:
#         print(f"    [FB] Session cap reached ({AGENT2_MAX_FB_VISITS_PER_SESSION} visits). Skipping.")
#         return None, False, None

#     fb_tab = None
#     try:
#         # Open a brand new tab in the same context — Google page stays untouched
#         fb_tab = await page.context.new_page()

#         ok = await safe_goto(fb_tab, fb_url, retries=3,
#                              wait_until='domcontentloaded', extra_wait=0)
#         session_state['fb_visits_used'] += 1

#         if not ok:
#             return None, False, None

#         print(f"    [FB] Tab open — waiting 10 seconds for Intro card to render...")
#         await asyncio.sleep(10)

#         await _dismiss_facebook_popup(fb_tab)
#         print(f"    [FB] Reading page content...")

#         if await is_login_wall(fb_tab, platform='facebook'):
#             print(f"    [FB] LOGIN WALL detected. Backing off Facebook for this session.")
#             logging.warning(f"Facebook login wall hit on {fb_url}.")
#             session_state['fb_blocked'] = True
#             return None, True, None

#         email_found, phone_found = await _scan_page_for_contact_info(fb_tab)

#         if email_found:
#             print(f"    [FB] Email found on main page: {email_found}")
#             return email_found, False, phone_found

#         # Try /about tab as fallback
#         parsed = urllib.parse.urlparse(fb_url)
#         path_parts = [p for p in parsed.path.strip('/').split('/') if p]
#         page_root_path = '/' + path_parts[0] if path_parts else '/'
#         page_root_url = f"{parsed.scheme}://{parsed.netloc}{page_root_path}"
#         about_url = page_root_url.rstrip('/') + '/about'
#         print(f"    [FB] No email on main page. Trying About tab: {about_url}")

#         ok = await safe_goto(fb_tab, about_url, retries=2,
#                              wait_until='domcontentloaded', extra_wait=0)
#         session_state['fb_visits_used'] += 1

#         if not ok:
#             return None, False, phone_found

#         print(f"    [FB] About tab — waiting 10 seconds...")
#         await asyncio.sleep(10)
#         await _dismiss_facebook_popup(fb_tab)
#         print(f"    [FB] Reading About tab content...")

#         if await is_login_wall(fb_tab, platform='facebook'):
#             print(f"    [FB] LOGIN WALL on About tab. Backing off.")
#             session_state['fb_blocked'] = True
#             return None, True, phone_found

#         email_found2, phone_found2 = await _scan_page_for_contact_info(fb_tab)
#         if email_found2:
#             print(f"    [FB] Email found on About tab: {email_found2}")
#         return email_found2, False, (phone_found2 or phone_found)

#     except Exception as e:
#         print(f"    [FB] Error: {e}")
#         return None, False, None
#     finally:
#         # Always close the FB tab — Google page stays open and unaffected
#         if fb_tab:
#             try:
#                 await fb_tab.close()
#             except Exception:
#                 pass


# async def _scan_page_for_contact_info(page):
#     """
#     Shared helper: reads the current page's full text and pulls out the
#     first real email and first phone-shaped string. Used by both the
#     main FB page check and the /about fallback, so the regex logic only
#     lives in one place.
#     """
#     try:
#         page_text = await page.inner_text('body')
#     except Exception:
#         page_text = ""

#     emails = re.findall(EMAIL_REGEX, page_text)
#     real_emails = [e for e in emails if not e.lower().endswith(('@facebook.com', '@instagram.com'))]
#     email_found = real_emails[0] if real_emails else None

#     phone_found = None
#     phone_match = re.search(r'(\+?\d[\d\-\s()]{8,}\d)', page_text)
#     if phone_match:
#         candidate = phone_match.group(1).strip()
#         digit_count = len(re.sub(r'\D', '', candidate))
#         if 7 <= digit_count <= 15:
#             phone_found = candidate

#     return email_found, phone_found


# # ---------------------------------------------------------------------------
# # STEP 4 — VISIT INSTAGRAM PAGE DIRECTLY, LOGGED OUT, READ BIO FOR EMAIL
# # ---------------------------------------------------------------------------
# async def extract_email_from_instagram(page, ig_url, session_state):
#     """
#     Opens Instagram in a NEW TAB so the Google page is never navigated away.
#     Reads the bio for an email, closes the tab, returns results.
#     Returns (email: str or None, hit_login_wall: bool)
#     """
#     if session_state.get('ig_blocked'):
#         return None, True

#     if session_state['ig_visits_used'] >= AGENT2_MAX_IG_VISITS_PER_SESSION:
#         print(f"    [IG] Session cap reached ({AGENT2_MAX_IG_VISITS_PER_SESSION} visits). Skipping.")
#         return None, False

#     ig_tab = None
#     try:
#         ig_tab = await page.context.new_page()

#         ok = await safe_goto(ig_tab, ig_url, retries=3,
#                              wait_until='domcontentloaded', extra_wait=0)
#         session_state['ig_visits_used'] += 1

#         if not ok:
#             return None, False

#         print(f"    [IG] Tab open — waiting 10 seconds for content to render...")
#         await asyncio.sleep(10)

#         try:
#             await ig_tab.keyboard.press('Escape')
#             await asyncio.sleep(1.5)
#         except Exception:
#             pass

#         try:
#             close_btn = await ig_tab.query_selector('[aria-label="Close"]')
#             if close_btn:
#                 await close_btn.click()
#                 await asyncio.sleep(1.5)
#         except Exception:
#             pass

#         print(f"    [IG] Reading page content...")

#         if await is_login_wall(ig_tab, platform='instagram'):
#             print(f"    [IG] LOGIN WALL detected. Backing off Instagram for this session.")
#             logging.warning(f"Instagram login wall hit on {ig_url}.")
#             session_state['ig_blocked'] = True
#             return None, True

#         try:
#             page_text = await ig_tab.inner_text('body')
#         except Exception:
#             page_text = ""

#         emails = re.findall(EMAIL_REGEX, page_text)
#         real_emails = [e for e in emails if not e.lower().endswith('@instagram.com')]

#         if real_emails:
#             print(f"    [IG] Email found: {real_emails[0]}")
#             return real_emails[0], False
#         return None, False

#     except Exception as e:
#         print(f"    [IG] Error: {e}")
#         return None, False
#     finally:
#         if ig_tab:
#             try:
#                 await ig_tab.close()
#             except Exception:
#                 pass


# # ---------------------------------------------------------------------------
# # MAIN PER-LEAD ENRICHMENT — matches your flowchart exactly
# # ---------------------------------------------------------------------------
# async def enrich_lead(page, lead, session_state):
#     """
#     Runs the full enrichment flow for one lead using a SINGLE page:
#       1. Google search → re-verify website + grab Knowledge Panel FB/IG links
#       2. Navigate same page to Facebook → dismiss popup → read Intro card
#       3. Navigate same page to Instagram → dismiss popup → read bio
#       4. Return enriched lead dict

#     One page, one context, one Chrome session — no isolated contexts,
#     no separate browser, no bot-detection risk from cookie-free contexts.
#     """
#     name = lead.get('name')
#     city = lead.get('city', '')
#     state = lead.get('state', '')

#     print(f"\n[Agent 2] Enriching: {name}")
#     enriched = dict(lead)
#     missing_info = []

#     # STEP 1 — Google search: re-verify website + grab Knowledge Panel links
#     has_site_recheck, domain_recheck, kp_profiles = await reverify_website(page, name, city, state)
#     enriched['website_reverify_has_site'] = has_site_recheck
#     enriched['website_reverify_domain'] = domain_recheck

#     if has_site_recheck:
#         print(f"    [RECHECK] Website found on Google re-check: {domain_recheck} "
#               f"-> flagging for manual review, NOT discarding (Agent 1 may have missed it)")
#         enriched['needs_manual_review'] = True
#         missing_info.append(f"Possible website found on recheck: {domain_recheck}")
#     else:
#         enriched['needs_manual_review'] = False

#     if enriched.get('email'):
#         print(f"    [SKIP SOCIAL] Email already present from Agent 1: {enriched['email']}")
#         enriched['email_source'] = 'agent1_maps_overview'
#         return enriched, missing_info

#     email_found = None
#     email_source = None

#     # STEP 2 — Facebook (same page navigates directly to FB)
#     if kp_profiles.get('facebook'):
#         fb_url = kp_profiles['facebook']
#         print(f"    [FB] Using Knowledge Panel link (no extra search needed): {fb_url}")
#     else:
#         fb_url = await find_social_url(page, name, city, "facebook")
#     enriched['facebook_url'] = fb_url

#     if fb_url:
#         print(f"    [FB] Found page: {fb_url}")
#         email, login_wall_hit, fb_phone = await extract_email_from_facebook(page, fb_url, session_state)
#         if email:
#             email_found = email
#             email_source = 'facebook_bio'
#         elif login_wall_hit:
#             missing_info.append("Facebook check skipped — login wall hit this session")
#         else:
#             missing_info.append("No email found on Facebook page")

#         if fb_phone and not enriched.get('phone'):
#             enriched['phone'] = fb_phone
#             print(f"    [FB] Bonus: filled in missing phone from Facebook: {fb_phone}")
#     else:
#         missing_info.append("No Facebook page found via Google search")

#     # STEP 3 — Instagram (same page navigates to IG)
#     if not email_found:
#         if kp_profiles.get('instagram'):
#             ig_url = kp_profiles['instagram']
#             print(f"    [IG] Using Knowledge Panel link (no extra search needed): {ig_url}")
#         else:
#             ig_url = await find_social_url(page, name, city, "instagram")
#         enriched['instagram_url'] = ig_url

#         if ig_url:
#             print(f"    [IG] Found page: {ig_url}")
#             email, login_wall_hit = await extract_email_from_instagram(page, ig_url, session_state)
#             if email:
#                 email_found = email
#                 email_source = 'instagram_bio'
#             elif login_wall_hit:
#                 missing_info.append("Instagram check skipped — login wall hit this session")
#             else:
#                 missing_info.append("No email found on Instagram page")
#         else:
#             missing_info.append("No Instagram page found via Google search")
#     else:
#         enriched['instagram_url'] = None

#     enriched['missing_info'] = missing_info
#     enriched['enriched_at'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

#     return enriched, missing_info


# # ---------------------------------------------------------------------------
# # LOAD AGENT 1's OUTPUT
# # ---------------------------------------------------------------------------
# def load_agent1_leads(today_only=True):
#     """
#     today_only=True (default): only returns leads where scraped_at's date
#     matches today's date. This matters because raw_leads.json accumulates
#     across every day Agent 1 has ever run — without this filter, Agent 2
#     would re-scan your entire lead history every session, which wastes
#     time and risks re-processing leads that already failed enrichment
#     days ago for a reason that hasn't changed (e.g. no FB/IG page exists).

#     Pass today_only=False if you deliberately want to catch up on older
#     leads that were never enriched (e.g. you skipped Agent 2 for a few
#     days and want to clear the backlog in one run).
#     """
#     path = '../data/raw_leads.json'
#     if not os.path.exists(path):
#         print(f"[Agent 2] No raw_leads.json found at {path}. Run Agent 1 first.")
#         return []
#     with open(path, 'r', encoding='utf-8') as f:
#         all_leads = json.load(f)

#     if not today_only:
#         return all_leads

#     today_str = datetime.now().strftime('%Y-%m-%d')
#     todays_leads = [l for l in all_leads
#                      if (l.get('scraped_at') or '').startswith(today_str)]

#     print(f"[Agent 2] {len(all_leads)} total leads in raw_leads.json, "
#           f"{len(todays_leads)} scraped today ({today_str}) — using today's only.")
#     return todays_leads


# def load_already_enriched_keys():
#     path = '../data/enriched_leads.json'
#     if not os.path.exists(path):
#         return set()
#     with open(path, 'r', encoding='utf-8') as f:
#         try:
#             existing = json.load(f)
#         except json.JSONDecodeError:
#             return set()
#     return {(l.get('name', '').strip().lower(), l.get('city', '').strip().lower())
#             for l in existing}


# # ---------------------------------------------------------------------------
# # SAVE ENRICHED OUTPUT
# # ---------------------------------------------------------------------------
# def save_enriched_json(new_enriched: list):
#     os.makedirs('../data', exist_ok=True)
#     path = '../data/enriched_leads.json'

#     existing = []
#     if os.path.exists(path):
#         with open(path, 'r', encoding='utf-8') as f:
#             try:
#                 existing = json.load(f)
#             except json.JSONDecodeError:
#                 existing = []

#     existing.extend(new_enriched)
#     with open(path, 'w', encoding='utf-8') as f:
#         json.dump(existing, f, indent=2, ensure_ascii=False)

#     print(f"[Agent 2] Saved {len(new_enriched)} enriched leads to {path}")
#     return new_enriched


# def save_enriched_excel(leads: list):
#     from openpyxl import Workbook, load_workbook
#     os.makedirs('../data', exist_ok=True)

#     today = datetime.now().strftime('%d%m%Y')
#     output_path = f'../data/enriched_leads_{today}.xlsx'

#     headers = ['Name', 'Niche', 'Address', 'Phone', 'Email', 'Email Source',
#                'Facebook URL', 'Instagram URL', 'City', 'State',
#                'Website Recheck Found?', 'Recheck Domain', 'Needs Manual Review',
#                'Missing Info', 'Lead Score', 'Enriched At']

#     if os.path.exists(output_path):
#         wb = load_workbook(output_path)
#         ws = wb.active
#     else:
#         wb = Workbook()
#         ws = wb.active
#         ws.title = "Enriched Leads"
#         ws.append(headers)

#     for l in leads:
#         ws.append([
#             l.get('name'), l.get('niche'), l.get('address'), l.get('phone'),
#             l.get('email'), l.get('email_source'),
#             l.get('facebook_url'), l.get('instagram_url'),
#             l.get('city'), l.get('state'),
#             l.get('website_reverify_has_site'), l.get('website_reverify_domain'),
#             l.get('needs_manual_review'),
#             '; '.join(l.get('missing_info', [])),
#             l.get('lead_stage'), l.get('enriched_at')
#         ])

#     wb.save(output_path)
#     print(f"[Agent 2] Excel saved: {output_path}")
#     return output_path


# # ---------------------------------------------------------------------------
# # PUBLIC ENTRY POINT
# # ---------------------------------------------------------------------------
# async def run_agent2(max_leads_this_session=15, today_only=True):
#     leads = load_agent1_leads(today_only=today_only)
#     if not leads:
#         return []

#     already_done = load_already_enriched_keys()
#     pending = [l for l in leads
#                if (l.get('name', '').strip().lower(), l.get('city', '').strip().lower()) not in already_done]

#     # Only enrich leads that are actually meant to receive a "new website"
#     # pitch by default — this matches your stated core principle (target
#     # businesses with NO website). Leads from "all" collect_mode niches
#     # (e.g. dentists with an existing site, tagged pitch_category =
#     # automation_upsell) are skipped here since they don't need an email
#     # search the same way — handle those in a separate pass if needed.
#     pending = [l for l in pending if not l.get('has_website')]

#     if not pending:
#         print("[Agent 2] No pending leads to enrich (all done or none qualify).")
#         return []

#     batch = pending[:max_leads_this_session]
#     print(f"[Agent 2] {len(pending)} leads pending. Processing {len(batch)} this session.")

#     session_state = {
#         'fb_visits_used': 0,
#         'ig_visits_used': 0,
#         'fb_blocked': False,
#         'ig_blocked': False,
#     }

#     # BUG FIX: this list was accidentally dropped during an earlier
#     # rebuild of the browser-setup code below, leaving every .append()
#     # call later in this function with nothing to append to —
#     # would have raised NameError the moment the first lead finished
#     # processing. Restored here, initialized before any processing starts.
#     enriched_results = []

#     # -------------------------------------------------------------------
#     # ONE PAGE DOES EVERYTHING — Google, Facebook, Instagram all on the
#     # same tab in your real Chrome. No separate context, no isolated
#     # browser, no incognito-style split.
#     #
#     # Why the old two-context design kept crashing:
#     #   social_context was a brand-new, empty, cookie-free context created
#     #   inside your real Chrome via CDP. Facebook detects this immediately —
#     #   it looks exactly like a headless bot (no cookies, no history, no
#     #   fingerprint) — and kills the page before it finishes loading.
#     #   That was the [FATAL] "browser connection is gone" error.
#     #
#     # The fix is simpler than the problem: just use ONE page for everything.
#     # Google search → read Knowledge Panel → navigate to Facebook → read
#     # Intro card → navigate to Instagram → read bio. All on the same tab,
#     # same context, same cookies. Facebook sees a normal browser with a real
#     # profile visiting its page — it loads and stays open.
#     # -------------------------------------------------------------------
#     import urllib.request

#     CDP_URL = "http://localhost:9222"

#     def chrome_debug_port_ready():
#         try:
#             urllib.request.urlopen(f"{CDP_URL}/json/version", timeout=2)
#             return True
#         except Exception:
#             return False

#     using_real_chrome = chrome_debug_port_ready()

#     if using_real_chrome:
#         print("  [Chrome] Debug port detected — using your real Chrome.")
#     else:
#         print("  [Chrome] Debug port not active. Launching a standalone browser.")
#         print("  Tip: run Chrome with --remote-debugging-port=9222 to use your")
#         print("  real logged-in session for better Facebook/Instagram access.")

#     async with async_playwright() as p:
#         if using_real_chrome:
#             try:
#                 real_browser = await p.chromium.connect_over_cdp(CDP_URL)
#                 context = real_browser.contexts[0] if real_browser.contexts else await real_browser.new_context()
#                 owns_browser = False
#             except Exception as e:
#                 print(f"  [Chrome] Could not attach ({e}). Falling back to standalone browser.")
#                 using_real_chrome = False

#         if not using_real_chrome:
#             real_browser = await p.chromium.launch(
#                 headless=HEADLESS, slow_mo=SLOW_MO, args=['--start-maximized']
#             )
#             context = await real_browser.new_context()
#             owns_browser = True

#         # ONE page for everything — Google, Facebook, Instagram
#         page = await context.new_page()

#         for lead in batch:
#             # Recover page if it somehow closed between leads
#             try:
#                 _ = page.url
#             except Exception:
#                 print("  [Agent 2] Page was closed — opening a fresh one.")
#                 page = await context.new_page()

#             try:
#                 enriched, missing = await enrich_lead(page, lead, session_state)
#                 enriched_results.append(enriched)
#             except Exception as e:
#                 print(f"  [ERROR] Failed to enrich {lead.get('name')}: {e}")
#                 logging.error(f"Enrich failure {lead.get('name')}: {e}")
#                 continue

#             if session_state['fb_blocked'] and session_state['ig_blocked']:
#                 print("[Agent 2] Both Facebook and Instagram are blocked this session. "
#                       f"Stopping early. Wait at least {AGENT2_COOLDOWN_AFTER_LOGIN_WALL_MINUTES} "
#                       "minutes before running Agent 2 again.")
#                 break

#             await random_wait(AGENT2_MIN_DELAY, AGENT2_MAX_DELAY)

#         if owns_browser:
#             await real_browser.close()
#         else:
#             try:
#                 await page.close()
#             except Exception:
#                 pass

#     return enriched_results




import asyncio
import random
import re
import json
import logging
import os
import time
import urllib.parse
from datetime import datetime
from playwright.async_api import async_playwright, TimeoutError as PWTimeout
from human_behavior import random_wait, human_mouse_move
from config import (
    HEADLESS, SLOW_MO, MAX_INTERNET_RETRIES, RETRY_WAIT_SECONDS,
    DEBUG_SCREENSHOTS, AGENT2_MAX_FB_VISITS_PER_SESSION,
    AGENT2_MAX_IG_VISITS_PER_SESSION, AGENT2_COOLDOWN_AFTER_LOGIN_WALL_MINUTES,
    AGENT2_MIN_DELAY, AGENT2_MAX_DELAY
)

os.makedirs('../logs', exist_ok=True)
os.makedirs('../data/debug_screenshots', exist_ok=True)

logging.basicConfig(
    filename='../logs/agent2.log',
    level=logging.INFO,
    format='%(asctime)s - %(message)s'
)

EMAIL_REGEX = r'[\w.\-]+@[\w.\-]+\.\w{2,4}'


def clean_name_for_search(raw_name: str) -> str:
    """
    Strips emoji, scissors ✂, registered/trademark symbols, and any other
    non-ASCII noise from a business name before using it in a Google query.

    Why this matters: Google search with "V S Hair Salon ✂ los angeles california"
    (the raw Maps name, in double quotes) returns mismatched or zero results because
    the emoji is treated as a literal search token. Removing non-word characters and
    normalising whitespace gives Google the best chance of finding the right business.

    We do NOT wrap the cleaned name in quotes here — that's the caller's choice.
    Quoting a slightly-off name (e.g. "V S Hair Salon") still hurts recall;
    callers should decide whether to quote based on context.
    """
    # Remove anything that isn't a plain letter, digit, space, apostrophe, or hyphen
    cleaned = re.sub(r"[^\w\s'\-]", '', raw_name, flags=re.UNICODE)
    # Collapse runs of whitespace left behind after stripping
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    return cleaned
DIRECTORY_DOMAINS = ['yelp.com', 'tripadvisor.com', 'facebook.com', 'instagram.com',
                      'doordash.com', 'grubhub.com', 'ubereats.com', 'google.com',
                      'zomato.com', 'opentable.com', 'goo.gl', 'linktr.ee']
DOMAIN_TEXT_REGEX = r'\b[a-zA-Z0-9-]+\.(?:com|net|org|co|io|menu|restaurant)\b'

# Phrases that indicate Facebook/Instagram served a login wall instead of
# the actual page content. Checked on EVERY direct visit before we try to
# read anything else. This is the single most important safety check in
# this whole file — if we don't catch this, we risk hammering a wall
# repeatedly, which is what gets IPs flagged.

# Signals that Google has served a CAPTCHA / "unusual traffic" wall instead
# of real search results. Checked after EVERY Google search call (the
# reverify_website and find_social_url functions both hit Google). This is
# the most important new safety check in this file — without it, the agent
# would keep reading garbage off the CAPTCHA page and may auto-retry
# straight into the wall, making the block worse instead of clearing it.
GOOGLE_CAPTCHA_SIGNALS = [
    "our systems have detected unusual traffic",
    "i'm not a robot",
    "/sorry/index",  # appears in the URL itself when redirected
]


async def is_google_captcha(page):
    """
    Checks both the page URL and visible text for Google's CAPTCHA wall.
    Checking the URL first is cheap and catches the redirect immediately
    (google.com/sorry/index?continue=...), before even trying to read text.
    """
    try:
        if "/sorry/index" in page.url:
            return True
    except Exception:
        pass

    try:
        page_text = (await page.inner_text('body')).lower()
    except Exception:
        return False

    return any(signal in page_text for signal in GOOGLE_CAPTCHA_SIGNALS)


async def wait_for_human_to_solve_captcha(page):
    """
    Genuinely halts the agent — no auto-retry, no timeout, no guessing.
    Waits for the human to press Enter after solving the CAPTCHA manually
    in the visible browser window, WITHOUT blocking the asyncio event loop.

    BUG HISTORY: the original version called input() directly inside this
    async function. input() is a SYNCHRONOUS, blocking call — while it's
    waiting, the entire asyncio event loop is frozen, including
    Playwright's background message-pump task that keeps the connection
    to the browser process alive. A CAPTCHA can easily take 10-30+ real
    seconds to solve by hand. On Windows specifically, freezing the event
    loop for that long caused the underlying browser connection to die
    silently — confirmed by the real log: every action immediately BEFORE
    the freeze worked, and the very next page.goto() call afterward
    (visiting Facebook) failed with "Target page, context or browser has
    been closed" on all 3 retry attempts. The freeze, not the FB visit
    itself, was the actual failure.

    FIX: run input() in a separate thread via asyncio's executor, and
    `await` that thread's result. This keeps the event loop running
    normally — Playwright's background tasks keep functioning — while
    still genuinely blocking progress until Enter is pressed.
    """
    print()
    print("=" * 60)
    print("  GOOGLE CAPTCHA DETECTED — AGENT PAUSED")
    print("=" * 60)
    print("  Google is showing a 'I'm not a robot' / unusual traffic page.")
    print("  The agent has STOPPED. It will NOT retry automatically —")
    print("  retrying right now would only make the block worse.")
    print()
    print("  What to do:")
    print("  1. Look at the Chrome window the agent opened.")
    print("  2. Solve the CAPTCHA manually (check the box / select images).")
    print("  3. Once the real Google page loads normally, come back here.")
    print("  4. Press Enter below to let the agent continue.")
    print("=" * 60)

    loop = asyncio.get_event_loop()
    await loop.run_in_executor(
        None,
        input,
        "  Press Enter once the CAPTCHA is solved and the page looks normal... "
    )

    print("  Resuming...")
    print()
    logging.warning("CAPTCHA hit — paused for human, resumed after manual solve.")
    # Small settle delay after resuming, so the very next action doesn't
    # fire the instant Enter is pressed.
    await asyncio.sleep(2)


# ---------------------------------------------------------------------------
# SAFE NAVIGATION — same retry pattern as Agent 1's safe_goto
# ---------------------------------------------------------------------------
async def safe_goto(page, url, retries=MAX_INTERNET_RETRIES, check_captcha=False,
                    wait_until='domcontentloaded', extra_wait=2.0):
    """
    Navigate to a URL safely with retries.

    wait_until='domcontentloaded'  — fires as soon as the HTML is parsed,
        before images/scripts finish loading. This is what we want for
        Facebook and Instagram: the Intro card text is in the initial HTML,
        NOT loaded by a secondary XHR. Using 'load' or 'networkidle' makes
        Playwright wait for every ad pixel and analytics script to finish —
        Facebook never fully satisfies that, so the page times out and gets
        killed, which was the [FATAL] crash seen in logs.

    extra_wait  — seconds to sleep after navigation before the caller reads
        the page. Gives React/Vue time to render dynamic content that arrives
        just after DOMContentLoaded. 2s is enough for Facebook's Intro card;
        callers that need more (e.g. after popup dismiss) pass a higher value.

    check_captcha=True should only be passed for Google search URLs.
    """
    for attempt in range(1, retries + 1):
        try:
            await page.goto(url, timeout=30000, wait_until=wait_until)
            # Breathe — let the page settle after initial parse
            if extra_wait > 0:
                await asyncio.sleep(extra_wait)

            if check_captcha and await is_google_captcha(page):
                await wait_for_human_to_solve_captcha(page)
                await page.goto(url, timeout=30000, wait_until=wait_until)
                await asyncio.sleep(extra_wait)
                if await is_google_captcha(page):
                    print("  [CAPTCHA] Still showing after solve attempt. Pausing again.")
                    await wait_for_human_to_solve_captcha(page)
                    await page.goto(url, timeout=30000, wait_until=wait_until)
                    await asyncio.sleep(extra_wait)

            return True
        except Exception as e:
            err_str = str(e)
            if "has been closed" in err_str or "Target page, context or browser has been closed" in err_str:
                print(f"  [FATAL] Page/context/browser was closed unexpectedly "
                      f"(attempt {attempt}/{retries}). This page object can't "
                      f"recover — the browser connection itself is gone.")
                logging.error(f"Page closed unexpectedly on goto({url}): {e}")
                return False
            print(f"  [NETWORK ERROR] attempt {attempt}/{retries}: {e}")
            logging.error(f"goto failed attempt {attempt}: {e}")
            await asyncio.sleep(RETRY_WAIT_SECONDS)
    return False


# ---------------------------------------------------------------------------
# STEP 1 — RE-VERIFY WEBSITE STATUS VIA GOOGLE SEARCH
# ---------------------------------------------------------------------------
async def reverify_website(page, business_name, city, state):
    """
    Independent second opinion on whether this business has a website,
    using a plain Google search instead of re-visiting Google Maps.

    NOW ALSO: scrapes the Knowledge Panel "Profiles" section on the same
    page — the Instagram/Facebook/TikTok buttons Google shows on the right
    sidebar. This means one Google search does the job of three.

    QUERY FORMAT — confirmed via real screenshot: "{name} {city}" alone
    (NO state) is what reliably triggers Google's Knowledge Panel with
    the Profiles row. Adding the state name dilutes the query enough that
    Google often falls back to plain web results instead of recognizing
    it as a specific local business lookup — the panel either doesn't
    appear at all, or appears for a less specific/wrong match. state is
    still accepted as a parameter (kept for compatibility with callers)
    but must never be added to the search string itself.

    Returns (has_website: bool, domain_found: str or None, profiles: dict)
    profiles is a dict like {'facebook': url, 'instagram': url} — empty if
    the Knowledge Panel didn't show profile links for this business.
    """
    clean_name = clean_name_for_search(business_name)
    query = f'{clean_name} {city}'  # name + city ONLY — no state, see docstring
    search_url = f"https://www.google.com/search?q={urllib.parse.quote(query)}"

    ok = await safe_goto(page, search_url, check_captcha=True)
    if not ok:
        logging.warning(f"Could not load Google search for re-verify: {business_name}")
        return False, None, {}

    await random_wait(2, 4)

    # Grab Knowledge Panel profile links while we're already on this page —
    # no extra search needed for Facebook/Instagram.
    profiles = await scrape_knowledge_panel_profiles(page)
    if profiles:
        found = ', '.join(f"{k}: {v}" for k, v in profiles.items())
        print(f"    [KP] Knowledge Panel profiles found: {found}")

    try:
        body_text = await page.inner_text('body')
    except Exception:
        body_text = ""

    domain_candidates = re.findall(DOMAIN_TEXT_REGEX, body_text, re.IGNORECASE)
    real_domains = [d for d in domain_candidates
                    if not any(dir_d in d.lower() for dir_d in DIRECTORY_DOMAINS)]

    if real_domains:
        return True, real_domains[0], profiles
    return False, None, profiles

#click knowledge panel profile button


# async def click_knowledge_panel_profile_button(page, platform):
#     """
#     Finds and CLICKS the actual Facebook/Instagram profile button in the
#     Google Knowledge Panel (the "Profiles" row — see the real screenshot
#     this was built from), then reads the resulting address bar URL.

#     This is the approach you described directly: don't extract and parse
#     raw href attributes (which can be wrapped in google.com/url redirects,
#     tracking params, or other noise) — just click the button like a human
#     would, let the browser actually navigate, and read page.url for the
#     real, final, resolved destination. Chrome resolves the click target
#     itself; we don't have to.

#     Returns the resolved URL string, or None if no such button exists on
#     this page (common for smaller businesses with no Knowledge Panel).
#     """
#     label_text = platform  # "facebook" or "instagram"

#     button = None
#     try:
#         # Google renders each profile icon as an <a> whose visible text or
#         # aria-label is exactly the platform name ("Facebook", "Instagram").
#         # This matches what's visible in the actual Knowledge Panel screenshot.
#         candidates = await page.query_selector_all('a')
#         for el in candidates:
#             try:
#                 text = (await el.inner_text() or "").strip().lower()
#             except Exception:
#                 text = ""
#             if text == label_text:
#                 button = el
#                 break
#             aria = (await el.get_attribute('aria-label') or "").strip().lower()
#             if aria == label_text:
#                 button = el
#                 break
#     except Exception as e:
#         logging.warning(f"Error searching for {platform} button: {e}")
#         return None

#     if not button:
#         return None

#     print(f"    [PANEL] Found {platform.title()} button in Knowledge Panel. Clicking it...")

#     # Click and wait for actual navigation, exactly like a human clicking
#     # the button would. This may open the destination in the SAME tab
#     # (Google's panel links usually do) — we capture the resolved URL
#     # straight from the address bar afterward.
#     try:
#         async with page.expect_navigation(timeout=10000):
#             await button.click()
#     except Exception:
#         # Some Knowledge Panel links open via JS without a full navigation
#         # event Playwright can wait on cleanly. Give it a moment, then
#         # just check the URL directly — if it changed, the click worked.
#         await asyncio.sleep(2)

#     resolved_url = page.url
#     if f'{platform}.com' in resolved_url.lower():
#         print(f"    [PANEL] Resolved {platform.title()} URL from address bar: {resolved_url}")
#         return resolved_url

#     # Click didn't actually navigate to the platform (e.g. it opened a
#     # Google interstitial or did nothing) — treat as not found rather
#     # than guessing.
#     logging.warning(f"{platform} button click did not resolve to a {platform}.com URL. "
#                      f"Address bar showed: {resolved_url}")
#     return None



# ============================================
# REPLACE THIS ENTIRE FUNCTION
# ============================================

async def click_knowledge_panel_profile_button(page, platform):
    """
    FIXED: Better detection of Facebook/Instagram buttons in Knowledge Panel.
    """
    label_text = platform  # "facebook" or "instagram"

    button = None
    try:
        candidates = await page.query_selector_all('a')
        for el in candidates:
            try:
                # Check text
                text = (await el.inner_text() or "").strip().lower()
                if text == label_text:
                    button = el
                    break
                # Check aria-label
                aria = (await el.get_attribute('aria-label') or "").strip().lower()
                if aria == label_text:
                    button = el
                    break
                # Check href contains platform
                href = await el.get_attribute('href') or ""
                if platform in href.lower() and 'google.com/url' not in href:
                    # This might be a direct link - check if it's likely the profile
                    if 'facebook.com' in href or 'instagram.com' in href:
                        print(f"    [PANEL] Found {platform} link via href: {href}")
                        return href
            except Exception:
                continue
    except Exception as e:
        logging.warning(f"Error searching for {platform} button: {e}")
        return None

    if not button:
        return None

    print(f"    [PANEL] Found {platform.title()} button in Knowledge Panel. Clicking it...")

    try:
        # Click and wait for navigation
        async with page.expect_navigation(timeout=10000):
            await button.click()
    except Exception:
        # If navigation doesn't complete, check if URL changed
        await asyncio.sleep(2)

    resolved_url = page.url
    if f'{platform}.com' in resolved_url.lower():
        print(f"    [PANEL] Resolved {platform.title()} URL from address bar: {resolved_url}")
        return resolved_url

    # If click didn't navigate, try to extract href directly
    try:
        href = await button.get_attribute('href')
        if href and platform in href.lower():
            # Clean the URL
            if 'google.com/url' in href:
                # Unwrap Google redirect
                import urllib.parse
                qs = urllib.parse.urlparse(href).query
                params = urllib.parse.parse_qs(qs)
                real = params.get('q', [None])[0]
                if real and platform in real.lower():
                    return real
            return href
    except Exception:
        pass

    logging.warning(f"{platform} button click did not resolve to a {platform}.com URL. "
                     f"Address bar showed: {resolved_url}")
    return None


async def scrape_knowledge_panel_profiles(page) -> dict:
    """
    After a Google search returns a Knowledge Panel with a Profiles row,
    clicks the Facebook/Instagram buttons one at a time and reads the
    resolved address-bar URL after each click — see
    click_knowledge_panel_profile_button for the full reasoning.

    IMPORTANT: clicking navigates the page itself, so after checking a
    platform we must navigate BACK to the search results before checking
    the next platform, or the second click will have nothing to click on.

    Returns a dict like:
        {'facebook': 'https://facebook.com/sofrehpersian',
         'instagram': 'https://instagram.com/sofrehpersian'}
    Any platform not found is simply absent from the dict.
    """
    profiles = {}
    search_results_url = page.url  # remember where we started, to navigate back

    for platform in ('facebook', 'instagram'):
        resolved = await click_knowledge_panel_profile_button(page, platform)
        if resolved:
            profiles[platform] = resolved.split('?')[0].split('&')[0]

        # Navigate back to the search results so the next platform's
        # button is available to click. Only needed if we actually
        # navigated away (resolved is not None) or might have.
        try:
            await safe_goto(page, search_results_url, check_captcha=True)
            await random_wait(1, 2)
        except Exception:
            pass

    return profiles



async def find_social_url(page, business_name, city, platform):
    """
    Fallback path, used only when reverify_website's Knowledge Panel scrape
    (scrape_knowledge_panel_profiles) didn't already provide this
    platform's link. Runs a platform-specific search and scans the
    results list for a matching link.
    """
    clean_name = clean_name_for_search(business_name)
    query = f'{clean_name} {city} {platform}'
    search_url = f"https://www.google.com/search?q={urllib.parse.quote(query)}"

    ok = await safe_goto(page, search_url, check_captcha=True)
    if not ok:
        return None

    await random_wait(2, 4)

    return await _scan_result_links_for_platform(page, platform)


async def _scan_result_links_for_platform(page, platform):
    """
    Fallback path: scans the already-loaded results page (no new search,
    no new page load) for any link pointing to the platform's domain.
    Used only when the Knowledge Panel didn't already give us this
    platform's link.
    """
    try:
        links = await page.eval_on_selector_all(
            'a',
            """(elements, platform) => elements
                .map(e => e.href)
                .filter(href => href && (href.includes(platform + '.com') || href.includes('google.com/url')))
            """,
            platform
        )
    except Exception:
        links = []

    for link in links:
        resolved = unwrap_and_clean(link, platform)
        if resolved:
            return resolved
    return None


def unwrap_and_clean(link, platform):
    """
    Unwraps a Google /url?q=... redirect if present, validates the result
    is actually hosted on the target platform's domain (not just a
    substring match anywhere in the URL), strips tracking params, and
    rejects generic non-profile paths like /login or /help.
    """
    if 'google.com/url' in link:
        try:
            qs = urllib.parse.urlparse(link).query
            params = urllib.parse.parse_qs(qs)
            real = params.get('q', [None])[0]
            link = real
        except Exception:
            return None

    if not link:
        return None

    try:
        host = urllib.parse.urlparse(link).netloc.lower()
    except Exception:
        return None

    if not (host.endswith(f'{platform}.com') or host == f'{platform}.com'):
        return None

    if any(bad in link for bad in ['/login', '/help', '/policies', '/legal',
                                      f'{platform}.com/share', f'{platform}.com/sharer']):
        return None

    return link.split('?')[0].split('&')[0]


# ---------------------------------------------------------------------------
# LOGIN WALL DETECTION — the critical safety check
# ---------------------------------------------------------------------------
# async def is_login_wall(page, platform='generic'):
#     """
#     Returns True only when the page is a FULL login wall — i.e. the business
#     content is NOT accessible without logging in.

#     Facebook always shows a login bar at the top of public pages (email/phone
#     + password fields in the header). This is NOT a login wall — the page
#     content is still there. We must not treat it as one or we'll back off on
#     every single Facebook visit.

#     The reliable signal for a true Facebook wall is the ABSENCE of the page's
#     timeline/bio content combined with the presence of wall phrases.  For
#     Instagram, the modal popup is a genuine wall since it blocks all content.
#     """
#     try:
#         page_text = (await page.inner_text('body')).lower()
#     except Exception:
#         return False

#     # Phrases that only appear on a genuine full-page login wall (not just
#     # the persistent top login bar that Facebook shows on all public pages).
#     FB_HARD_WALL_SIGNALS = [
#         "you must log in to continue",
#         "log in to see more from",
#         "this content isn't available",
#         "to see more from",
#         "see more of",         # "See more of [Page] on Facebook. Log In."
#         "log in or create",
#     ]

#     IG_WALL_SIGNALS = [
#         "sign up to see photos", "sign up to see", "sign in to instagram",
#         "sign up for instagram", "log in to instagram",
#         "to see photos and videos", "see instagram photos",
#         "join instagram to", "log in • instagram",
#     ]

#     GENERIC_WALL_SIGNALS = [
#         "log in to continue", "you must log in", "log into facebook",
#         "log in or sign up", "create new account",
#     ]

#     if platform == 'facebook':
#         signals = FB_HARD_WALL_SIGNALS
#     elif platform == 'instagram':
#         signals = IG_WALL_SIGNALS
#     else:
#         signals = GENERIC_WALL_SIGNALS

#     return any(signal in page_text for signal in signals)


# ============================================
# REPLACE THIS ENTIRE FUNCTION
# ============================================

async def is_login_wall(page, platform='generic'):
    """
    FIXED: Only returns True when it's a TRUE login wall.
    Facebook's top login bar (email/phone + password fields) is NOT a wall.
    The page content is still there - we can still read the Intro card.
    
    A TRUE login wall is when the ENTIRE page is replaced with a login form
    and NO business content is visible at all.
    """
    try:
        page_text = (await page.inner_text('body')).lower()
    except Exception:
        return False

    # TRUE WALL SIGNALS - these only appear when the page has NO content
    FB_HARD_WALL_SIGNALS = [
        "you must log in to continue",
        "log in to see more from",
        "this content isn't available",
        "to see more from",
        "see more of",         # "See more of [Page] on Facebook. Log In."
        "log in or create an account",
        "you must log in or sign up",
        "content not available",
        "you must log in to view this",
        "to see more content",
        "log in or create",
        "log in to view",
    ]

    IG_WALL_SIGNALS = [
        "sign up to see photos", 
        "sign up to see", 
        "sign in to instagram",
        "sign up for instagram", 
        "log in to instagram",
        "to see photos and videos", 
        "see instagram photos",
        "join instagram to", 
        "log in • instagram",
        "create an account or log in",
        "you must log in to see this",
        "sign up to continue",
    ]

    # REMOVED: Generic signals that match Facebook's top login bar
    # "log in to continue", "you must log in", "log into facebook",
    # "log in or sign up", "create new account" - THESE ARE NOT WALLS!

    if platform == 'facebook':
        signals = FB_HARD_WALL_SIGNALS
    elif platform == 'instagram':
        signals = IG_WALL_SIGNALS
    else:
        # Generic signals - but only the hard ones
        signals = FB_HARD_WALL_SIGNALS + IG_WALL_SIGNALS

    return any(signal in page_text for signal in signals)

# ---------------------------------------------------------------------------
# STEP 3 — VISIT FACEBOOK PAGE DIRECTLY, LOGGED OUT, READ BIO FOR EMAIL
# ---------------------------------------------------------------------------





# async def _dismiss_facebook_popup(page):
#     """
#     Dismiss the Facebook login popup/modal that appears over public pages.
#     Tries Escape first, then looks for a close button by multiple selectors
#     Facebook uses (they change these frequently). Waits a beat after each
#     attempt so the DOM settles before the caller reads page content.
#     """
#     try:
#         await page.keyboard.press('Escape')
#         await asyncio.sleep(1.0)
#     except Exception:
#         pass

#     # Facebook renders the close button with several different aria-labels
#     # depending on the page type and A/B test bucket the user is in.
#     close_selectors = [
#         '[aria-label="Close"]',
#         'div[aria-label="Close"]',
#         '[data-testid="dialog-close-button"]',
#         'div[role="button"][tabindex="0"] svg',   # generic X icon button
#     ]
#     for sel in close_selectors:
#         try:
#             btn = await page.query_selector(sel)
#             if btn:
#                 await btn.click()
#                 await asyncio.sleep(0.8)
#                 break
#         except Exception:
#             continue

#     # Final settle — give React time to re-render the page without the modal
#     await asyncio.sleep(1.2)


# ============================================
# REPLACE THIS ENTIRE FUNCTION
# ============================================

async def _dismiss_facebook_popup(page):
    """
    FIXED: Dismiss the Facebook login popup/modal that appears over public pages.
    Tries Escape first, then looks for a close button by multiple selectors
    Facebook uses (they change these frequently). Waits a beat after each
    attempt so the DOM settles before the caller reads page content.
    """
    try:
        await page.keyboard.press('Escape')
        await asyncio.sleep(1.0)
    except Exception:
        pass

    # Facebook renders the close button with several different aria-labels
    # depending on the page type and A/B test bucket the user is in.
    close_selectors = [
        '[aria-label="Close"]',
        'div[aria-label="Close"]',
        '[data-testid="dialog-close-button"]',
        'div[role="button"][tabindex="0"] svg',   # generic X icon button
        'div[aria-label*="Close" i]',
        '[aria-label*="Dismiss" i]',
        'button[aria-label*="Close" i]',
    ]
    for sel in close_selectors:
        try:
            btn = await page.query_selector(sel)
            if btn:
                await btn.click()
                await asyncio.sleep(0.8)
                break
        except Exception:
            continue

    # Final settle — give React time to re-render the page without the modal
    await asyncio.sleep(1.2)


async def _resolve_facebook_page_url(page, fb_url):
    """
    Previously this tried to redirect /people/<username>/<id>/ URLs to
    facebook.com/<username> — but that redirect attempt itself was crashing
    because page.goto() with a short timeout was failing on Facebook's slow
    load and throwing an exception that killed the page.

    Reality check from actual screenshots: the /people/ URL DOES load the
    business page with the full Intro card showing email, phone, address.
    There is no need to redirect. Just stay on the page that already loaded.

    This function now only does one thing: if we somehow ended up with a
    truly empty or invalid URL, return the original. Otherwise return as-is.
    """
    return fb_url

#exrtract email from facebook page function

# async def extract_email_from_facebook(page, fb_url, session_state):
#     """
#     Opens Facebook in a NEW TAB so the Google page is never navigated away
#     from. Reads the Intro card, closes the tab, returns results.
#     Returns (email: str or None, hit_login_wall: bool, phone: str or None)
#     """
#     if session_state.get('fb_blocked'):
#         return None, True, None

#     if session_state['fb_visits_used'] >= AGENT2_MAX_FB_VISITS_PER_SESSION:
#         print(f"    [FB] Session cap reached ({AGENT2_MAX_FB_VISITS_PER_SESSION} visits). Skipping.")
#         return None, False, None

#     fb_tab = None
#     try:
#         # Open a brand new tab in the same context — Google page stays untouched
#         fb_tab = await page.context.new_page()

#         ok = await safe_goto(fb_tab, fb_url, retries=3,
#                              wait_until='domcontentloaded', extra_wait=0)
#         session_state['fb_visits_used'] += 1

#         if not ok:
#             return None, False, None

#         print(f"    [FB] Tab open — waiting 10 seconds for Intro card to render...")
#         await asyncio.sleep(10)

#         await _dismiss_facebook_popup(fb_tab)
#         print(f"    [FB] Reading page content...")

#         if await is_login_wall(fb_tab, platform='facebook'):
#             print(f"    [FB] LOGIN WALL detected. Backing off Facebook for this session.")
#             logging.warning(f"Facebook login wall hit on {fb_url}.")
#             session_state['fb_blocked'] = True
#             return None, True, None

#         email_found, phone_found = await _scan_page_for_contact_info(fb_tab)

#         if email_found:
#             print(f"    [FB] Email found on main page: {email_found}")
#             return email_found, False, phone_found

#         # Try /about tab as fallback
#         parsed = urllib.parse.urlparse(fb_url)
#         path_parts = [p for p in parsed.path.strip('/').split('/') if p]
#         page_root_path = '/' + path_parts[0] if path_parts else '/'
#         page_root_url = f"{parsed.scheme}://{parsed.netloc}{page_root_path}"
#         about_url = page_root_url.rstrip('/') + '/about'
#         print(f"    [FB] No email on main page. Trying About tab: {about_url}")

#         ok = await safe_goto(fb_tab, about_url, retries=2,
#                              wait_until='domcontentloaded', extra_wait=0)
#         session_state['fb_visits_used'] += 1

#         if not ok:
#             return None, False, phone_found

#         print(f"    [FB] About tab — waiting 10 seconds...")
#         await asyncio.sleep(10)
#         await _dismiss_facebook_popup(fb_tab)
#         print(f"    [FB] Reading About tab content...")

#         if await is_login_wall(fb_tab, platform='facebook'):
#             print(f"    [FB] LOGIN WALL on About tab. Backing off.")
#             session_state['fb_blocked'] = True
#             return None, True, phone_found

#         email_found2, phone_found2 = await _scan_page_for_contact_info(fb_tab)
#         if email_found2:
#             print(f"    [FB] Email found on About tab: {email_found2}")
#         return email_found2, False, (phone_found2 or phone_found)

#     except Exception as e:
#         print(f"    [FB] Error: {e}")
#         return None, False, None
#     finally:
#         # Always close the FB tab — Google page stays open and unaffected
#         if fb_tab:
#             try:
#                 await fb_tab.close()
#             except Exception:
#                 pass

# ============================================
# REPLACE THIS ENTIRE FUNCTION
# ============================================

async def extract_email_from_facebook(page, fb_url, session_state):
    """
    FIXED: Actually reads the Intro card BEFORE checking for login wall.
    The login bar at the top of Facebook pages is NOT a login wall - 
    it's just the header. The page content (Intro card) is still there.
    """
    if session_state.get('fb_blocked'):
        return None, True, None

    if session_state['fb_visits_used'] >= AGENT2_MAX_FB_VISITS_PER_SESSION:
        print(f"    [FB] Session cap reached ({AGENT2_MAX_FB_VISITS_PER_SESSION} visits). Skipping.")
        return None, False, None

    fb_tab = None
    try:
        # Open a brand new tab in the same context — Google page stays untouched
        fb_tab = await page.context.new_page()

        ok = await safe_goto(fb_tab, fb_url, retries=3,
                             wait_until='domcontentloaded', extra_wait=0)
        session_state['fb_visits_used'] += 1

        if not ok:
            return None, False, None

        print(f"    [FB] Tab open — waiting 10 seconds for Intro card to render...")
        await asyncio.sleep(10)

        # ============================================
        # CRITICAL FIX: Scroll to Intro card FIRST
        # THEN dismiss popup, THEN read content
        # ============================================
        
        # Step 1: Scroll down to reveal the Intro card
        try:
            await fb_tab.evaluate("""
                // Scroll to the Intro section
                const intro = document.querySelector('div[data-pagelet="PageIntro"]');
                if (intro) {
                    intro.scrollIntoView({ behavior: 'smooth', block: 'center' });
                } else {
                    // If no Intro section, scroll down a bit
                    window.scrollBy(0, 400);
                }
            """)
            await asyncio.sleep(2)
        except Exception as e:
            print(f"    [FB] Scroll attempt: {e}")
            # Fallback scroll
            try:
                await fb_tab.evaluate("window.scrollBy(0, 400);")
                await asyncio.sleep(1.5)
            except:
                pass

        # Step 2: Dismiss popup (now that we've scrolled)
        await _dismiss_facebook_popup(fb_tab)
        print(f"    [FB] Reading Intro card content...")

        # Step 3: READ THE INTRO CARD FIRST (BEFORE checking login wall)
        email_found, phone_found = await _scan_page_for_contact_info(fb_tab)

        # Step 4: ONLY check for login wall AFTER we've tried to read
        # This is critical - if we check login wall first, we close the tab
        # before reading the email that's RIGHT THERE!
        if await is_login_wall(fb_tab, platform='facebook'):
            # But wait - did we already find an email?
            if email_found:
                print(f"    [FB] Email found: {email_found}")
                return email_found, False, phone_found
            
            print(f"    [FB] LOGIN WALL detected AND no email found. Backing off Facebook for this session.")
            logging.warning(f"Facebook login wall hit on {fb_url}.")
            session_state['fb_blocked'] = True
            return None, True, None

        if email_found:
            print(f"    [FB] Email found on main page: {email_found}")
            return email_found, False, phone_found

        # Try /about tab as fallback (only if no email found)
        parsed = urllib.parse.urlparse(fb_url)
        path_parts = [p for p in parsed.path.strip('/').split('/') if p]
        page_root_path = '/' + path_parts[0] if path_parts else '/'
        page_root_url = f"{parsed.scheme}://{parsed.netloc}{page_root_path}"
        about_url = page_root_url.rstrip('/') + '/about'
        print(f"    [FB] No email on main page. Trying About tab: {about_url}")

        ok = await safe_goto(fb_tab, about_url, retries=2,
                             wait_until='domcontentloaded', extra_wait=0)
        session_state['fb_visits_used'] += 1

        if not ok:
            return None, False, phone_found

        print(f"    [FB] About tab — waiting 10 seconds...")
        await asyncio.sleep(10)
        
        # Scroll About tab to reveal content
        try:
            await fb_tab.evaluate("window.scrollBy(0, 400);")
            await asyncio.sleep(2)
        except Exception:
            pass
            
        await _dismiss_facebook_popup(fb_tab)
        print(f"    [FB] Reading About tab content...")

        if await is_login_wall(fb_tab, platform='facebook'):
            print(f"    [FB] LOGIN WALL on About tab. Backing off.")
            session_state['fb_blocked'] = True
            return None, True, phone_found

        email_found2, phone_found2 = await _scan_page_for_contact_info(fb_tab)
        if email_found2:
            print(f"    [FB] Email found on About tab: {email_found2}")
        return email_found2, False, (phone_found2 or phone_found)

    except Exception as e:
        print(f"    [FB] Error: {e}")
        return None, False, None
    finally:
        # Always close the FB tab — Google page stays open and unaffected
        if fb_tab:
            try:
                await fb_tab.close()
            except Exception:
                pass

#scanning information from facebook page

# async def _scan_page_for_contact_info(page):
#     """
#     Shared helper: reads the current page's full text and pulls out the
#     first real email and first phone-shaped string. Used by both the
#     main FB page check and the /about fallback, so the regex logic only
#     lives in one place.
#     """
#     try:
#         page_text = await page.inner_text('body')
#     except Exception:
#         page_text = ""

#     emails = re.findall(EMAIL_REGEX, page_text)
#     real_emails = [e for e in emails if not e.lower().endswith(('@facebook.com', '@instagram.com'))]
#     email_found = real_emails[0] if real_emails else None

#     phone_found = None
#     phone_match = re.search(r'(\+?\d[\d\-\s()]{8,}\d)', page_text)
#     if phone_match:
#         candidate = phone_match.group(1).strip()
#         digit_count = len(re.sub(r'\D', '', candidate))
#         if 7 <= digit_count <= 15:
#             phone_found = candidate

#     return email_found, phone_found


# ============================================
# REPLACE THIS ENTIRE FUNCTION
# ============================================

async def _scan_page_for_contact_info(page):
    """
    FIXED: Better email extraction - specifically looks for email patterns
    in the Intro card section of Facebook pages.
    """
    try:
        # Try to get ONLY the Intro section text first (more targeted)
        intro_text = ""
        try:
            intro_elem = await page.query_selector('div[data-pagelet="PageIntro"]')
            if intro_elem:
                intro_text = await intro_elem.inner_text()
                print(f"    [SCAN] Found Intro card, scanning for email...")
        except Exception:
            pass
        
        # Fallback: get full page text
        if not intro_text:
            try:
                intro_text = await page.inner_text('body')
            except Exception:
                intro_text = ""
        
        # Scan for email
        emails = re.findall(EMAIL_REGEX, intro_text)
        real_emails = [e for e in emails if not e.lower().endswith(('@facebook.com', '@instagram.com'))]
        email_found = real_emails[0] if real_emails else None
        
        # Scan for phone
        phone_found = None
        phone_match = re.search(r'(\+?\d[\d\-\s()]{8,}\d)', intro_text)
        if phone_match:
            candidate = phone_match.group(1).strip()
            digit_count = len(re.sub(r'\D', '', candidate))
            if 7 <= digit_count <= 15:
                phone_found = candidate

        return email_found, phone_found
        
    except Exception as e:
        print(f"    [SCAN] Error: {e}")
        return None, None


# ---------------------------------------------------------------------------
# STEP 4 — VISIT INSTAGRAM PAGE DIRECTLY, LOGGED OUT, READ BIO FOR EMAIL
# ---------------------------------------------------------------------------
async def extract_email_from_instagram(page, ig_url, session_state):
    """
    Opens Instagram in a NEW TAB so the Google page is never navigated away.
    Reads the bio for an email, closes the tab, returns results.
    Returns (email: str or None, hit_login_wall: bool)
    """
    if session_state.get('ig_blocked'):
        return None, True

    if session_state['ig_visits_used'] >= AGENT2_MAX_IG_VISITS_PER_SESSION:
        print(f"    [IG] Session cap reached ({AGENT2_MAX_IG_VISITS_PER_SESSION} visits). Skipping.")
        return None, False

    ig_tab = None
    try:
        ig_tab = await page.context.new_page()

        ok = await safe_goto(ig_tab, ig_url, retries=3,
                             wait_until='domcontentloaded', extra_wait=0)
        session_state['ig_visits_used'] += 1

        if not ok:
            return None, False

        print(f"    [IG] Tab open — waiting 10 seconds for content to render...")
        await asyncio.sleep(10)

        try:
            await ig_tab.keyboard.press('Escape')
            await asyncio.sleep(1.5)
        except Exception:
            pass

        try:
            close_btn = await ig_tab.query_selector('[aria-label="Close"]')
            if close_btn:
                await close_btn.click()
                await asyncio.sleep(1.5)
        except Exception:
            pass

        print(f"    [IG] Reading page content...")

        if await is_login_wall(ig_tab, platform='instagram'):
            print(f"    [IG] LOGIN WALL detected. Backing off Instagram for this session.")
            logging.warning(f"Instagram login wall hit on {ig_url}.")
            session_state['ig_blocked'] = True
            return None, True

        try:
            page_text = await ig_tab.inner_text('body')
        except Exception:
            page_text = ""

        emails = re.findall(EMAIL_REGEX, page_text)
        real_emails = [e for e in emails if not e.lower().endswith('@instagram.com')]

        if real_emails:
            print(f"    [IG] Email found: {real_emails[0]}")
            return real_emails[0], False
        return None, False

    except Exception as e:
        print(f"    [IG] Error: {e}")
        return None, False
    finally:
        if ig_tab:
            try:
                await ig_tab.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# MAIN PER-LEAD ENRICHMENT — matches your flowchart exactly
# ---------------------------------------------------------------------------
async def enrich_lead(page, lead, session_state):
    """
    Runs the full enrichment flow for one lead using a SINGLE page:
      1. Google search → re-verify website + grab Knowledge Panel FB/IG links
      2. Navigate same page to Facebook → dismiss popup → read Intro card
      3. Navigate same page to Instagram → dismiss popup → read bio
      4. Return enriched lead dict

    One page, one context, one Chrome session — no isolated contexts,
    no separate browser, no bot-detection risk from cookie-free contexts.
    """
    name = lead.get('name')
    city = lead.get('city', '')
    state = lead.get('state', '')

    print(f"\n[Agent 2] Enriching: {name}")
    enriched = dict(lead)
    missing_info = []

    # STEP 1 — Google search: re-verify website + grab Knowledge Panel links
    has_site_recheck, domain_recheck, kp_profiles = await reverify_website(page, name, city, state)
    enriched['website_reverify_has_site'] = has_site_recheck
    enriched['website_reverify_domain'] = domain_recheck

    if has_site_recheck:
        print(f"    [RECHECK] Website found on Google re-check: {domain_recheck} "
              f"-> flagging for manual review, NOT discarding (Agent 1 may have missed it)")
        enriched['needs_manual_review'] = True
        missing_info.append(f"Possible website found on recheck: {domain_recheck}")
    else:
        enriched['needs_manual_review'] = False

    if enriched.get('email'):
        print(f"    [SKIP SOCIAL] Email already present from Agent 1: {enriched['email']}")
        enriched['email_source'] = 'agent1_maps_overview'
        return enriched, missing_info

    email_found = None
    email_source = None

    # STEP 2 — Facebook (same page navigates directly to FB)
    if kp_profiles.get('facebook'):
        fb_url = kp_profiles['facebook']
        print(f"    [FB] Using Knowledge Panel link (no extra search needed): {fb_url}")
    else:
        fb_url = await find_social_url(page, name, city, "facebook")
    enriched['facebook_url'] = fb_url

    if fb_url:
        print(f"    [FB] Found page: {fb_url}")
        email, login_wall_hit, fb_phone = await extract_email_from_facebook(page, fb_url, session_state)
        if email:
            email_found = email
            email_source = 'facebook_bio'
        elif login_wall_hit:
            missing_info.append("Facebook check skipped — login wall hit this session")
        else:
            missing_info.append("No email found on Facebook page")

        if fb_phone and not enriched.get('phone'):
            enriched['phone'] = fb_phone
            print(f"    [FB] Bonus: filled in missing phone from Facebook: {fb_phone}")
    else:
        missing_info.append("No Facebook page found via Google search")

    # STEP 3 — Instagram (same page navigates to IG)
    if not email_found:
        if kp_profiles.get('instagram'):
            ig_url = kp_profiles['instagram']
            print(f"    [IG] Using Knowledge Panel link (no extra search needed): {ig_url}")
        else:
            ig_url = await find_social_url(page, name, city, "instagram")
        enriched['instagram_url'] = ig_url

        if ig_url:
            print(f"    [IG] Found page: {ig_url}")
            email, login_wall_hit = await extract_email_from_instagram(page, ig_url, session_state)
            if email:
                email_found = email
                email_source = 'instagram_bio'
            elif login_wall_hit:
                missing_info.append("Instagram check skipped — login wall hit this session")
            else:
                missing_info.append("No email found on Instagram page")
        else:
            missing_info.append("No Instagram page found via Google search")
    else:
        enriched['instagram_url'] = None

    # Write email result back into the lead dict — this is what gets saved
    # to JSON and Excel. Without this block the email is found and printed
    # but never stored, which is exactly the bug seen in the output.
    if email_found:
        enriched['email'] = email_found
        enriched['email_source'] = email_source
        print(f"    [FOUND] Email: {email_found} (source: {email_source})")
    else:
        enriched['email'] = enriched.get('email')  # keep Agent 1 value if any
        enriched['email_source'] = None
        print(f"    [NOT FOUND] No email located for {name}")

    enriched['missing_info'] = missing_info
    enriched['enriched_at'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    return enriched, missing_info


# ---------------------------------------------------------------------------
# LOAD AGENT 1's OUTPUT
# ---------------------------------------------------------------------------
def load_agent1_leads(today_only=True):
    """
    today_only=True (default): only returns leads where scraped_at's date
    matches today's date. This matters because raw_leads.json accumulates
    across every day Agent 1 has ever run — without this filter, Agent 2
    would re-scan your entire lead history every session, which wastes
    time and risks re-processing leads that already failed enrichment
    days ago for a reason that hasn't changed (e.g. no FB/IG page exists).

    Pass today_only=False if you deliberately want to catch up on older
    leads that were never enriched (e.g. you skipped Agent 2 for a few
    days and want to clear the backlog in one run).
    """
    path = '../data/raw_leads.json'
    if not os.path.exists(path):
        print(f"[Agent 2] No raw_leads.json found at {path}. Run Agent 1 first.")
        return []
    with open(path, 'r', encoding='utf-8') as f:
        all_leads = json.load(f)

    if not today_only:
        return all_leads

    today_str = datetime.now().strftime('%Y-%m-%d')
    todays_leads = [l for l in all_leads
                     if (l.get('scraped_at') or '').startswith(today_str)]

    print(f"[Agent 2] {len(all_leads)} total leads in raw_leads.json, "
          f"{len(todays_leads)} scraped today ({today_str}) — using today's only.")
    return todays_leads


def load_already_enriched_keys():
    path = '../data/enriched_leads.json'
    if not os.path.exists(path):
        return set()
    with open(path, 'r', encoding='utf-8') as f:
        try:
            existing = json.load(f)
        except json.JSONDecodeError:
            return set()
    return {(l.get('name', '').strip().lower(), l.get('city', '').strip().lower())
            for l in existing}


# ---------------------------------------------------------------------------
# SAVE ENRICHED OUTPUT
# ---------------------------------------------------------------------------
def save_enriched_json(new_enriched: list):
    os.makedirs('../data', exist_ok=True)
    path = '../data/enriched_leads.json'

    existing = []
    if os.path.exists(path):
        with open(path, 'r', encoding='utf-8') as f:
            try:
                existing = json.load(f)
            except json.JSONDecodeError:
                existing = []

    existing.extend(new_enriched)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(existing, f, indent=2, ensure_ascii=False)

    print(f"[Agent 2] Saved {len(new_enriched)} enriched leads to {path}")
    return new_enriched


def save_enriched_excel(leads: list):
    from openpyxl import Workbook, load_workbook
    os.makedirs('../data', exist_ok=True)

    today = datetime.now().strftime('%d%m%Y')
    output_path = f'../data/enriched_leads_{today}.xlsx'

    headers = ['Name', 'Niche', 'Address', 'Phone', 'Email', 'Email Source',
               'Facebook URL', 'Instagram URL', 'City', 'State',
               'Website Recheck Found?', 'Recheck Domain', 'Needs Manual Review',
               'Missing Info', 'Lead Score', 'Enriched At']

    if os.path.exists(output_path):
        wb = load_workbook(output_path)
        ws = wb.active
    else:
        wb = Workbook()
        ws = wb.active
        ws.title = "Enriched Leads"
        ws.append(headers)

    for l in leads:
        ws.append([
            l.get('name'), l.get('niche'), l.get('address'), l.get('phone'),
            l.get('email'), l.get('email_source'),
            l.get('facebook_url'), l.get('instagram_url'),
            l.get('city'), l.get('state'),
            l.get('website_reverify_has_site'), l.get('website_reverify_domain'),
            l.get('needs_manual_review'),
            '; '.join(l.get('missing_info', [])),
            l.get('lead_stage'), l.get('enriched_at')
        ])

    wb.save(output_path)
    print(f"[Agent 2] Excel saved: {output_path}")
    return output_path


# ---------------------------------------------------------------------------
# PUBLIC ENTRY POINT
# ---------------------------------------------------------------------------
async def run_agent2(max_leads_this_session=15, today_only=True):
    leads = load_agent1_leads(today_only=today_only)
    if not leads:
        return []

    already_done = load_already_enriched_keys()
    pending = [l for l in leads
               if (l.get('name', '').strip().lower(), l.get('city', '').strip().lower()) not in already_done]

    # Only enrich leads that are actually meant to receive a "new website"
    # pitch by default — this matches your stated core principle (target
    # businesses with NO website). Leads from "all" collect_mode niches
    # (e.g. dentists with an existing site, tagged pitch_category =
    # automation_upsell) are skipped here since they don't need an email
    # search the same way — handle those in a separate pass if needed.
    pending = [l for l in pending if not l.get('has_website')]

    if not pending:
        print("[Agent 2] No pending leads to enrich (all done or none qualify).")
        return []

    batch = pending[:max_leads_this_session]
    print(f"[Agent 2] {len(pending)} leads pending. Processing {len(batch)} this session.")

    session_state = {
        'fb_visits_used': 0,
        'ig_visits_used': 0,
        'fb_blocked': False,
        'ig_blocked': False,
    }

    # BUG FIX: this list was accidentally dropped during an earlier
    # rebuild of the browser-setup code below, leaving every .append()
    # call later in this function with nothing to append to —
    # would have raised NameError the moment the first lead finished
    # processing. Restored here, initialized before any processing starts.
    enriched_results = []

    # -------------------------------------------------------------------
    # ONE PAGE DOES EVERYTHING — Google, Facebook, Instagram all on the
    # same tab in your real Chrome. No separate context, no isolated
    # browser, no incognito-style split.
    #
    # Why the old two-context design kept crashing:
    #   social_context was a brand-new, empty, cookie-free context created
    #   inside your real Chrome via CDP. Facebook detects this immediately —
    #   it looks exactly like a headless bot (no cookies, no history, no
    #   fingerprint) — and kills the page before it finishes loading.
    #   That was the [FATAL] "browser connection is gone" error.
    #
    # The fix is simpler than the problem: just use ONE page for everything.
    # Google search → read Knowledge Panel → navigate to Facebook → read
    # Intro card → navigate to Instagram → read bio. All on the same tab,
    # same context, same cookies. Facebook sees a normal browser with a real
    # profile visiting its page — it loads and stays open.
    # -------------------------------------------------------------------
    import urllib.request

    CDP_URL = "http://localhost:9222"

    def chrome_debug_port_ready():
        try:
            urllib.request.urlopen(f"{CDP_URL}/json/version", timeout=2)
            return True
        except Exception:
            return False

    using_real_chrome = chrome_debug_port_ready()

    if using_real_chrome:
        print("  [Chrome] Debug port detected — using your real Chrome.")
    else:
        print("  [Chrome] Debug port not active. Launching a standalone browser.")
        print("  Tip: run Chrome with --remote-debugging-port=9222 to use your")
        print("  real logged-in session for better Facebook/Instagram access.")

    async with async_playwright() as p:
        if using_real_chrome:
            try:
                real_browser = await p.chromium.connect_over_cdp(CDP_URL)
                context = real_browser.contexts[0] if real_browser.contexts else await real_browser.new_context()
                owns_browser = False
            except Exception as e:
                print(f"  [Chrome] Could not attach ({e}). Falling back to standalone browser.")
                using_real_chrome = False

        if not using_real_chrome:
            real_browser = await p.chromium.launch(
                headless=HEADLESS, slow_mo=SLOW_MO, args=['--start-maximized']
            )
            context = await real_browser.new_context()
            owns_browser = True

        # ONE page for everything — Google, Facebook, Instagram
        page = await context.new_page()

        for lead in batch:
            # Recover page if it somehow closed between leads
            try:
                _ = page.url
            except Exception:
                print("  [Agent 2] Page was closed — opening a fresh one.")
                page = await context.new_page()

            try:
                enriched, missing = await enrich_lead(page, lead, session_state)
                enriched_results.append(enriched)
            except Exception as e:
                print(f"  [ERROR] Failed to enrich {lead.get('name')}: {e}")
                logging.error(f"Enrich failure {lead.get('name')}: {e}")
                continue

            if session_state['fb_blocked'] and session_state['ig_blocked']:
                print("[Agent 2] Both Facebook and Instagram are blocked this session. "
                      f"Stopping early. Wait at least {AGENT2_COOLDOWN_AFTER_LOGIN_WALL_MINUTES} "
                      "minutes before running Agent 2 again.")
                break

            await random_wait(AGENT2_MIN_DELAY, AGENT2_MAX_DELAY)

        if owns_browser:
            await real_browser.close()
        else:
            try:
                await page.close()
            except Exception:
                pass

    return enriched_results