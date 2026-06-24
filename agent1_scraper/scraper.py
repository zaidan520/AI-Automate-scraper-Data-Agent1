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
# from human_behavior import random_wait, slow_scroll, human_mouse_move
# from config import (
#     HEADLESS, SLOW_MO, DEFAULT_MAX_LEADS,
#     SOFT_TIME_LIMIT_MINUTES, HARD_TIME_LIMIT_MINUTES,
#     MAX_INTERNET_RETRIES, RETRY_WAIT_SECONDS,
#     DEBUG_SCREENSHOTS
# )

# os.makedirs('../logs', exist_ok=True)
# os.makedirs('../data/debug_screenshots', exist_ok=True)

# logging.basicConfig(
#     filename='../logs/agent1.log',
#     level=logging.INFO,
#     format='%(asctime)s - %(message)s'
# )

# EMAIL_REGEX = r'[\w.\-]+@[\w.\-]+\.\w{2,4}'
# DIRECTORY_DOMAINS = ['yelp.com', 'tripadvisor.com', 'facebook.com', 'instagram.com',
#                       'doordash.com', 'grubhub.com', 'ubereats.com', 'google.com',
#                       'zomato.com', 'opentable.com', 'goo.gl']
# DOMAIN_TEXT_REGEX = r'\b[a-zA-Z0-9-]+\.(?:com|net|org|co|io|menu|restaurant)\b'


# # ---------------------------------------------------------------------------
# # FIND THE REAL DETAIL CARD — div[role="main"] turned out to be ambiguous.
# # Screenshots confirmed Google Maps uses a layout where the search RESULTS
# # LIST stays visible on the left, and the business detail panel appears as
# # a separate floating card next to/over the map. Both can sit inside
# # elements that loosely match div[role="main"], which is exactly why we
# # were reading "Results" / "Share" from the wrong panel even when the
# # click itself worked fine.
# #
# # Fix: locate the detail card using its CLOSE BUTTON (the X in the top
# # corner, visible in every screenshot) as an anchor — it is unique to the
# # business card and never appears on the search results list. Then scope
# # every subsequent read (name, address, phone, website) to within that
# # specific card element instead of the whole page.
# # ---------------------------------------------------------------------------
# async def get_detail_card(page, max_wait_seconds=20, debug_label=""):
#     """
#     Returns the Playwright element handle for the actual business detail
#     card, or None if it never appears within max_wait_seconds.

#     BUG HISTORY:
#     v1 — used button[aria-label="Close"] as anchor. Wrong: multiple
#          hidden close buttons exist on the page even before any click.
#     v2 — walked up from the h1 until hitting an ancestor containing a
#          Directions button, and returned THAT ancestor as "the card."
#          This was still wrong: on the real Maps DOM, the Directions/
#          Save/Share row lives in a HEADER strip that is a sibling of —
#          not a parent of — the scrollable body container that holds
#          Menu/Website/Phone/Address/etc. Walking up only as far as the
#          Directions button stopped one level too early, so `card` was
#          scoped to the header only. inner_text() on that header never
#          contained the website/phone rows, which is exactly why domain
#          text in the body (runningoose.com, mussoandfrank.com, etc.)
#          was invisible no matter how the regex/selectors were tuned —
#          the text literally was not inside the card handle being read.

#     FIX (v3): after finding the h1, climb parents and at EACH level check
#     whether that ancestor's innerText ALREADY contains BOTH the address
#     icon/button AND either a phone or website data-item-id. The first
#     ancestor where this is true is the true scrollable panel, since it
#     is the lowest common container that holds the entire profile body.
#     This is more reliable than anchoring on any single button, because
#     it requires the ancestor to actually contain the deeper content we
#     need to read, not just be "near" the h1.
#     """
#     junk_titles = {"results", "share", "directions", "save", "nearby", ""}
#     poll_interval = 0.5
#     elapsed = 0.0

#     while elapsed < max_wait_seconds:
#         try:
#             h1_elements = await page.query_selector_all('h1')
#             for h1 in h1_elements:
#                 try:
#                     text = (await h1.inner_text()).strip()
#                 except Exception:
#                     continue
#                 if text and text.lower() not in junk_titles:
#                     try:
#                         card = await h1.evaluate_handle("""
#                             (h1el) => {
#                                 let el = h1el;
#                                 let best = null;
#                                 for (let i = 0; i < 14; i++) {
#                                     if (!el.parentElement) break;
#                                     el = el.parentElement;

#                                     const hasAddress = !!el.querySelector(
#                                         '[data-item-id="address"], button[aria-label*="Address" i]'
#                                     );
#                                     const hasPhoneOrSite = !!el.querySelector(
#                                         '[data-item-id*="phone"], [data-item-id*="authority"], a[href^="tel:"]'
#                                     );

#                                     // First ancestor that contains BOTH address
#                                     // AND (phone or website) data is the real
#                                     // scrollable body — this is what we want.
#                                     if (hasAddress && hasPhoneOrSite) {
#                                         return el;
#                                     }

#                                     // Keep the largest ancestor seen so far as a
#                                     // fallback in case neither condition is ever
#                                     // fully met (rare layout variants).
#                                     if (!best || el.innerText.length > best.innerText.length) {
#                                         best = el;
#                                     }
#                                 }
#                                 return best || h1el.parentElement;
#                             }
#                         """)
#                         card_el = card.as_element()
#                         if card_el:
#                             # Sanity check: does this card's text actually
#                             # contain more than just the header strip?
#                             try:
#                                 check_text = await card_el.inner_text()
#                             except Exception:
#                                 check_text = ""
#                             logging.info(f"Detail card found via h1 text: '{text}' "
#                                          f"after {elapsed:.1f}s | card text length={len(check_text)}")
#                             return card_el
#                     except Exception as e:
#                         logging.warning(f"Could not resolve card from h1: {e}")
#                         continue
#         except Exception as e:
#             logging.warning(f"Polling error while waiting for card: {e}")

#         await asyncio.sleep(poll_interval)
#         elapsed += poll_interval

#     logging.warning(f"No real business h1 appeared after {max_wait_seconds}s wait "
#                      f"(checked every {poll_interval}s)")
#     return None


# # ---------------------------------------------------------------------------
# # DYNAMIC AREA EXPANSION — works for ANY area name typed by the user, not
# # just a hardcoded list of 3 cities. This was the actual bug: the old
# # NEIGHBOR_AREAS dictionary only knew "hollywood", "downtown", "midtown" —
# # any other input (e.g. "Pearland") returned an empty list and the agent
# # had nowhere to expand to, so it silently stopped after one area.
# # ---------------------------------------------------------------------------
# def generate_expansion_areas(area: str, city: str):
#     """
#     Generates a list of fallback search terms to try if the original area
#     doesn't yield enough leads. Uses directional prefixes (works for any
#     area name) plus a final city-wide fallback with no area restriction.

#     NEW: if area is blank (city/state-only mode), there is no named
#     neighborhood to prefix directions onto, so we instead subdivide the
#     CITY itself into directional zones (North Houston, South Houston,
#     etc). This gives city-only input the same "more and more restaurants"
#     expansion behavior the user asked for, without changing how named-area
#     input behaves at all — that path is untouched below.
#     """
#     directions = ["North", "South", "East", "West", "Downtown", "Greater"]

#     if not area or not area.strip():
#         # City/state-only mode: subdivide the city itself directionally.
#         # No final city-wide append needed here — the very first query
#         # the caller runs IS the bare city, so subdivisions are the only
#         # new ground left to cover.
#         return [f"{d} {city}" for d in directions]

#     expansions = [f"{d} {area}" for d in directions]
#     # Final fallback: drop the specific area entirely, search the whole city
#     expansions.append(city)
#     return expansions


# # ---------------------------------------------------------------------------
# # DUPLICATE CHECK
# # ---------------------------------------------------------------------------
# def load_existing_keys():
#     path = '../data/raw_leads.json'
#     if not os.path.exists(path):
#         return set(), []
#     try:
#         with open(path, 'r', encoding='utf-8') as f:
#             existing = json.load(f)
#         keys = {(l.get('name', '').strip().lower(), l.get('city', '').strip().lower())
#                 for l in existing if l.get('name')}
#         return keys, existing
#     except Exception as e:
#         logging.error(f"Failed to load existing leads: {e}")
#         return set(), []


# # ---------------------------------------------------------------------------
# # STEP A: CLICK THE LISTING AND WAIT FOR THE REAL DETAIL PANEL
# # This is the #1 fix. Clicking is not enough — Maps can take a moment to
# # actually swap the right-side panel into the full business profile. We
# # wait for the panel's own h1 element to exist before doing anything else.
# # We never touch the Share button — only the address bar URL (page.url).
# # ---------------------------------------------------------------------------
# async def open_listing_and_wait_for_panel(page, listing, timeout_ms=12000, debug_label=""):
#     """
#     Click a listing and verify we actually navigated into a real business
#     profile card. Returns the scoped card element handle on success, or
#     None on any failure.

#     This used to check for h1 existence inside div[role="main"], which was
#     wrong: screenshots confirmed Google Maps keeps the search RESULTS LIST
#     visible on the left while the business detail appears as a separate
#     floating card. Both can match div[role="main"] loosely, which is why
#     "Results" and "Share" were being read as business names. Now we find
#     the card via its unique close button and scope every read to within it.

#     This version also adds full diagnostics so click failures are visible
#     instead of silent: it logs what element was clicked, scrolls it into
#     view first (off-screen elements can silently no-op a click), and saves
#     a screenshot whenever the click doesn't result in a real profile.
#     """
#     url_before = page.url

#     # Log what we're about to click, so failures are diagnosable
#     try:
#         tag = await listing.evaluate("el => el.tagName")
#         aria = await listing.get_attribute('aria-label')
#         cls = await listing.get_attribute('class')
#         logging.info(f"Attempting click on: tag={tag}, aria-label={aria}, class={cls}")
#     except Exception as e:
#         logging.warning(f"Could not inspect listing element before click: {e}")

