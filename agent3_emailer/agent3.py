"""
AGENT 3 — COLD EMAIL OUTREACH & FOLLOW-UP SYSTEM
==================================================
Reads qualified_leads.xlsx (output of Agent 2), sends personalised cold
emails via Gmail API, schedules follow-ups after 5 days, and logs
everything in SQLite so duplicates are impossible.

FIRST-TIME GMAIL SETUP (one time only — takes ~10 minutes):
  1. Go to https://console.cloud.google.com
  2. Click "New Project" -> name it anything -> Create
  3. Search "Gmail API" -> Enable it
  4. Left menu -> Credentials -> Create Credentials -> OAuth 2.0 Client ID
  5. Application type -> Desktop App -> Create
  6. Download JSON -> save as  credentials.json  in this folder
  7. Run:  python agent3.py
     A browser opens -> log in with your Gmail -> Allow
  8. token.json is saved automatically. Future runs need no browser.

COST: Completely free. Gmail API limit is 500 emails/day. You need 5.

INPUT:  ../data/qualified_leads.xlsx
        Required columns: Name, Email
        Optional columns: City, Phone, Facebook URL, Demo Link

OUTPUT: Emails sent from your Gmail. Everything logged in outreach.db
"""

import os
import json
import sys
import re
import time
import random
import sqlite3
import logging
import base64
from datetime import datetime, timedelta
from email.mime.text import MIMEText

import openpyxl
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build

# ---------------------------------------------------------------------------
# PATHS
# ---------------------------------------------------------------------------
BASE_DIR         = os.path.dirname(os.path.abspath(__file__))
CREDENTIALS_FILE = os.path.join(BASE_DIR, 'credentials.json')
TOKEN_FILE       = os.path.join(BASE_DIR, 'token.json')
DB_PATH          = os.path.join(BASE_DIR, 'outreach.db')
DATA_DIR         = os.path.join(BASE_DIR, '..', 'data')
# Agent 2 outputs — in priority order:
#   1. enriched_leads.json  (always overwritten with latest run)
#   2. enriched_leads_DDMMYYYY.xlsx  (dated Excel, newest first)
#   3. qualified_leads.xlsx  (manual fallback)
LEADS_JSON_PATH  = os.path.join(DATA_DIR, 'enriched_leads.json')
LOG_FILE         = os.path.join(BASE_DIR, '..', 'logs', 'agent3.log')

GMAIL_SCOPES       = ['https://www.googleapis.com/auth/gmail.send',
                      'https://www.googleapis.com/auth/gmail.readonly']
MAX_EMAILS_PER_DAY = 5
FOLLOW_UP_DAYS     = 5

# Randomised send windows (h_start, m_start, h_end, m_end)
# Agent picks one random time inside each window so sends look human
SEND_WINDOWS = [
    (9,  30, 9,  59),
    (10, 15, 10, 45),
    (11, 30, 11, 59),
    (13,  0, 13, 30),
    (15,  0, 15, 30),
]

os.makedirs(os.path.join(BASE_DIR, '..', 'logs'), exist_ok=True)
logging.basicConfig(
    filename=LOG_FILE, level=logging.INFO,
    format='%(asctime)s %(levelname)s %(message)s'
)