#     # Scroll into view first — an element outside the visible viewport can
#     # silently fail to register a real click in some Playwright/Chromium
#     # combinations, especially inside a scrollable feed container.
#     try:
#         await listing.scroll_into_view_if_needed(timeout=5000)
#         await asyncio.sleep(random.uniform(0.3, 0.6))
#     except Exception as e:
#         logging.warning(f"scroll_into_view_if_needed failed: {e}")

#     try:
#         await listing.click(timeout=8000)
#     except Exception as e:
#         logging.error(f"Normal click failed: {e}. Trying force click...")
#         try:
#             await listing.click(timeout=8000, force=True)
#         except Exception as e2:
#             logging.error(f"Force click also failed: {e2}")
#             if DEBUG_SCREENSHOTS:
#                 await _save_failure_evidence(page, f"{debug_label}_click_exception")
#             return False

#     await random_wait(2, 4)
#     await human_mouse_move(page)

#     # Hard gate: wait specifically for the URL to become a /maps/place/ URL
#     try:
#         await page.wait_for_url('**/maps/place/**', timeout=timeout_ms)
#     except PWTimeout:
#         logging.warning(f"URL never became /maps/place/. url_before={url_before}, "
#                          f"url_after={page.url}")
#         if DEBUG_SCREENSHOTS:
#             await _save_failure_evidence(page, f"{debug_label}_no_place_url")
#         return False

#     current_url = page.url
#     if current_url == url_before or '/maps/place/' not in current_url:
#         logging.warning(f"URL check failed even after wait_for_url. url={current_url}")
#         if DEBUG_SCREENSHOTS:
#             await _save_failure_evidence(page, f"{debug_label}_url_mismatch")
#         return False

#     # Confirm the detail card itself rendered, using active polling for a
#     # real (non-junk) business name h1, instead of a single fixed-timeout
#     # check on an ambiguous close button selector.
#     card = await get_detail_card(page, max_wait_seconds=20, debug_label=debug_label)
#     if not card:
#         logging.warning(f"No real business card detected at url={current_url}")
#         if DEBUG_SCREENSHOTS:
#             await _save_failure_evidence(page, f"{debug_label}_no_card")
#         return None

#     await asyncio.sleep(random.uniform(1.0, 2.0))
#     return card


# async def _save_failure_evidence(page, label):
#     """Save a screenshot + the page's current URL/title to a log file so
#     click failures can actually be diagnosed instead of just counted."""
#     ts = datetime.now().strftime('%H%M%S_%f')
#     shot_path = f'../data/debug_screenshots/{label}_{ts}.png'
#     try:
#         await page.screenshot(path=shot_path)
#         logging.info(f"Saved failure screenshot: {shot_path} | url={page.url}")
#     except Exception as e:
#         logging.error(f"Could not save failure screenshot: {e}")


# # ---------------------------------------------------------------------------
# # STEP B: WEBSITE BUTTON CHECK — gatekeeper, checked first
# # ---------------------------------------------------------------------------
# async def has_website_button(card):
#     # Expanded selector list — Maps renders the website row inconsistently:
#     # sometimes a plain <a>, sometimes a <button> wrapping an <a>, and the
#     # data-item-id can be "authority" or start with "authority" followed
#     # by extra suffix characters depending on the card layout variant.
#     for sel in ['a[data-item-id="authority"]',
#                 'a[data-item-id^="authority"]',
#                 'button[data-item-id="authority"]',
#                 'button[data-item-id^="authority"]',
#                 'a[aria-label*="Website" i]',
#                 'button[aria-label*="Website" i]',
#                 'a[data-tooltip="Open website"]',
#                 'a[data-tooltip*="website" i]']:
#         try:
#             el = await card.query_selector(sel)
#             if el:
#                 href = await el.get_attribute('href')
#                 if not href:
#                     # Buttons wrapping an inner <a> — check for nested href
#                     inner_a = await el.query_selector('a')
#                     if inner_a:
#                         href = await inner_a.get_attribute('href')
#                 return True, href
#         except Exception:
#             continue

#     # Last-resort check: a row containing the globe/public icon AND a
#     # visible .com/.net/etc domain text right next to it. This catches
#     # layout variants where the website row has no anchor tag at all
#     # (rare, but seen on some card renders).
#     try:
#         candidate_rows = await card.query_selector_all('[data-item-id]')
#         for row in candidate_rows:
#             item_id = (await row.get_attribute('data-item-id')) or ""
#             if 'authority' in item_id.lower():
#                 text = (await row.inner_text()).strip()
#                 if re.search(DOMAIN_TEXT_REGEX, text, re.IGNORECASE):
#                     href_el = await row.query_selector('a')
#                     href = await href_el.get_attribute('href') if href_el else None
#                     return True, href
#     except Exception:
#         pass

#     return False, None


# # ---------------------------------------------------------------------------
# # STEP C: DOMAIN MENTION CHECK — scroll Overview, look for any domain-like
# # text even without a clickable website button. Scoped to the card now,
# # not the whole page, so we never accidentally scan the search results list.
# # ---------------------------------------------------------------------------
# async def check_domain_mentioned_in_overview(card, page=None):
#     """
#     FIXED ORDER OF OPERATIONS: previously this scrolled the card by 400px
#     BEFORE reading any text. On cards where the website/domain row is
#     already visible near the top (very common — see Kin Dee / Fusion Taco
#     screenshots), that scroll pushed the exact row we needed to read out
#     of the visible/rendered area, causing inner_text() to miss it entirely
#     and the listing to get wrongly classified as a lead.

#     FIX: read the panel text FIRST, while everything is still in its
#     original scroll position. Only scroll afterward as a SECOND pass, to
#     also catch domains that are mentioned further down (e.g. in a
#     description or attributes section) that weren't visible initially.
#     Both passes' results are merged.

#     PASS 3 (new): if card-scoped reads still found nothing AND a page
#     handle was passed in, fall back to reading the right-hand detail
#     PANEL region directly via the page (not the results list). This
#     protects against any remaining card-boundary mis-scoping — even if
#     `card` ends up anchored one DOM level off, this pass reads a wider,
#     independently-selected container so a real domain like
#     runningoose.com or mussoandfrank.com can never be missed twice.
#     """
#     domains_found = set()

#     # PASS 1 — read immediately, no scrolling, catches the common case
#     # where the website/domain row is already visible (Kin Dee, Fusion Taco)
#     try:
#         panel_text_before = await card.inner_text()
#         for d in re.findall(DOMAIN_TEXT_REGEX, panel_text_before, re.IGNORECASE):
#             domains_found.add(d)
#     except Exception:
#         pass

#     # PASS 2 — now scroll down and check again, in case a domain is
#     # mentioned further down in the card (description, attributes, etc.)
#     try:
#         await card.evaluate("(el) => el.scrollBy(0, 400)")
#         await asyncio.sleep(random.uniform(1.0, 2.0))
#         panel_text_after = await card.inner_text()
#         for d in re.findall(DOMAIN_TEXT_REGEX, panel_text_after, re.IGNORECASE):
#             domains_found.add(d)
#     except Exception:
#         pass

#     # Scroll back to top so subsequent reads (address/phone) aren't
#     # affected by the scroll position we just changed.
#     try:
#         await card.evaluate("(el) => el.scrollTo(0, 0)")
#         await asyncio.sleep(random.uniform(0.3, 0.6))
#     except Exception:
#         pass

#     real_domains = [d for d in domains_found
#                      if not any(dir_d in d.lower() for dir_d in DIRECTORY_DOMAINS)]

#     # PASS 3 — page-wide safety net, only runs if passes 1-2 found nothing
#     if not real_domains and page is not None:
#         try:
#             wide_text = await page.evaluate("""
#                 () => {
#                     // Find the floating detail panel by locating the element
#                     // that contains an h1 AND is NOT the left-side results
#                     // feed (role="feed"). This independently re-derives a
#                     // read target instead of trusting the `card` handle.
#                     const h1s = Array.from(document.querySelectorAll('h1'));
#                     for (const h1 of h1s) {
#                         let el = h1;
#                         for (let i = 0; i < 14 && el.parentElement; i++) {
#                             el = el.parentElement;
#                             if (el.closest && el.closest('[role="feed"]')) continue;
#                             if (el.innerText && el.innerText.length > 200) {
#                                 return el.innerText;
#                             }
#                         }
#                     }
#                     return '';
#                 }
#             """)
#             for d in re.findall(DOMAIN_TEXT_REGEX, wide_text or "", re.IGNORECASE):
#                 if not any(dir_d in d.lower() for dir_d in DIRECTORY_DOMAINS):
#                     real_domains.append(d)
#                     logging.info(f"PASS 3 (page-wide fallback) caught domain: {d}")
#                     break
#         except Exception as e:
#             logging.warning(f"Pass 3 page-wide domain check failed: {e}")

#     return (len(real_domains) > 0), (real_domains[0] if real_domains else None)


# # ---------------------------------------------------------------------------
# # STEP D: READ THE CHROME ADDRESS BAR URL (page.url) — NEVER the Share
# # button link. This is the big, full URL like:
# #   https://www.google.com/maps/place/Above+All+Catering/@33.82,-117.99,15z/data=...
# # Name and coordinates are baked directly into it.
# # ---------------------------------------------------------------------------
# def parse_address_bar_url(url: str):
#     result = {'name': None, 'latitude': None, 'longitude': None, 'full_url': url}
#     if not url:
#         return result

#     name_match = re.search(r'/place/([^/@]+)', url)
#     if name_match:
#         decoded = urllib.parse.unquote_plus(name_match.group(1))
#         result['name'] = decoded.strip()

#     coord_match = re.search(r'@(-?\d+\.\d+),(-?\d+\.\d+)', url)
#     if coord_match:
#         result['latitude'] = coord_match.group(1)
#         result['longitude'] = coord_match.group(2)

#     return result


# # ---------------------------------------------------------------------------
# # STEP E: ADDRESS — read the address button text, scoped to the card
# # ---------------------------------------------------------------------------
# async def extract_address(card):
#     for sel in ['button[data-item-id="address"]',
#                 '[data-item-id="address"]',
#                 'button[aria-label*="Address" i]',
#                 'button[data-tooltip="Copy address"]']:
#         try:
#             el = await card.query_selector(sel)
#             if el:
#                 text = (await el.inner_text()).strip()
#                 if text and len(text) > 1:
#                     return text
#         except Exception:
#             continue
#     return None


# # ---------------------------------------------------------------------------
# # STEP F: PHONE — hover near the phone/tel element to trigger the "Copy
# # phone number" tooltip/button, then click it and read the clipboard.
# # Falls back to tel: href if the copy button isn't found. Scoped to card.
# # ---------------------------------------------------------------------------
# async def extract_phone(card, page, context):
#     # Try hovering first — Maps sometimes only renders the copy button on hover
#     try:
#         phone_area = await card.query_selector('[data-item-id*="phone"]')
#         if phone_area:
#             await phone_area.hover()
#             await asyncio.sleep(random.uniform(0.5, 1.0))
#     except Exception:
#         pass

#     # Try the explicit copy button -> clipboard
#     try:
#         copy_btn = await card.query_selector('button[data-tooltip="Copy phone number"]')
#         if not copy_btn:
#             copy_btn = await card.query_selector('button[aria-label*="Copy phone number" i]')
#         if copy_btn:
#             try:
#                 await context.grant_permissions(['clipboard-read', 'clipboard-write'])
#             except Exception:
#                 pass
#             await copy_btn.click()
#             await asyncio.sleep(0.5)
#             clipboard_text = await page.evaluate("navigator.clipboard.readText()")
#             clipboard_text = (clipboard_text or "").strip()
#             if clipboard_text and re.search(r'\d{3,}', clipboard_text):
#                 return clipboard_text
#     except Exception:
#         pass

#     # Fallback: tel: href
#     try:
#         tel_el = await card.query_selector('a[href^="tel:"]')
#         if tel_el:
#             href = await tel_el.get_attribute('href')
#             if href:
#                 return href.replace('tel:', '').strip()
#     except Exception:
#         pass

#     # Fallback: read visible text near the phone data-item
#     try:
#         phone_el = await card.query_selector('[data-item-id*="phone"]')
#         if phone_el:
#             text = (await phone_el.inner_text()).strip()
#             if text:
#                 return text
#     except Exception:
#         pass

#     # LAST RESORT — page-wide regex scan for a phone-shaped string. This
#     # protects against any remaining card-scoping edge case (same root
#     # cause as the missed website domains): if the phone row exists
#     # somewhere in the real detail panel but the `card` handle still
#     # didn't include it, this independently re-scans the page for the
#     # detail panel and pulls out anything matching a US/UK phone pattern.
#     try:
#         wide_text = await page.evaluate("""
#             () => {
#                 const h1s = Array.from(document.querySelectorAll('h1'));
#                 for (const h1 of h1s) {
#                     let el = h1;
#                     for (let i = 0; i < 14 && el.parentElement; i++) {
#                         el = el.parentElement;
#                         if (el.closest && el.closest('[role="feed"]')) continue;
#                         if (el.innerText && el.innerText.length > 200) {
#                             return el.innerText;
#                         }
#                     }
#                 }
#                 return '';
#             }
#         """)
#         phone_match = re.search(r'(\+?\d[\d\-\s()]{8,}\d)', wide_text or "")
#         if phone_match:
#             candidate = phone_match.group(1).strip()
#             digit_count = len(re.sub(r'\D', '', candidate))
#             if 7 <= digit_count <= 15:  # sane phone-number digit range
#                 logging.info(f"Phone found via page-wide fallback: {candidate}")
#                 return candidate
#     except Exception as e:
#         logging.warning(f"Page-wide phone fallback failed: {e}")

#     return None


# # ---------------------------------------------------------------------------
# # STEP G: EMAIL — scan Overview card text for an email pattern, scoped
# # ---------------------------------------------------------------------------
# async def extract_email(card):
#     try:
#         panel_text = await card.inner_text()
#         matches = re.findall(EMAIL_REGEX, panel_text)
#         matches = [m for m in matches if 'google' not in m.lower()]
#         return matches[0] if matches else None
#     except Exception:
#         return None


# # ---------------------------------------------------------------------------
# # STEP H: TIERED LEAD SCORING
# #   name only                      -> 30%
# #   name + address                 -> 50%
# #   name + address + phone         -> 85%
# #   name + address + phone + email -> 100%
# # ---------------------------------------------------------------------------
# def score_lead_clean(details):
#     """
#     Tiered lead scoring, exactly per spec:
#       name only                          -> 30%  (weak, manual review needed)
#       name + address                     -> 50%
#       name + address + phone             -> 70%
#       name + address + phone + email     -> 100%
#       (address + phone, no confirmed name match edge case) -> 85% safety tier
#     """
#     has_name = bool(details.get('name'))
#     has_address = bool(details.get('address'))
#     has_phone = bool(details.get('phone'))
#     has_email = bool(details.get('email'))

#     if not has_name:
#         return '0%'  # unusable, should not be saved as a lead at all

#     if has_address and has_phone and has_email:
#         return '100%'
#     if has_address and has_phone:
#         return '85%'
#     if has_address:
#         return '50%'
#     return '30%'  # name only


# # ---------------------------------------------------------------------------
# # MAIN PER-LISTING PROCESS — matches your numbered flow exactly
# # ---------------------------------------------------------------------------
# async def process_listing(page, card, context, debug_label=""):
#     details = {}

#     # Read the name FIRST (from address bar URL) so every print/log line
#     # below — including skip reasons — shows a real restaurant name
#     # instead of nothing. This doesn't change scoring, just visibility.
#     early_url_data = parse_address_bar_url(page.url)
#     early_name = early_url_data.get('name')
#     if not early_name:
#         try:
#             h1 = await card.query_selector('h1')
#             if h1:
#                 early_name = (await h1.inner_text()).strip()
#         except Exception:
#             pass
#     name_for_log = early_name or "Unknown listing"

#     # 1) Website button check FIRST (gatekeeper) — scoped to the card
#     has_site, website_url = await has_website_button(card)
#     details['has_website'] = has_site
#     details['website_url'] = website_url

#     if has_site:
#         print(f"    [READ] {name_for_log} -> website button found: {website_url}")
#         return details, False  # stop here, don't read anything else

#     # 2) Domain mentioned anywhere in Overview (scroll + scan) — scoped to card
#     domain_found, domain_text = await check_domain_mentioned_in_overview(card, page)
#     details['domain_mentioned_in_overview'] = domain_found
#     details['domain_text_found'] = domain_text

#     if domain_found:
#         print(f"    [READ] {name_for_log} -> no website button, but domain "
#               f"'{domain_text}' found in card text -> SKIP")
#     else:
#         print(f"    [READ] {name_for_log} -> no website button, no domain text -> LEAD CANDIDATE")

#     # 3) ALWAYS copy the address bar URL (page.url), regardless of whether
#     # other fields succeed — this is the safety net you asked for: even
#     # if name-reading fails elsewhere, the raw URL is captured.
#     url_data = parse_address_bar_url(page.url)
#     details['name'] = url_data['name']
#     details['latitude'] = url_data['latitude']
#     details['longitude'] = url_data['longitude']
#     details['maps_url'] = page.url  # the FULL chrome address bar link, never the share link

#     # If URL parsing somehow gave no name, try the card's own h1 as backup
#     if not details['name']:
#         try:
#             h1 = await card.query_selector('h1')
#             if h1:
#                 text = (await h1.inner_text()).strip()
#                 if text:
#                     details['name'] = text
#         except Exception:
#             pass

#     if not details['name']:
#         if DEBUG_SCREENSHOTS:
#             ts = datetime.now().strftime('%H%M%S')
#             shot_path = f'../data/debug_screenshots/fail_{debug_label}_{ts}.png'
#             try:
#                 await page.screenshot(path=shot_path)
#                 print(f"  [DEBUG] Name unreadable even from URL+h1. Screenshot: {shot_path}")
#             except Exception:
#                 pass
#         # Still return — we keep the maps_url so nothing is fully wasted,
#         # but this listing cannot become a lead without a name.
#         return details, False

#     # 4) Address (separate text field, not from URL) — scoped to card
#     details['address'] = await extract_address(card)

#     # 5) Phone — hover near tel button, click copy, read clipboard — scoped
#     details['phone'] = await extract_phone(card, page, context)

#     # 6) Email — scan Overview text — scoped to card
#     details['email'] = await extract_email(card)

#     details['owner_name'] = None  # filled by Agent 2

#     # 7) Tiered lead score
#     details['lead_stage'] = score_lead_clean(details)

#     is_confirmed_lead = (not has_site) and (not domain_found)
#     return details, is_confirmed_lead


# # ---------------------------------------------------------------------------
# # INTERNET RETRY WRAPPER
# # ---------------------------------------------------------------------------
# async def safe_goto(page, url, retries=MAX_INTERNET_RETRIES):
#     for attempt in range(1, retries + 1):
#         try:
#             await page.goto(url, timeout=30000)
#             return True
#         except Exception as e:
#             print(f"  [NETWORK ERROR] attempt {attempt}/{retries}: {e}")
#             logging.error(f"goto failed attempt {attempt}: {e}")
#             print(f"  Waiting {RETRY_WAIT_SECONDS}s and retrying... "
#                   f"(check your internet/VPN connection)")
#             await asyncio.sleep(RETRY_WAIT_SECONDS)
#     return False


# # ---------------------------------------------------------------------------
# # SCRAPE ONE AREA — clicks every listing top to bottom, opens each profile
# # ---------------------------------------------------------------------------
# async def scrape_one_area(page, context, state, city, area, existing_keys, leads, start_time, max_leads):
#     if area.strip().lower() == city.strip().lower():
#         query = f"{city} {state} restaurants"
#     else:
#         query = f"{area} {city} {state} restaurants"
#     print(f"\n[Agent 1] Searching: {query}")
#     logging.info(f"Searching: {query}")