# ---------------------------------------------------------------------------
# SQLITE
# ---------------------------------------------------------------------------
def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS leads (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
        city TEXT, phone TEXT, facebook TEXT, demo_link TEXT,
        added_at TEXT DEFAULT (datetime('now')))''')
    c.execute('''CREATE TABLE IF NOT EXISTS emails_sent (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        lead_email TEXT NOT NULL, email_type TEXT NOT NULL,
        subject TEXT, sent_at TEXT, status TEXT, followup_due TEXT,
        FOREIGN KEY (lead_email) REFERENCES leads(email))''')
    c.execute('''CREATE TABLE IF NOT EXISTS replies (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        lead_email TEXT NOT NULL, detected_at TEXT, snippet TEXT,
        FOREIGN KEY (lead_email) REFERENCES leads(email))''')
    conn.commit()
    conn.close()


def upsert_lead(lead):
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        'INSERT OR IGNORE INTO leads (name,email,city,phone,facebook,demo_link) VALUES (?,?,?,?,?,?)',
        (lead.get('name'), lead.get('email'), lead.get('city'),
         lead.get('phone'), lead.get('facebook'), lead.get('demo_link')))
    conn.commit(); conn.close()


def cold_sent(email):
    conn = sqlite3.connect(DB_PATH)
    r = conn.execute(
        "SELECT id FROM emails_sent WHERE lead_email=? AND email_type='cold' AND status='sent'",
        (email,)).fetchone()
    conn.close(); return r is not None


def followup_sent(email):
    conn = sqlite3.connect(DB_PATH)
    r = conn.execute(
        "SELECT id FROM emails_sent WHERE lead_email=? AND email_type='followup' AND status='sent'",
        (email,)).fetchone()
    conn.close(); return r is not None


def get_cold_sent_at(email):
    conn = sqlite3.connect(DB_PATH)
    r = conn.execute(
        "SELECT sent_at FROM emails_sent WHERE lead_email=? AND email_type='cold' AND status='sent'",
        (email,)).fetchone()
    conn.close()
    return datetime.fromisoformat(r[0]) if r else None


def log_email(lead_email, email_type, subject, status, followup_due=None):
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        'INSERT INTO emails_sent (lead_email,email_type,subject,sent_at,status,followup_due) VALUES (?,?,?,?,?,?)',
        (lead_email, email_type, subject, datetime.now().isoformat(), status, followup_due))
    conn.commit(); conn.close()


def emails_sent_today():
    conn = sqlite3.connect(DB_PATH)
    today = datetime.now().strftime('%Y-%m-%d')
    r = conn.execute(
        "SELECT COUNT(*) FROM emails_sent WHERE status='sent' AND date(sent_at)=?",
        (today,)).fetchone()
    conn.close(); return r[0]


def print_stats():
    conn = sqlite3.connect(DB_PATH)
    cold   = conn.execute("SELECT COUNT(*) FROM emails_sent WHERE email_type='cold' AND status='sent'").fetchone()[0]
    fu     = conn.execute("SELECT COUNT(*) FROM emails_sent WHERE email_type='followup' AND status='sent'").fetchone()[0]
    failed = conn.execute("SELECT COUNT(*) FROM emails_sent WHERE status='failed'").fetchone()[0]
    rep    = conn.execute("SELECT COUNT(*) FROM replies").fetchone()[0]
    conn.close()
    print(f"  Cold emails sent   : {cold}")
    print(f"  Follow-ups sent    : {fu}")
    print(f"  Replies detected   : {rep}")
    print(f"  Failed sends       : {failed}")


# ---------------------------------------------------------------------------
# GMAIL
# ---------------------------------------------------------------------------
def get_gmail_service():
    creds = None
    if not os.path.exists(CREDENTIALS_FILE):
        print()
        print("=" * 60)
        print("  SETUP REQUIRED — credentials.json not found")
        print("=" * 60)
        print()
        print("  One-time Gmail API setup (~10 minutes):")
        print("  1. https://console.cloud.google.com")
        print("  2. New Project -> Enable 'Gmail API'")
        print("  3. Credentials -> OAuth 2.0 Client ID -> Desktop App")
        print("  4. Download JSON -> save as credentials.json here:")
        print(f"     {BASE_DIR}")
        print("  5. Run agent3.py again -> browser login -> done forever.")
        print()
        input("  Press Enter to exit...")
        sys.exit(1)

    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, GMAIL_SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            print("  [Gmail] Token refreshed.")
        else:
            print("  [Gmail] Opening browser for one-time login...")
            flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, GMAIL_SCOPES)
            creds = flow.run_local_server(port=0)
            print("  [Gmail] Login saved to token.json. Future runs are automatic.")
        with open(TOKEN_FILE, 'w') as f:
            f.write(creds.to_json())

    return build('gmail', 'v1', credentials=creds)


# ---------------------------------------------------------------------------
# EMAIL TEMPLATES
# ---------------------------------------------------------------------------
def build_cold_email(lead):
    name = lead['name']
    demo = lead.get('demo_link', '')
    subject = f"{name} \u2014 your menu isn't showing on Google Search"
    body = f"""Hi,

I noticed that customers searching for {name} online cannot easily view your menu, location, and business information from a dedicated website.

To demonstrate what this could look like, I created a sample demo website for your restaurant.

Demo Link: {demo}

The website includes:
- Mobile-friendly design
- Menu display
- Contact information
- Location map
- Reservation capabilities

Would you be interested in taking a quick look?

Best regards,
[Your Name]
[Your Phone]
[Your Website]"""
    return subject, body


def build_followup_email(lead):
    name = lead['name']
    demo = lead.get('demo_link', '')
    subject = f"Following up on the demo for {name}"
    body = f"""Hi,

Just checking whether you had a chance to view the demo website I created for {name}.

Demo Link: {demo}

I'd be happy to answer any questions.

Best regards,
[Your Name]
[Your Phone]
[Your Website]"""
    return subject, body


# ---------------------------------------------------------------------------
# SEND
# ---------------------------------------------------------------------------
def send_email(service, to, subject, body):
    try:
        msg = MIMEText(body)
        msg['to'] = to
        msg['subject'] = subject
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        service.users().messages().send(userId='me', body={'raw': raw}).execute()
        return True
    except Exception as e:
        print(f"    [ERROR] {e}")
        logging.error(f"Send failed to {to}: {e}")
        return False


# ---------------------------------------------------------------------------
# REPLY DETECTION
# ---------------------------------------------------------------------------
def check_for_replies(service, leads):
    print("\n  [Replies] Scanning inbox...")
    contacted = {l['email'].lower() for l in leads if cold_sent(l['email'])}
    if not contacted:
        print("  [Replies] No leads contacted yet.")
        return

    conn = sqlite3.connect(DB_PATH)
    already = {r[0].lower() for r in conn.execute("SELECT lead_email FROM replies").fetchall()}
    conn.close()

    try:
        msgs = service.users().messages().list(
            userId='me', labelIds=['INBOX'], maxResults=50).execute().get('messages', [])

        new = 0
        for ref in msgs:
            msg = service.users().messages().get(
                userId='me', id=ref['id'], format='metadata',
                metadataHeaders=['From']).execute()
            from_h = {h['name']: h['value'] for h in msg['payload']['headers']}.get('From', '').lower()
            for em in contacted:
                if em in from_h and em not in already:
                    snippet = msg.get('snippet', '')[:200]
                    conn = sqlite3.connect(DB_PATH)
                    conn.execute('INSERT INTO replies (lead_email,detected_at,snippet) VALUES (?,?,?)',
                                 (em, datetime.now().isoformat(), snippet))
                    conn.commit(); conn.close()
                    already.add(em); new += 1
                    print(f"  [REPLY] {em}: {snippet[:80]}...")
                    logging.info(f"Reply from {em}")

        print(f"  [Replies] {new} new reply/replies found." if new else "  [Replies] No new replies.")
    except Exception as e:
        print(f"  [Replies] Check failed: {e}")


# ---------------------------------------------------------------------------
# LOAD EXCEL
# ---------------------------------------------------------------------------
def find_leads_file():
    """
    Find Agent 2's output in priority order:
      1. enriched_leads.json  — always the freshest, Agent 2 overwrites it each run
      2. enriched_leads_DDMMYYYY.xlsx — dated Excel, pick the newest one
      3. qualified_leads.xlsx — manual fallback
    Returns the path and type ('json' or 'excel').
    """
    # 1. JSON
    if os.path.exists(LEADS_JSON_PATH):
        return LEADS_JSON_PATH, 'json'

    # 2. Dated Excel files from Agent 2
    import glob
    dated = sorted(
        glob.glob(os.path.join(DATA_DIR, 'enriched_leads_*.xlsx')),
        key=os.path.getmtime, reverse=True
    )
    if dated:
        return dated[0], 'excel'

    # 3. Manual fallback
    manual = os.path.join(DATA_DIR, 'qualified_leads.xlsx')
    if os.path.exists(manual):
        return manual, 'excel'

    return None, None


def load_leads_from_json(path):
    """Load leads from enriched_leads.json — Agent 2's primary output."""
    with open(path, 'r', encoding='utf-8') as f:
        raw = json.load(f)

    leads = []
    today = datetime.now().strftime('%Y-%m-%d')

    for item in raw:
        email = item.get('email', '')
        name  = item.get('name', '')

        if not email or not name:
            continue
        if not re.match(r'[\w.\-]+@[\w.\-]+\.\w{2,}', str(email)):
            continue

        leads.append({
            'name':      str(name).strip(),
            'email':     str(email).strip().lower(),
            'city':      str(item.get('city', '')).strip(),
            'phone':     str(item.get('phone', '')).strip(),
            'facebook':  str(item.get('facebook_url', '')).strip(),
            'demo_link': str(item.get('demo_link', '')).strip(),
        })

    print(f"[Agent 3] {len(leads)} leads with email loaded from {os.path.basename(path)}")
    skipped = len(raw) - len(leads)
    if skipped:
        print(f"[Agent 3] {skipped} leads skipped (no email found by Agent 2)")
    return leads


def load_leads(path):
    """Load leads from Excel file (enriched or qualified)."""
    if not os.path.exists(path):
        print(f"\n[Agent 3] File not found: {path}")
        return []

    wb = openpyxl.load_workbook(path)
    ws = wb.active
    headers = [(c.value or '').strip().lower() for c in ws[1]]

    def col(*variants):
        for v in variants:
            if v in headers: return headers.index(v)
        return None

    i_name  = col('name', 'restaurant name', 'business name')
    i_email = col('email')
    i_city  = col('city')
    i_phone = col('phone')
    i_fb    = col('facebook', 'facebook url', 'facebook_url')
    i_demo  = col('demo link', 'demo_link', 'demo')

    if i_name is None or i_email is None:
        print(f"[Agent 3] ERROR: Need 'Name' and 'Email' columns. Found: {headers}")
        return []

    leads = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        name  = row[i_name]  if i_name  is not None else None
        email = row[i_email] if i_email is not None else None
        if not name or not email: continue
        if not re.match(r'[\w.\-]+@[\w.\-]+\.\w{2,}', str(email)): continue
        leads.append({
            'name':      str(name).strip(),
            'email':     str(email).strip().lower(),
            'city':      str(row[i_city]).strip()  if i_city  is not None and row[i_city]  else '',
            'phone':     str(row[i_phone]).strip() if i_phone is not None and row[i_phone] else '',
            'facebook':  str(row[i_fb]).strip()    if i_fb    is not None and row[i_fb]    else '',
            'demo_link': str(row[i_demo]).strip()  if i_demo  is not None and row[i_demo]  else '',
        })

    print(f"[Agent 3] {len(leads)} leads loaded from {os.path.basename(path)}")
    return leads


# ---------------------------------------------------------------------------
# SESSION CONFIG
# ---------------------------------------------------------------------------
def get_session_config(leads):
    print()
    print("=" * 54)
    print("   WEB AGENCY AGENT 3 — COLD EMAIL OUTREACH")
    print("=" * 54)
    print()
    print(f"  Leads available : {len(leads)}")
    print(f"  Daily hard cap  : {MAX_EMAILS_PER_DAY} emails/day")
    print(f"  Follow-up after : {FOLLOW_UP_DAYS} days")
    print()

    # How many leads to process this session
    while True:
        try:
            n = input("  How many leads to email this session? (e.g. 1 for testing): ").strip()
            if n.isdigit() and 1 <= int(n) <= MAX_EMAILS_PER_DAY:
                max_this_session = int(n)
                break
            print(f"  Please enter a number between 1 and {MAX_EMAILS_PER_DAY}.")
        except EOFError:
            sys.exit(1)

    print()
    demo_mode = 'excel'
    shared_link = None
    has_demo_col = any(l.get('demo_link') for l in leads)

    if has_demo_col:
        print("  Demo links found in Excel -> will use per-lead links.")
    else:
        print("  No demo links in Excel.")
        print("  1 = Same link for all leads")
        print("  2 = Enter unique link per lead")
        print()
        while True:
            try:
                c = input("  Choose (1 or 2): ").strip()
                if c in ('1', '2'): break
            except EOFError: sys.exit(1)
        if c == '1':
            demo_mode = 'same'
            while True:
                try:
                    shared_link = input("  Enter demo link: ").strip()
                    if shared_link: break
                except EOFError: sys.exit(1)
        else:
            demo_mode = 'unique'

    print()
    try:    send_fu  = input("  Send due follow-ups?   (yes/no): ").strip().lower() != 'no'
    except EOFError: send_fu = True
    try:    chk_rep  = input("  Check inbox for replies? (yes/no): ").strip().lower() != 'no'
    except EOFError: chk_rep = True
    print()
    try:
        if input("  Start Agent 3? (yes/no): ").strip().lower() != 'yes':
            print("  Cancelled."); sys.exit()
    except EOFError: sys.exit(1)

    return {'max_this_session': max_this_session,
            'demo_mode': demo_mode, 'shared_link': shared_link,
            'send_followups': send_fu, 'check_replies': chk_rep}


# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------
def run_agent3():
    init_db()

    # Find Agent 2's output automatically
    leads_path, leads_type = find_leads_file()
    if not leads_path:
        print()
        print("[Agent 3] No leads file found. Looked for:")
        print(f"  1. {LEADS_JSON_PATH}")
        print(f"  2. {DATA_DIR}/enriched_leads_*.xlsx")
        print(f"  3. {DATA_DIR}/qualified_leads.xlsx")
        print()
        print("  Run Agent 2 first to generate enriched_leads.json")
        input("\nPress Enter to close...")
        return

    print(f"[Agent 3] Using: {os.path.basename(leads_path)}")

    if leads_type == 'json':
        leads = load_leads_from_json(leads_path)
    else:
        leads = load_leads(leads_path)
    if not leads:
        input("\nPress Enter to close..."); return

    config  = get_session_config(leads)
    service = get_gmail_service()
    now     = datetime.now()

    for lead in leads:
        upsert_lead(lead)

    if config['check_replies']:
        check_for_replies(service, leads)

    # --- Build randomised send schedule for today ---
    max_this_session = config['max_this_session']
    windows    = random.sample(SEND_WINDOWS, min(max_this_session, len(SEND_WINDOWS)))
    send_times = sorted([
        now.replace(hour=random.randint(ws, we),
                    minute=random.randint(ms, me),
                    second=random.randint(0, 59))
        for ws, ms, we, me in windows
    ])

    # ---- COLD EMAILS ----
    print("\n  -- Cold Emails -----------------------------------------")
    sent_today = emails_sent_today()
    cold_sent_n = cold_fail_n = cold_skip_n = 0

    for lead in leads:
        if sent_today + cold_sent_n >= max_this_session:
            print(f"\n  [LIMIT] Session limit of {max_this_session} email(s) reached.")
            break

        if cold_sent(lead['email']):
            cold_skip_n += 1
            continue

        # Resolve demo link
        if config['demo_mode'] == 'excel':
            demo = lead.get('demo_link', '')
            if not demo:
                print(f"  [SKIP] {lead['name']} — no demo link in row.")
                continue
        elif config['demo_mode'] == 'same':
            demo = config['shared_link']
        else:
            print(f"\n  Lead: {lead['name']} ({lead['email']})")
            try:
                demo = input(f"  Demo link for {lead['name']}: ").strip()
            except EOFError:
                continue
            if not demo: continue

        lead['demo_link'] = demo
        subject, body = build_cold_email(lead)

        # Wait until randomised time
        if send_times:
            target   = send_times.pop(0)
            wait_sec = (target - datetime.now()).total_seconds()
            if wait_sec > 0:
                print(f"\n  [WAIT] {lead['name']} -> sending at {target.strftime('%H:%M:%S')} ({int(wait_sec)}s)...")
                time.sleep(wait_sec)

        print(f"\n  [SEND] {lead['name']} <{lead['email']}>")
        print(f"         Subject: {subject}")

        ok = send_email(service, lead['email'], subject, body)
        fu_due = (now + timedelta(days=FOLLOW_UP_DAYS)).isoformat()

        if ok:
            cold_sent_n += 1
            log_email(lead['email'], 'cold', subject, 'sent', fu_due)
            print(f"  [OK]   Follow-up due: {(now + timedelta(days=FOLLOW_UP_DAYS)).strftime('%Y-%m-%d')}")
            logging.info(f"Cold sent -> {lead['name']} <{lead['email']}>")
        else:
            cold_fail_n += 1
            log_email(lead['email'], 'cold', subject, 'failed')

    # ---- FOLLOW-UPS ----
    fu_sent_n = fu_fail_n = 0
    if config['send_followups']:
        print("\n  -- Follow-Ups ------------------------------------------")
        for lead in leads:
            if followup_sent(lead['email']): continue
            cold_at = get_cold_sent_at(lead['email'])
            if not cold_at: continue
            due = cold_at + timedelta(days=FOLLOW_UP_DAYS)
            if now < due:
                print(f"  [WAIT] {lead['name']} — due {due.strftime('%Y-%m-%d')} ({(due-now).days}d)")
                continue
            # get demo link from db
            conn = sqlite3.connect(DB_PATH)
            row  = conn.execute("SELECT demo_link FROM leads WHERE email=?", (lead['email'],)).fetchone()
            conn.close()
            lead['demo_link'] = row[0] if row and row[0] else lead.get('demo_link', '')
            subject, body = build_followup_email(lead)
            print(f"\n  [FOLLOW-UP] {lead['name']} <{lead['email']}>")
            ok = send_email(service, lead['email'], subject, body)
            if ok:
                fu_sent_n += 1
                log_email(lead['email'], 'followup', subject, 'sent')
                print("  [OK]")
                logging.info(f"Follow-up sent -> {lead['name']} <{lead['email']}>")
            else:
                fu_fail_n += 1
                log_email(lead['email'], 'followup', subject, 'failed')

    # ---- SUMMARY ----
    print()
    print("=" * 54)
    print("  AGENT 3 COMPLETE")
    print("=" * 54)
    print(f"  Cold emails sent   : {cold_sent_n}")
    print(f"  Cold emails failed : {cold_fail_n}")
    print(f"  Already contacted  : {cold_skip_n}")
    print(f"  Follow-ups sent    : {fu_sent_n}")
    if fu_fail_n: print(f"  Follow-ups failed  : {fu_fail_n}")
    print()
    print("  All-time totals:")
    print_stats()
    print()


if __name__ == '__main__':
    try:
        run_agent3()
    except KeyboardInterrupt:
        print("\n[Agent 3] Stopped by user.")
    finally:
        input("\nPress Enter to close...")