#     ok = await safe_goto(page, f"https://www.google.com/maps/search/{query.replace(' ', '+')}")
#     if not ok:
#         print("[FATAL] Could not reach Google Maps after many retries. Skipping this area.")
#         return

#     await random_wait(5, 10)

#     try:
#         await page.wait_for_selector('[role="feed"]', timeout=20000)
#     except PWTimeout:
#         print(f"[WARNING] No results feed found for area '{area}'. Moving on.")
#         logging.warning(f"No feed for area: {area}")
#         return

#     await slow_scroll(page, times=4)
#     await random_wait(2, 4)

#     # Use role="article" or elements with a real aria-label — this avoids
#     # grabbing the feed's header row, sort buttons, or other non-listing
#     # elements that '[role="feed"] > div > div' was matching loosely.
#     listings = await page.query_selector_all('[role="feed"] [role="article"]')
#     if not listings:
#         # fallback selector if Maps' layout doesn't use role="article" this time
#         listings = await page.query_selector_all('[role="feed"] > div > div[jsaction]')
#     if not listings:
#         listings = await page.query_selector_all('[role="feed"] > div > div')
#     print(f"[Agent 1] Found {len(listings)} listings in {area}. Opening each profile, top to bottom...")

#     for i, listing in enumerate(listings):
#         elapsed_min = (time.time() - start_time) / 60
#         if elapsed_min >= HARD_TIME_LIMIT_MINUTES:
#             print(f"[Agent 1] Hard time limit ({HARD_TIME_LIMIT_MINUTES} min) reached. Stopping.")
#             return
#         if len(leads) >= max_leads:
#             print(f"[Agent 1] Reached target of {max_leads} leads.")
#             return

#         try:
#             # Re-fetch listing handles each loop since the DOM can shift after
#             # a panel closes/opens — stale element handles are a common cause
#             # of "click does nothing" bugs.
#             current_listings = await page.query_selector_all('[role="feed"] [role="article"]')
#             if not current_listings:
#                 current_listings = await page.query_selector_all('[role="feed"] > div > div[jsaction]')
#             if not current_listings:
#                 current_listings = await page.query_selector_all('[role="feed"] > div > div')
#             if i >= len(current_listings):
#                 break
#             listing = current_listings[i]

#             card = await open_listing_and_wait_for_panel(page, listing, debug_label=f"{area}_{i}")
#             if not card:
#                 print(f"  [WARNING] listing {i} — profile card never opened "
#                       f"(see data/debug_screenshots/ and logs/agent1.log for why)")
#                 continue

#             details, is_lead = await process_listing(page, card, context, debug_label=f"{area}_{i}")

#             if details.get('has_website'):
#                 name_hint = details.get('name') or 'listing'
#                 print(f"  [SKIP] {name_hint} — has website button")
#                 continue

#             if not details.get('name'):
#                 print(f"  [SKIP] listing {i} — could not determine name, link saved to debug log")
#                 continue

#             key = (details['name'].strip().lower(), city.strip().lower())
#             if key in existing_keys:
#                 print(f"  [DUPLICATE] {details['name']} — already scraped before, skipping")
#                 continue

#             if details.get('domain_mentioned_in_overview'):
#                 print(f"  [SKIP] {details['name']} — domain "
#                       f"'{details.get('domain_text_found')}' found in Overview text")
#                 continue

#             details['city'] = city
#             details['state'] = state
#             details['area'] = area
#             details['scraped_at'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
#             details['status'] = 'raw'

#             leads.append(details)
#             existing_keys.add(key)

#             print(f"  [LEAD {len(leads)}] {details['name']} — score {details['lead_stage']} "
#                   f"(addr:{'Y' if details.get('address') else 'N'} "
#                   f"phone:{'Y' if details.get('phone') else 'N'} "
#                   f"email:{'Y' if details.get('email') else 'N'})")
#             logging.info(f"LEAD: {details['name']}, score={details['lead_stage']}, "
#                          f"phone={details.get('phone')}, email={details.get('email')}, "
#                          f"url={details.get('maps_url')}")

#             await random_wait(3, 7)

#         except Exception as e:
#             print(f"  [ERROR] listing {i}: {e}")
#             logging.error(f"Error on listing {i} in {area}: {e}")
#             continue


# # ---------------------------------------------------------------------------
# # PUBLIC ENTRY POINT
# # ---------------------------------------------------------------------------
# async def scrape_maps(state: str, city: str, area: str, max_leads: int = DEFAULT_MAX_LEADS):
#     existing_keys, existing_count_list = load_existing_keys()
#     print(f"[Agent 1] Loaded {len(existing_keys)} previously scraped leads from raw_leads.json "
#           f"— these will be skipped automatically if seen again.")

#     leads = []
#     start_time = time.time()

#     expansion_list = generate_expansion_areas(area, city)

#     # If area is blank (city/state-only mode), the first query must be the
#     # bare city itself — not an empty string. Named-area mode is unchanged:
#     # it still tries the exact area first, then expands.
#     first_query = area.strip() if area and area.strip() else city
#     areas_to_try = [first_query] + expansion_list

#     print(f"[Agent 1] Area plan: will try '{first_query}' first, then expand through: "
#           f"{', '.join(expansion_list)} (only as needed).")

#     async with async_playwright() as p:
#         browser = await p.chromium.launch(
#             headless=HEADLESS,
#             slow_mo=SLOW_MO,
#             args=['--start-maximized']
#         )
#         context = await browser.new_context(
#             viewport={'width': random.randint(1200, 1400),
#                       'height': random.randint(700, 900)},
#             user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
#             permissions=['clipboard-read', 'clipboard-write']
#         )
#         page = await context.new_page()

#         for current_area in areas_to_try:
#             elapsed_min = (time.time() - start_time) / 60

#             if len(leads) >= max_leads:
#                 break
#             if elapsed_min >= HARD_TIME_LIMIT_MINUTES:
#                 print("[Agent 1] Hard time limit reached before finishing all areas.")
#                 break

#             try:
#                 await scrape_one_area(page, context, state, city, current_area,
#                                        existing_keys, leads, start_time, max_leads)
#             except Exception as e:
#                 print(f"[ERROR] Unexpected failure in area '{current_area}': {e}")
#                 logging.error(f"Area failure {current_area}: {e}")
#                 continue

#             if len(leads) < max_leads:
#                 print(f"[Agent 1] Only {len(leads)}/{max_leads} leads so far. "
#                       f"Expanding search to next neighboring area...")

#         await browser.close()

#     total_min = (time.time() - start_time) / 60
#     print(f"\n[Agent 1] Session complete. {len(leads)} leads found in {total_min:.1f} minutes "
#           f"across {len(areas_to_try)} area(s) attempted.")
#     return leads


# # ---------------------------------------------------------------------------
# # SAVE FUNCTIONS
# # ---------------------------------------------------------------------------
# def save_leads_json(leads: list):
#     os.makedirs('../data', exist_ok=True)
#     output_path = '../data/raw_leads.json'

#     existing = []
#     if os.path.exists(output_path):
#         with open(output_path, 'r', encoding='utf-8') as f:
#             try:
#                 existing = json.load(f)
#             except Exception:
#                 existing = []

#     existing_keys = {(l.get('name', '').strip().lower(), l.get('city', '').strip().lower())
#                       for l in existing}
#     new_leads = [l for l in leads
#                  if (l['name'].strip().lower(), l['city'].strip().lower()) not in existing_keys]

#     all_leads = existing + new_leads

#     with open(output_path, 'w', encoding='utf-8') as f:
#         json.dump(all_leads, f, indent=2, ensure_ascii=False)

#     print(f"[Agent 1] Saved {len(new_leads)} new leads to data/raw_leads.json")
#     return new_leads


# def save_leads_excel(leads: list):
#     from openpyxl import Workbook, load_workbook
#     os.makedirs('../data', exist_ok=True)

#     today = datetime.now().strftime('%d%m%Y')
#     output_path = f'../data/leads_{today}.xlsx'

#     headers = ['Name', 'Maps URL (Address Bar)', 'Latitude', 'Longitude',
#                'Address', 'Phone', 'Email', 'Owner Name',
#                'Area', 'City', 'State', 'Has Website',
#                'Domain Mentioned In Overview', 'Lead Score', 'Scraped At']

#     if os.path.exists(output_path):
#         wb = load_workbook(output_path)
#         ws = wb.active
#     else:
#         wb = Workbook()
#         ws = wb.active
#         ws.title = "Leads"
#         ws.append(headers)

#     for l in leads:
#         ws.append([
#             l.get('name'), l.get('maps_url'), l.get('latitude'), l.get('longitude'),
#             l.get('address'), l.get('phone'), l.get('email'), l.get('owner_name'),
#             l.get('area'), l.get('city'), l.get('state'),
#             l.get('has_website'), l.get('domain_mentioned_in_overview'),
#             l.get('lead_stage'), l.get('scraped_at')
#         ])

#     wb.save(output_path)
#     print(f"[Agent 1] Excel saved: {output_path}")
#     return output_path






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
from human_behavior import random_wait, slow_scroll, human_mouse_move
from config import (
    HEADLESS, SLOW_MO, DEFAULT_MAX_LEADS,
    SOFT_TIME_LIMIT_MINUTES, HARD_TIME_LIMIT_MINUTES,
    MAX_INTERNET_RETRIES, RETRY_WAIT_SECONDS,
    DEBUG_SCREENSHOTS
)

os.makedirs('../logs', exist_ok=True)
os.makedirs('../data/debug_screenshots', exist_ok=True)

logging.basicConfig(
    filename='../logs/agent1.log',
    level=logging.INFO,
    format='%(asctime)s - %(message)s'
)

EMAIL_REGEX = r'[\w.\-]+@[\w.\-]+\.\w{2,4}'
DIRECTORY_DOMAINS = ['yelp.com', 'tripadvisor.com', 'facebook.com', 'instagram.com',
                      'doordash.com', 'grubhub.com', 'ubereats.com', 'google.com',
                      'zomato.com', 'opentable.com', 'goo.gl']
DOMAIN_TEXT_REGEX = r'\b[a-zA-Z0-9-]+\.(?:com|net|org|co|io|menu|restaurant)\b'


# ---------------------------------------------------------------------------
# FIND THE REAL DETAIL CARD — div[role="main"] turned out to be ambiguous.
# Screenshots confirmed Google Maps uses a layout where the search RESULTS
# LIST stays visible on the left, and the business detail panel appears as
# a separate floating card next to/over the map. Both can sit inside
# elements that loosely match div[role="main"], which is exactly why we
# were reading "Results" / "Share" from the wrong panel even when the
# click itself worked fine.
#
# Fix: locate the detail card using its CLOSE BUTTON (the X in the top
# corner, visible in every screenshot) as an anchor — it is unique to the
# business card and never appears on the search results list. Then scope
# every subsequent read (name, address, phone, website) to within that
# specific card element instead of the whole page.
# ---------------------------------------------------------------------------
async def get_detail_card(page, max_wait_seconds=20, debug_label=""):
    """
    Returns the Playwright element handle for the actual business detail
    card, or None if it never appears within max_wait_seconds.

    BUG HISTORY:
    v1 — used button[aria-label="Close"] as anchor. Wrong: multiple
         hidden close buttons exist on the page even before any click.
    v2 — walked up from the h1 until hitting an ancestor containing a
         Directions button, and returned THAT ancestor as "the card."
         This was still wrong: on the real Maps DOM, the Directions/
         Save/Share row lives in a HEADER strip that is a sibling of —
         not a parent of — the scrollable body container that holds
         Menu/Website/Phone/Address/etc. Walking up only as far as the
         Directions button stopped one level too early, so `card` was
         scoped to the header only. inner_text() on that header never
         contained the website/phone rows, which is exactly why domain
         text in the body (runningoose.com, mussoandfrank.com, etc.)
         was invisible no matter how the regex/selectors were tuned —
         the text literally was not inside the card handle being read.

    FIX (v3): after finding the h1, climb parents and at EACH level check
    whether that ancestor's innerText ALREADY contains BOTH the address
    icon/button AND either a phone or website data-item-id. The first
    ancestor where this is true is the true scrollable panel, since it
    is the lowest common container that holds the entire profile body.
    This is more reliable than anchoring on any single button, because
    it requires the ancestor to actually contain the deeper content we
    need to read, not just be "near" the h1.
    """
    junk_titles = {"results", "share", "directions", "save", "nearby", ""}
    poll_interval = 0.5
    elapsed = 0.0

    while elapsed < max_wait_seconds:
        try:
            h1_elements = await page.query_selector_all('h1')
            for h1 in h1_elements:
                try:
                    text = (await h1.inner_text()).strip()
                except Exception:
                    continue
                if text and text.lower() not in junk_titles:
                    try:
                        card = await h1.evaluate_handle("""
                            (h1el) => {
                                let el = h1el;
                                let best = null;
                                for (let i = 0; i < 14; i++) {
                                    if (!el.parentElement) break;
                                    el = el.parentElement;

                                    const hasAddress = !!el.querySelector(
                                        '[data-item-id="address"], button[aria-label*="Address" i]'
                                    );
                                    const hasPhoneOrSite = !!el.querySelector(
                                        '[data-item-id*="phone"], [data-item-id*="authority"], a[href^="tel:"]'
                                    );

                                    // First ancestor that contains BOTH address
                                    // AND (phone or website) data is the real
                                    // scrollable body — this is what we want.
                                    if (hasAddress && hasPhoneOrSite) {
                                        return el;
                                    }

                                    // Keep the largest ancestor seen so far as a
                                    // fallback in case neither condition is ever
                                    // fully met (rare layout variants).
                                    if (!best || el.innerText.length > best.innerText.length) {
                                        best = el;
                                    }
                                }
                                return best || h1el.parentElement;
                            }
                        """)
                        card_el = card.as_element()
                        if card_el:
                            # Sanity check: does this card's text actually
                            # contain more than just the header strip?
                            try:
                                check_text = await card_el.inner_text()
                            except Exception:
                                check_text = ""
                            logging.info(f"Detail card found via h1 text: '{text}' "
                                         f"after {elapsed:.1f}s | card text length={len(check_text)}")
                            return card_el
                    except Exception as e:
                        logging.warning(f"Could not resolve card from h1: {e}")
                        continue
        except Exception as e:
            logging.warning(f"Polling error while waiting for card: {e}")

        await asyncio.sleep(poll_interval)
        elapsed += poll_interval

    logging.warning(f"No real business h1 appeared after {max_wait_seconds}s wait "
                     f"(checked every {poll_interval}s)")
    return None


# ---------------------------------------------------------------------------
# DYNAMIC AREA EXPANSION — works for ANY area name typed by the user, not
# just a hardcoded list of 3 cities. This was the actual bug: the old
# NEIGHBOR_AREAS dictionary only knew "hollywood", "downtown", "midtown" —
# any other input (e.g. "Pearland") returned an empty list and the agent
# had nowhere to expand to, so it silently stopped after one area.
# ---------------------------------------------------------------------------
def generate_expansion_areas(area: str, city: str):
    """
    Generates a list of fallback search terms to try if the original area
    doesn't yield enough leads. Uses directional prefixes (works for any
    area name) plus a final city-wide fallback with no area restriction.

    NEW: if area is blank (city/state-only mode), there is no named
    neighborhood to prefix directions onto, so we instead subdivide the
    CITY itself into directional zones (North Houston, South Houston,
    etc). This gives city-only input the same "more and more restaurants"
    expansion behavior the user asked for, without changing how named-area
    input behaves at all — that path is untouched below.
    """
    directions = ["North", "South", "East", "West", "Downtown", "Greater"]

    if not area or not area.strip():
        # City/state-only mode: subdivide the city itself directionally.
        # No final city-wide append needed here — the very first query
        # the caller runs IS the bare city, so subdivisions are the only
        # new ground left to cover.
        return [f"{d} {city}" for d in directions]

    expansions = [f"{d} {area}" for d in directions]
    # Final fallback: drop the specific area entirely, search the whole city
    expansions.append(city)
    return expansions


# ---------------------------------------------------------------------------
# DUPLICATE CHECK
# ---------------------------------------------------------------------------
def load_existing_keys():
    path = '../data/raw_leads.json'
    if not os.path.exists(path):
        return set(), []
    try:
        with open(path, 'r', encoding='utf-8') as f:
            existing = json.load(f)
        keys = {(l.get('name', '').strip().lower(), l.get('city', '').strip().lower())
                for l in existing if l.get('name')}
        return keys, existing
    except Exception as e:
        logging.error(f"Failed to load existing leads: {e}")
        return set(), []


# ---------------------------------------------------------------------------
# STEP A: CLICK THE LISTING AND WAIT FOR THE REAL DETAIL PANEL
# This is the #1 fix. Clicking is not enough — Maps can take a moment to
# actually swap the right-side panel into the full business profile. We
# wait for the panel's own h1 element to exist before doing anything else.
# We never touch the Share button — only the address bar URL (page.url).
# ---------------------------------------------------------------------------
async def open_listing_and_wait_for_panel(page, listing, timeout_ms=12000, debug_label=""):
    """
    Click a listing and verify we actually navigated into a real business
    profile card. Returns the scoped card element handle on success, or
    None on any failure.

    This used to check for h1 existence inside div[role="main"], which was
    wrong: screenshots confirmed Google Maps keeps the search RESULTS LIST
    visible on the left while the business detail appears as a separate
    floating card. Both can match div[role="main"] loosely, which is why
    "Results" and "Share" were being read as business names. Now we find
    the card via its unique close button and scope every read to within it.

    This version also adds full diagnostics so click failures are visible
    instead of silent: it logs what element was clicked, scrolls it into
    view first (off-screen elements can silently no-op a click), and saves
    a screenshot whenever the click doesn't result in a real profile.
    """
    url_before = page.url

    # Log what we're about to click, so failures are diagnosable
    try:
        tag = await listing.evaluate("el => el.tagName")
        aria = await listing.get_attribute('aria-label')
        cls = await listing.get_attribute('class')
        logging.info(f"Attempting click on: tag={tag}, aria-label={aria}, class={cls}")
    except Exception as e:
        logging.warning(f"Could not inspect listing element before click: {e}")

    # Scroll into view first — an element outside the visible viewport can
    # silently fail to register a real click in some Playwright/Chromium
    # combinations, especially inside a scrollable feed container.
    try:
        await listing.scroll_into_view_if_needed(timeout=5000)
        await asyncio.sleep(random.uniform(0.3, 0.6))
    except Exception as e:
        logging.warning(f"scroll_into_view_if_needed failed: {e}")

    try:
        await listing.click(timeout=8000)
    except Exception as e:
        logging.error(f"Normal click failed: {e}. Trying force click...")
        try:
            await listing.click(timeout=8000, force=True)
        except Exception as e2:
            logging.error(f"Force click also failed: {e2}")
            if DEBUG_SCREENSHOTS:
                await _save_failure_evidence(page, f"{debug_label}_click_exception")
            return False

    await random_wait(2, 4)
    await human_mouse_move(page)

    # Hard gate: wait specifically for the URL to become a /maps/place/ URL
    try:
        await page.wait_for_url('**/maps/place/**', timeout=timeout_ms)
    except PWTimeout:
        logging.warning(f"URL never became /maps/place/. url_before={url_before}, "
                         f"url_after={page.url}")
        if DEBUG_SCREENSHOTS:
            await _save_failure_evidence(page, f"{debug_label}_no_place_url")
        return False

    current_url = page.url
    if current_url == url_before or '/maps/place/' not in current_url:
        logging.warning(f"URL check failed even after wait_for_url. url={current_url}")
        if DEBUG_SCREENSHOTS:
            await _save_failure_evidence(page, f"{debug_label}_url_mismatch")
        return False

    # Confirm the detail card itself rendered, using active polling for a
    # real (non-junk) business name h1, instead of a single fixed-timeout
    # check on an ambiguous close button selector.
    card = await get_detail_card(page, max_wait_seconds=20, debug_label=debug_label)
    if not card:
        logging.warning(f"No real business card detected at url={current_url}")
        if DEBUG_SCREENSHOTS:
            await _save_failure_evidence(page, f"{debug_label}_no_card")
        return None

    await asyncio.sleep(random.uniform(1.0, 2.0))
    return card


async def _save_failure_evidence(page, label):
    """Save a screenshot + the page's current URL/title to a log file so
    click failures can actually be diagnosed instead of just counted."""
    ts = datetime.now().strftime('%H%M%S_%f')
    shot_path = f'../data/debug_screenshots/{label}_{ts}.png'
    try:
        await page.screenshot(path=shot_path)
        logging.info(f"Saved failure screenshot: {shot_path} | url={page.url}")
    except Exception as e:
        logging.error(f"Could not save failure screenshot: {e}")


# ---------------------------------------------------------------------------
# STEP B: WEBSITE BUTTON CHECK — gatekeeper, checked first
# ---------------------------------------------------------------------------
async def has_website_button(card):
    # Expanded selector list — Maps renders the website row inconsistently:
    # sometimes a plain <a>, sometimes a <button> wrapping an <a>, and the
    # data-item-id can be "authority" or start with "authority" followed
    # by extra suffix characters depending on the card layout variant.
    for sel in ['a[data-item-id="authority"]',
                'a[data-item-id^="authority"]',
                'button[data-item-id="authority"]',
                'button[data-item-id^="authority"]',
                'a[aria-label*="Website" i]',
                'button[aria-label*="Website" i]',
                'a[data-tooltip="Open website"]',
                'a[data-tooltip*="website" i]']:
        try:
            el = await card.query_selector(sel)
            if el:
                href = await el.get_attribute('href')
                if not href:
                    # Buttons wrapping an inner <a> — check for nested href
                    inner_a = await el.query_selector('a')
                    if inner_a:
                        href = await inner_a.get_attribute('href')
                return True, href
        except Exception:
            continue

    # Last-resort check: a row containing the globe/public icon AND a
    # visible .com/.net/etc domain text right next to it. This catches
    # layout variants where the website row has no anchor tag at all
    # (rare, but seen on some card renders).
    try:
        candidate_rows = await card.query_selector_all('[data-item-id]')
        for row in candidate_rows:
            item_id = (await row.get_attribute('data-item-id')) or ""
            if 'authority' in item_id.lower():
                text = (await row.inner_text()).strip()
                if re.search(DOMAIN_TEXT_REGEX, text, re.IGNORECASE):
                    href_el = await row.query_selector('a')
                    href = await href_el.get_attribute('href') if href_el else None
                    return True, href
    except Exception:
        pass

    return False, None


# ---------------------------------------------------------------------------
# STEP C: DOMAIN MENTION CHECK — scroll Overview, look for any domain-like
# text even without a clickable website button. Scoped to the card now,
# not the whole page, so we never accidentally scan the search results list.
# ---------------------------------------------------------------------------
async def check_domain_mentioned_in_overview(card, page=None):
    """
    FIXED ORDER OF OPERATIONS: previously this scrolled the card by 400px
    BEFORE reading any text. On cards where the website/domain row is
    already visible near the top (very common — see Kin Dee / Fusion Taco
    screenshots), that scroll pushed the exact row we needed to read out
    of the visible/rendered area, causing inner_text() to miss it entirely
    and the listing to get wrongly classified as a lead.

    FIX: read the panel text FIRST, while everything is still in its
    original scroll position. Only scroll afterward as a SECOND pass, to
    also catch domains that are mentioned further down (e.g. in a
    description or attributes section) that weren't visible initially.
    Both passes' results are merged.

    PASS 3 (new): if card-scoped reads still found nothing AND a page
    handle was passed in, fall back to reading the right-hand detail
    PANEL region directly via the page (not the results list). This
    protects against any remaining card-boundary mis-scoping — even if
    `card` ends up anchored one DOM level off, this pass reads a wider,
    independently-selected container so a real domain like
    runningoose.com or mussoandfrank.com can never be missed twice.
    """
    domains_found = set()

    # PASS 1 — read immediately, no scrolling, catches the common case
    # where the website/domain row is already visible (Kin Dee, Fusion Taco)
    try:
        panel_text_before = await card.inner_text()
        for d in re.findall(DOMAIN_TEXT_REGEX, panel_text_before, re.IGNORECASE):
            domains_found.add(d)
    except Exception:
        pass

    # PASS 2 — now scroll down and check again, in case a domain is
    # mentioned further down in the card (description, attributes, etc.)
    try:
        await card.evaluate("(el) => el.scrollBy(0, 400)")
        await asyncio.sleep(random.uniform(1.0, 2.0))
        panel_text_after = await card.inner_text()
        for d in re.findall(DOMAIN_TEXT_REGEX, panel_text_after, re.IGNORECASE):
            domains_found.add(d)
    except Exception:
        pass

    # Scroll back to top so subsequent reads (address/phone) aren't
    # affected by the scroll position we just changed.
    try:
        await card.evaluate("(el) => el.scrollTo(0, 0)")
        await asyncio.sleep(random.uniform(0.3, 0.6))
    except Exception:
        pass

    real_domains = [d for d in domains_found
                     if not any(dir_d in d.lower() for dir_d in DIRECTORY_DOMAINS)]

    # PASS 3 — page-wide safety net, only runs if passes 1-2 found nothing
    if not real_domains and page is not None:
        try:
            wide_text = await page.evaluate("""
                () => {
                    // Find the floating detail panel by locating the element
                    // that contains an h1 AND is NOT the left-side results
                    // feed (role="feed"). This independently re-derives a
                    // read target instead of trusting the `card` handle.
                    const h1s = Array.from(document.querySelectorAll('h1'));
                    for (const h1 of h1s) {
                        let el = h1;
                        for (let i = 0; i < 14 && el.parentElement; i++) {
                            el = el.parentElement;
                            if (el.closest && el.closest('[role="feed"]')) continue;
                            if (el.innerText && el.innerText.length > 200) {
                                return el.innerText;
                            }
                        }
                    }
                    return '';
                }
            """)
            for d in re.findall(DOMAIN_TEXT_REGEX, wide_text or "", re.IGNORECASE):
                if not any(dir_d in d.lower() for dir_d in DIRECTORY_DOMAINS):
                    real_domains.append(d)
                    logging.info(f"PASS 3 (page-wide fallback) caught domain: {d}")
                    break
        except Exception as e:
            logging.warning(f"Pass 3 page-wide domain check failed: {e}")

    return (len(real_domains) > 0), (real_domains[0] if real_domains else None)


# ---------------------------------------------------------------------------
# STEP D: READ THE CHROME ADDRESS BAR URL (page.url) — NEVER the Share
# button link. This is the big, full URL like:
#   https://www.google.com/maps/place/Above+All+Catering/@33.82,-117.99,15z/data=...
# Name and coordinates are baked directly into it.
# ---------------------------------------------------------------------------
def parse_address_bar_url(url: str):
    result = {'name': None, 'latitude': None, 'longitude': None, 'full_url': url}
    if not url:
        return result

    name_match = re.search(r'/place/([^/@]+)', url)
    if name_match:
        decoded = urllib.parse.unquote_plus(name_match.group(1))
        result['name'] = decoded.strip()

    coord_match = re.search(r'@(-?\d+\.\d+),(-?\d+\.\d+)', url)
    if coord_match:
        result['latitude'] = coord_match.group(1)
        result['longitude'] = coord_match.group(2)

    return result


# ---------------------------------------------------------------------------
# STEP E: ADDRESS — read the address button text, scoped to the card
# ---------------------------------------------------------------------------
async def extract_address(card):
    for sel in ['button[data-item-id="address"]',
                '[data-item-id="address"]',
                'button[aria-label*="Address" i]',
                'button[data-tooltip="Copy address"]']:
        try:
            el = await card.query_selector(sel)
            if el:
                text = (await el.inner_text()).strip()
                if text and len(text) > 1:
                    return text
        except Exception:
            continue
    return None


# ---------------------------------------------------------------------------
# STEP F: PHONE — hover near the phone/tel element to trigger the "Copy
# phone number" tooltip/button, then click it and read the clipboard.
# Falls back to tel: href if the copy button isn't found. Scoped to card.
# ---------------------------------------------------------------------------
async def extract_phone(card, page, context):
    # Try hovering first — Maps sometimes only renders the copy button on hover
    try:
        phone_area = await card.query_selector('[data-item-id*="phone"]')
        if phone_area:
            await phone_area.hover()
            await asyncio.sleep(random.uniform(0.5, 1.0))
    except Exception:
        pass

    # Try the explicit copy button -> clipboard
    try:
        copy_btn = await card.query_selector('button[data-tooltip="Copy phone number"]')
        if not copy_btn:
            copy_btn = await card.query_selector('button[aria-label*="Copy phone number" i]')
        if copy_btn:
            try:
                await context.grant_permissions(['clipboard-read', 'clipboard-write'])
            except Exception:
                pass
            await copy_btn.click()
            await asyncio.sleep(0.5)
            clipboard_text = await page.evaluate("navigator.clipboard.readText()")
            clipboard_text = (clipboard_text or "").strip()
            if clipboard_text and re.search(r'\d{3,}', clipboard_text):
                return clipboard_text
    except Exception:
        pass

    # Fallback: tel: href
    try:
        tel_el = await card.query_selector('a[href^="tel:"]')
        if tel_el:
            href = await tel_el.get_attribute('href')
            if href:
                return href.replace('tel:', '').strip()
    except Exception:
        pass

    # Fallback: read visible text near the phone data-item
    try:
        phone_el = await card.query_selector('[data-item-id*="phone"]')
        if phone_el:
            text = (await phone_el.inner_text()).strip()
            if text:
                return text
    except Exception:
        pass

    # LAST RESORT — page-wide regex scan for a phone-shaped string. This
    # protects against any remaining card-scoping edge case (same root
    # cause as the missed website domains): if the phone row exists
    # somewhere in the real detail panel but the `card` handle still
    # didn't include it, this independently re-scans the page for the
    # detail panel and pulls out anything matching a US/UK phone pattern.
    try:
        wide_text = await page.evaluate("""
            () => {
                const h1s = Array.from(document.querySelectorAll('h1'));
                for (const h1 of h1s) {
                    let el = h1;
                    for (let i = 0; i < 14 && el.parentElement; i++) {
                        el = el.parentElement;
                        if (el.closest && el.closest('[role="feed"]')) continue;
                        if (el.innerText && el.innerText.length > 200) {
                            return el.innerText;
                        }
                    }
                }
                return '';
            }
        """)
        phone_match = re.search(r'(\+?\d[\d\-\s()]{8,}\d)', wide_text or "")
        if phone_match:
            candidate = phone_match.group(1).strip()
            digit_count = len(re.sub(r'\D', '', candidate))
            if 7 <= digit_count <= 15:  # sane phone-number digit range
                logging.info(f"Phone found via page-wide fallback: {candidate}")
                return candidate
    except Exception as e:
        logging.warning(f"Page-wide phone fallback failed: {e}")

    return None


# ---------------------------------------------------------------------------
# STEP G: EMAIL — scan Overview card text for an email pattern, scoped
# ---------------------------------------------------------------------------
async def extract_email(card):
    try:
        panel_text = await card.inner_text()
        matches = re.findall(EMAIL_REGEX, panel_text)
        matches = [m for m in matches if 'google' not in m.lower()]
        return matches[0] if matches else None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# STEP H: TIERED LEAD SCORING
#   name only                      -> 30%
#   name + address                 -> 50%
#   name + address + phone         -> 85%
#   name + address + phone + email -> 100%
# ---------------------------------------------------------------------------
def score_lead_clean(details):
    """
    Tiered lead scoring, exactly per spec:
      name only                          -> 30%  (weak, manual review needed)
      name + address                     -> 50%
      name + address + phone             -> 70%
      name + address + phone + email     -> 100%
      (address + phone, no confirmed name match edge case) -> 85% safety tier
    """
    has_name = bool(details.get('name'))
    has_address = bool(details.get('address'))
    has_phone = bool(details.get('phone'))
    has_email = bool(details.get('email'))

    if not has_name:
        return '0%'  # unusable, should not be saved as a lead at all

    if has_address and has_phone and has_email:
        return '100%'
    if has_address and has_phone:
        return '85%'
    if has_address:
        return '50%'
    return '30%'  # name only


# ---------------------------------------------------------------------------
# MAIN PER-LISTING PROCESS — matches your numbered flow exactly
# ---------------------------------------------------------------------------
async def process_listing(page, card, context, debug_label="", collect_mode="no_website_only"):
    """
    collect_mode controls what happens when a website IS found:
      "no_website_only" (default) — current restaurant-niche behavior.
          Stops immediately the moment a website button is found, since
          a website means this listing is NOT a lead for "build me a
          website" outreach. Nothing below the website check is read.
      "all" — for niches like dentists, HVAC, lawyers, roofers where the
          business is sold differently (AI booking agents, automation,
          retainers) regardless of whether they already have a website.
          In this mode the agent keeps reading address/phone/email even
          when has_website is True, so no contact info is thrown away.
          The website status is still recorded — it becomes useful
          SEGMENTATION data (e.g. "has old website -> automation pitch"
          vs "no website -> new website pitch") instead of a hard filter.
    """
    details = {}

    # Read the name FIRST (from address bar URL) so every print/log line
    # below — including skip reasons — shows a real restaurant name
    # instead of nothing. This doesn't change scoring, just visibility.
    early_url_data = parse_address_bar_url(page.url)
    early_name = early_url_data.get('name')
    if not early_name:
        try:
            h1 = await card.query_selector('h1')
            if h1:
                early_name = (await h1.inner_text()).strip()
        except Exception:
            pass
    name_for_log = early_name or "Unknown listing"

    # 1) Website button check — gatekeeper ONLY in no_website_only mode
    has_site, website_url = await has_website_button(card)
    details['has_website'] = has_site
    details['website_url'] = website_url

    if has_site and collect_mode == "no_website_only":
        print(f"    [READ] {name_for_log} -> website button found: {website_url} -> SKIP (no_website_only mode)")
        return details, False  # stop here, don't read anything else

    if has_site:
        print(f"    [READ] {name_for_log} -> website button found: {website_url} -> KEEP (collect_mode=all)")

    # 2) Domain mentioned anywhere in Overview (scroll + scan) — scoped to card
    domain_found, domain_text = await check_domain_mentioned_in_overview(card, page)
    details['domain_mentioned_in_overview'] = domain_found
    details['domain_text_found'] = domain_text

    if not has_site:
        if domain_found:
            print(f"    [READ] {name_for_log} -> no website button, but domain "
                  f"'{domain_text}' found in card text -> "
                  f"{'SKIP' if collect_mode == 'no_website_only' else 'KEEP (collect_mode=all)'}")
        else:
            print(f"    [READ] {name_for_log} -> no website button, no domain text -> LEAD CANDIDATE")

    # In no_website_only mode, a domain mention is still a hard skip even
    # without a clickable button (unchanged restaurant-niche behavior).
    if domain_found and collect_mode == "no_website_only":
        details['name'] = name_for_log if name_for_log != "Unknown listing" else None
        details['maps_url'] = page.url
        return details, False

    # 3) ALWAYS copy the address bar URL (page.url), regardless of whether
    # other fields succeed — this is the safety net you asked for: even
    # if name-reading fails elsewhere, the raw URL is captured.
    url_data = parse_address_bar_url(page.url)
    details['name'] = url_data['name']
    details['latitude'] = url_data['latitude']
    details['longitude'] = url_data['longitude']
    details['maps_url'] = page.url  # the FULL chrome address bar link, never the share link

    # If URL parsing somehow gave no name, try the card's own h1 as backup
    if not details['name']:
        try:
            h1 = await card.query_selector('h1')
            if h1:
                text = (await h1.inner_text()).strip()
                if text:
                    details['name'] = text
        except Exception:
            pass

    if not details['name']:
        if DEBUG_SCREENSHOTS:
            ts = datetime.now().strftime('%H%M%S')
            shot_path = f'../data/debug_screenshots/fail_{debug_label}_{ts}.png'
            try:
                await page.screenshot(path=shot_path)
                print(f"  [DEBUG] Name unreadable even from URL+h1. Screenshot: {shot_path}")
            except Exception:
                pass
        # Still return — we keep the maps_url so nothing is fully wasted,
        # but this listing cannot become a lead without a name.
        return details, False

    # 4) Address (separate text field, not from URL) — scoped to card
    details['address'] = await extract_address(card)

    # 5) Phone — hover near tel button, click copy, read clipboard — scoped
    details['phone'] = await extract_phone(card, page, context)

    # 6) Email — scan Overview text — scoped to card
    details['email'] = await extract_email(card)

    details['owner_name'] = None  # filled by Agent 2

    # 7) Tiered lead score
    details['lead_stage'] = score_lead_clean(details)

    if collect_mode == "all":
        # Every listing with a usable name is kept — website status is
        # segmentation data, not a filter. This is the "sell automation to
        # businesses that already have a website" mode.
        is_confirmed_lead = bool(details.get('name'))
    else:
        is_confirmed_lead = (not has_site) and (not domain_found)

    return details, is_confirmed_lead


# ---------------------------------------------------------------------------
# INTERNET RETRY WRAPPER
# ---------------------------------------------------------------------------
async def safe_goto(page, url, retries=MAX_INTERNET_RETRIES):
    for attempt in range(1, retries + 1):
        try:
            await page.goto(url, timeout=30000)
            return True
        except Exception as e:
            print(f"  [NETWORK ERROR] attempt {attempt}/{retries}: {e}")
            logging.error(f"goto failed attempt {attempt}: {e}")
            print(f"  Waiting {RETRY_WAIT_SECONDS}s and retrying... "
                  f"(check your internet/VPN connection)")
            await asyncio.sleep(RETRY_WAIT_SECONDS)
    return False


# ---------------------------------------------------------------------------
# SCRAPE ONE AREA — clicks every listing top to bottom, opens each profile
# ---------------------------------------------------------------------------
async def scrape_one_area(page, context, state, city, area, niche, existing_keys, leads,
                           start_time, max_leads, collect_mode="no_website_only"):
    if area.strip().lower() == city.strip().lower():
        query = f"{city} {state} {niche}"
    else:
        query = f"{area} {city} {state} {niche}"
    print(f"\n[Agent 1] Searching: {query}")
    logging.info(f"Searching: {query}")

    ok = await safe_goto(page, f"https://www.google.com/maps/search/{query.replace(' ', '+')}")
    if not ok:
        print("[FATAL] Could not reach Google Maps after many retries. Skipping this area.")
        return

    await random_wait(5, 10)

    try:
        await page.wait_for_selector('[role="feed"]', timeout=20000)
    except PWTimeout:
        print(f"[WARNING] No results feed found for area '{area}'. Moving on.")
        logging.warning(f"No feed for area: {area}")
        return

    await slow_scroll(page, times=4)
    await random_wait(2, 4)

    # Use role="article" or elements with a real aria-label — this avoids
    # grabbing the feed's header row, sort buttons, or other non-listing
    # elements that '[role="feed"] > div > div' was matching loosely.
    listings = await page.query_selector_all('[role="feed"] [role="article"]')
    if not listings:
        # fallback selector if Maps' layout doesn't use role="article" this time
        listings = await page.query_selector_all('[role="feed"] > div > div[jsaction]')
    if not listings:
        listings = await page.query_selector_all('[role="feed"] > div > div')
    print(f"[Agent 1] Found {len(listings)} listings in {area}. Opening each profile, top to bottom...")

    for i, listing in enumerate(listings):
        elapsed_min = (time.time() - start_time) / 60
        if elapsed_min >= HARD_TIME_LIMIT_MINUTES:
            print(f"[Agent 1] Hard time limit ({HARD_TIME_LIMIT_MINUTES} min) reached. Stopping.")
            return
        if len(leads) >= max_leads:
            print(f"[Agent 1] Reached target of {max_leads} leads.")
            return

        try:
            # Re-fetch listing handles each loop since the DOM can shift after
            # a panel closes/opens — stale element handles are a common cause
            # of "click does nothing" bugs.
            current_listings = await page.query_selector_all('[role="feed"] [role="article"]')
            if not current_listings:
                current_listings = await page.query_selector_all('[role="feed"] > div > div[jsaction]')
            if not current_listings:
                current_listings = await page.query_selector_all('[role="feed"] > div > div')
            if i >= len(current_listings):
                break
            listing = current_listings[i]

            card = await open_listing_and_wait_for_panel(page, listing, debug_label=f"{area}_{i}")
            if not card:
                print(f"  [WARNING] listing {i} — profile card never opened "
                      f"(see data/debug_screenshots/ and logs/agent1.log for why)")
                continue

            details, is_lead = await process_listing(page, card, context,
                                                       debug_label=f"{area}_{i}",
                                                       collect_mode=collect_mode)

            # In no_website_only mode (restaurant-style niches), a website
            # or domain mention is a hard skip — unchanged from before.
            # In "all" mode (dentists/HVAC/lawyers/etc), we keep listings
            # regardless of website status; has_website becomes data on
            # the lead, not a filter.
            if collect_mode == "no_website_only":
                if details.get('has_website'):
                    name_hint = details.get('name') or 'listing'
                    print(f"  [SKIP] {name_hint} — has website button")
                    continue

                if details.get('domain_mentioned_in_overview'):
                    print(f"  [SKIP] {details.get('name', 'listing')} — domain "
                          f"'{details.get('domain_text_found')}' found in Overview text")
                    continue

            if not details.get('name'):
                print(f"  [SKIP] listing {i} — could not determine name, link saved to debug log")
                continue

            key = (details['name'].strip().lower(), city.strip().lower())
            if key in existing_keys:
                print(f"  [DUPLICATE] {details['name']} — already scraped before, skipping")
                continue

            details['city'] = city
            details['state'] = state
            details['area'] = area
            details['niche'] = niche
            details['collect_mode'] = collect_mode
            # Segmentation hint for Agent 2/email personalization — tells
            # the next stage which pitch this lead belongs in, without
            # needing to re-derive it from has_website later.
            details['pitch_category'] = (
                'new_website' if not details.get('has_website')
                else 'automation_upsell'
            )
            details['scraped_at'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            details['status'] = 'raw'

            leads.append(details)
            existing_keys.add(key)

            print(f"  [LEAD {len(leads)}] {details['name']} — score {details['lead_stage']} "
                  f"(addr:{'Y' if details.get('address') else 'N'} "
                  f"phone:{'Y' if details.get('phone') else 'N'} "
                  f"email:{'Y' if details.get('email') else 'N'})")
            logging.info(f"LEAD: {details['name']}, score={details['lead_stage']}, "
                         f"phone={details.get('phone')}, email={details.get('email')}, "
                         f"url={details.get('maps_url')}")

            await random_wait(3, 7)

        except Exception as e:
            print(f"  [ERROR] listing {i}: {e}")
            logging.error(f"Error on listing {i} in {area}: {e}")
            continue


# ---------------------------------------------------------------------------
# PUBLIC ENTRY POINT
# ---------------------------------------------------------------------------
# Niches where "no website" is the actual qualifying condition for the
# pitch (you're selling them their FIRST website). Anything not in this
# set defaults to "all" mode — collect every business regardless of
# website status, since the pitch for those niches (AI booking agents,
# automation, retainers, SEO) applies whether or not they already have
# a site. This list can grow over time; it does not need to be exhaustive
# on day one, since collect_mode can always be overridden explicitly too.
NO_WEBSITE_REQUIRED_NICHES = {"restaurants", "restaurant", "cafes", "cafe"}


def infer_collect_mode(niche: str) -> str:
    return "no_website_only" if niche.strip().lower() in NO_WEBSITE_REQUIRED_NICHES else "all"


async def scrape_maps(state: str, city: str, area: str, niche: str = "restaurants",
                       max_leads: int = DEFAULT_MAX_LEADS, collect_mode: str = None):
    """
    collect_mode: pass "no_website_only" or "all" explicitly to override
    the automatic niche-based default. Leave as None to let the agent
    decide based on niche — restaurants stay in the proven "no website
    only" mode, everything else (dentists, HVAC, lawyers, roofers, etc.)
    defaults to "all" mode so existing-website businesses are captured
    too, for AI booking agents / automation / retainer pitches.
    """
    if collect_mode is None:
        collect_mode = infer_collect_mode(niche)

    existing_keys, existing_count_list = load_existing_keys()
    print(f"[Agent 1] Loaded {len(existing_keys)} previously scraped leads from raw_leads.json "
          f"— these will be skipped automatically if seen again.")
    print(f"[Agent 1] Collection mode: '{collect_mode}' "
          f"({'filtering to no-website businesses only' if collect_mode == 'no_website_only' else 'collecting ALL businesses regardless of website status'})")

    leads = []
    start_time = time.time()

    expansion_list = generate_expansion_areas(area, city)

    # If area is blank (city/state-only mode), the first query must be the
    # bare city itself — not an empty string. Named-area mode is unchanged:
    # it still tries the exact area first, then expands.
    first_query = area.strip() if area and area.strip() else city
    areas_to_try = [first_query] + expansion_list

    print(f"[Agent 1] Niche: '{niche}' | Area plan: will try '{first_query}' first, then expand through: "
          f"{', '.join(expansion_list)} (only as needed).")

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=HEADLESS,
            slow_mo=SLOW_MO,
            args=['--start-maximized']
        )
        context = await browser.new_context(
            viewport={'width': random.randint(1200, 1400),
                      'height': random.randint(700, 900)},
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            permissions=['clipboard-read', 'clipboard-write']
        )
        page = await context.new_page()

        for current_area in areas_to_try:
            elapsed_min = (time.time() - start_time) / 60

            if len(leads) >= max_leads:
                break
            if elapsed_min >= HARD_TIME_LIMIT_MINUTES:
                print("[Agent 1] Hard time limit reached before finishing all areas.")
                break

            try:
                await scrape_one_area(page, context, state, city, current_area, niche,
                                       existing_keys, leads, start_time, max_leads,
                                       collect_mode=collect_mode)
            except Exception as e:
                print(f"[ERROR] Unexpected failure in area '{current_area}': {e}")
                logging.error(f"Area failure {current_area}: {e}")
                continue

            if len(leads) < max_leads:
                print(f"[Agent 1] Only {len(leads)}/{max_leads} leads so far. "
                      f"Expanding search to next neighboring area...")

        await browser.close()

    total_min = (time.time() - start_time) / 60
    print(f"\n[Agent 1] Session complete. {len(leads)} leads found in {total_min:.1f} minutes "
          f"across {len(areas_to_try)} area(s) attempted.")
    return leads


# ---------------------------------------------------------------------------
# SAVE FUNCTIONS
# ---------------------------------------------------------------------------
def save_leads_json(leads: list):
    os.makedirs('../data', exist_ok=True)
    output_path = '../data/raw_leads.json'

    existing = []
    if os.path.exists(output_path):
        with open(output_path, 'r', encoding='utf-8') as f:
            try:
                existing = json.load(f)
            except Exception:
                existing = []

    existing_keys = {(l.get('name', '').strip().lower(), l.get('city', '').strip().lower())
                      for l in existing}
    new_leads = [l for l in leads
                 if (l['name'].strip().lower(), l['city'].strip().lower()) not in existing_keys]

    all_leads = existing + new_leads

    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(all_leads, f, indent=2, ensure_ascii=False)

    print(f"[Agent 1] Saved {len(new_leads)} new leads to data/raw_leads.json")
    return new_leads


def save_leads_excel(leads: list):
    from openpyxl import Workbook, load_workbook
    os.makedirs('../data', exist_ok=True)

    today = datetime.now().strftime('%d%m%Y')
    output_path = f'../data/leads_{today}.xlsx'

    headers = ['Name', 'Niche', 'Pitch Category', 'Maps URL (Address Bar)', 'Latitude', 'Longitude',
               'Address', 'Phone', 'Email', 'Owner Name',
               'Area', 'City', 'State', 'Has Website',
               'Domain Mentioned In Overview', 'Lead Score', 'Collect Mode', 'Scraped At']

    if os.path.exists(output_path):
        wb = load_workbook(output_path)
        ws = wb.active
    else:
        wb = Workbook()
        ws = wb.active
        ws.title = "Leads"
        ws.append(headers)

    for l in leads:
        ws.append([
            l.get('name'), l.get('niche', 'restaurants'), l.get('pitch_category', 'new_website'),
            l.get('maps_url'), l.get('latitude'), l.get('longitude'),
            l.get('address'), l.get('phone'), l.get('email'), l.get('owner_name'),
            l.get('area'), l.get('city'), l.get('state'),
            l.get('has_website'), l.get('domain_mentioned_in_overview'),
            l.get('lead_stage'), l.get('collect_mode', 'no_website_only'), l.get('scraped_at')
        ])

    wb.save(output_path)
    print(f"[Agent 1] Excel saved: {output_path}")
    return output_path