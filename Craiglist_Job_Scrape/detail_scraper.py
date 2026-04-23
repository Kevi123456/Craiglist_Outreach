"""
Fetches individual Craigslist job posting pages to extract rich detail:
description, salary, employment type, company, post date, apply contact.
"""
import re
import time
import requests
from bs4 import BeautifulSoup

from scraper import HEADERS

DETAIL_DELAY = 1.0  # seconds between detail requests


# ── Salary patterns ────────────────────────────────────────────────────────────
# Matches: $80,000  $80k  $40/hr  $40-50/hr  $80,000 - $100,000  $80K/year
_SAL_RE = re.compile(
    r'\$\s*[\d,]+(?:\.\d+)?(?:\s*[kK])?\s*'
    r'(?:[-–]\s*\$?\s*[\d,]+(?:\.\d+)?(?:\s*[kK])?)?'
    r'(?:\s*(?:per|/)\s*(?:year|yr|hour|hr|month|mo|week|wk))?',
    re.IGNORECASE,
)

# ── Employment-type keywords ───────────────────────────────────────────────────
_EMP_PATTERNS = [
    (re.compile(r'\bfull[- ]time\b', re.I), 'Full-time'),
    (re.compile(r'\bpart[- ]time\b', re.I), 'Part-time'),
    (re.compile(r'\bcontract\b', re.I),     'Contract'),
    (re.compile(r'\bfreelance\b', re.I),    'Freelance'),
    (re.compile(r'\btemporary\b|\btemp\b',  re.I), 'Temporary'),
    (re.compile(r'\binternship\b|\bintern\b', re.I), 'Internship'),
]

# ── Remote keywords ────────────────────────────────────────────────────────────
_REMOTE_RE = re.compile(
    r'\bremote\b|\bwork[- ]from[- ]home\b|\bwfh\b|\btelecommut\w+\b|\bhybrid\b',
    re.I,
)

# ── Apply contact: email addresses or application URLs ────────────────────────
_EMAIL_RE = re.compile(r'[\w.+-]+@[\w-]+\.[a-zA-Z]{2,}')
_APPLY_RE = re.compile(
    r'(?:apply|submit|send).*?(https?://[^\s<>"]+)', re.I | re.S
)


def _extract_salary(text: str) -> str:
    matches = _SAL_RE.findall(text)
    if not matches:
        return ''
    # Deduplicate, keep longest unique match
    seen = set()
    unique = []
    for m in matches:
        clean = re.sub(r'\s+', ' ', m).strip()
        if clean not in seen:
            seen.add(clean)
            unique.append(clean)
    return '  |  '.join(unique[:3])


def _extract_employment_type(text: str) -> str:
    found = []
    for pattern, label in _EMP_PATTERNS:
        if pattern.search(text):
            found.append(label)
    return ', '.join(found)


def _extract_remote(text: str) -> str:
    m = _REMOTE_RE.search(text)
    return m.group(0).title() if m else ''


def _extract_company(title: str, body: str) -> str:
    """
    Try in order:
      1. "Job Title at Company Name"  in the post title
      2. "About Company:" or "About Us:" header in body
      3. First occurrence of "join [Company]" / "we at [Company]"
    """
    # Pattern 1 — title: "X at Y"
    m = re.search(r'\bat\s+([A-Z][^\n(]{2,50})', title)
    if m:
        return m.group(1).strip().rstrip('.,')

    # Pattern 2 — "About <Company>:" at start of a line
    m = re.search(r'(?:^|\n)About\s+([A-Z][^\n:]{2,60}):', body)
    if m:
        cand = m.group(1).strip()
        if cand.lower() not in ('us', 'the role', 'this role', 'the position', 'the company'):
            return cand

    # Pattern 3 — "join <Company>" / "we at <Company>"
    m = re.search(r'(?:join|we\s+at)\s+([A-Z][A-Za-z0-9 &.,]{2,50}?)(?:\s*[,.\n!])', body)
    if m:
        return m.group(1).strip()

    return ''


def _extract_apply_contact(body: str) -> str:
    """
    Return email addresses found in the post body, or an application URL.
    Craigslist obfuscates the poster's real email via a JS relay button, so
    direct emails are only present when the poster explicitly wrote them in
    the body text.
    """
    emails = _EMAIL_RE.findall(body)
    # Filter out Craigslist's own domain addresses
    emails = [e for e in emails if 'craigslist' not in e.lower()]
    if emails:
        return ', '.join(dict.fromkeys(emails))  # deduplicated

    # Fallback: application URL mentioned near "apply"
    m = _APPLY_RE.search(body)
    if m:
        return m.group(1).rstrip('.,)')

    return ''


def fetch_detail(url: str, session: requests.Session) -> dict:
    """
    Fetch a single Craigslist job posting and return enriched fields.
    Returns an empty dict on any error so the caller can fall back gracefully.
    """
    try:
        resp = session.get(url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
    except requests.RequestException:
        return {}

    soup = BeautifulSoup(resp.text, 'html.parser')

    # ── Title (authoritative from detail page) ─────────────────────────
    title_el = soup.select_one('#titletextonly')
    title = title_el.get_text(strip=True) if title_el else ''

    # ── Location subtitle  "(neighborhood)" ────────────────────────────
    sub_el = soup.select_one('.postingtitletext span:last-child')
    subtitle = sub_el.get_text(strip=True).strip('() ') if sub_el else ''

    # ── Post date ───────────────────────────────────────────────────────
    post_date = ''
    date_el = soup.select_one('time.timeago[datetime], time.date[datetime]')
    if date_el:
        post_date = date_el['datetime'].split('T')[0]

    # ── Post ID ─────────────────────────────────────────────────────────
    post_id = ''
    for p in soup.select('p.postinginfo'):
        m = re.search(r'post\s+id:\s*(\d+)', p.get_text(), re.I)
        if m:
            post_id = m.group(1)
            break
    if not post_id:
        m = re.search(r'/(\d+)\.html', url)
        if m:
            post_id = m.group(1)

    # ── Body text (description) ─────────────────────────────────────────
    body_el = soup.select_one('section#postingbody')
    body_text = ''
    if body_el:
        for junk in body_el.select('.print-qrcode-container, .postinginfos'):
            junk.decompose()
        body_text = body_el.get_text(separator='\n', strip=True)

    # ── Structured attributes (compensation / job type) ─────────────────
    # Craigslist optionally renders these as <p class="attrgroup"><span>…</span>
    attr_salary = ''
    attr_emp_type = ''
    for group in soup.select('p.attrgroup'):
        for span in group.select('span'):
            txt = span.get_text(strip=True)
            tl = txt.lower()
            if any(k in tl for k in ('compensation', 'salary', 'pay', '$')):
                attr_salary = txt
            elif any(k in tl for k in ('full-time', 'part-time', 'contract',
                                       'temporary', 'internship', 'freelance',
                                       'employment type', 'job type')):
                attr_emp_type = txt

    # Prefer structured attrs; fall back to regex on body
    full_text = title + ' ' + body_text
    salary = attr_salary or _extract_salary(full_text)
    employment_type = attr_emp_type or _extract_employment_type(full_text)
    remote = _extract_remote(full_text)
    company = _extract_company(title, body_text)
    apply_contact = _extract_apply_contact(body_text)

    short_desc = ' '.join(body_text.split())[:600]  # whitespace-collapsed, 600 chars

    return {
        'title_detail':     title,
        'company':          company,
        'location_detail':  subtitle,
        'post_date_detail': post_date,
        'post_id':          post_id,
        'salary':           salary,
        'employment_type':  employment_type,
        'remote':           remote,
        'apply_contact':    apply_contact,
        'description_short': short_desc,
        'description_full':  body_text,
    }


def enrich_listings(
    listings: list[dict],
    progress_callback=None,
    stop_event=None,
) -> list[dict]:
    """
    Fetch detail pages for each listing and merge the extra fields in.
    Adds a 1-second delay between each request.
    """
    session = requests.Session()
    enriched = []

    for idx, listing in enumerate(listings, 1):
        if stop_event and stop_event.is_set():
            break
        if progress_callback:
            progress_callback(f'Fetching details {idx}/{len(listings)}: {listing["title"][:50]}...')

        detail = fetch_detail(listing['url'], session)
        merged = {**listing, **detail}

        # Prefer detail-page title when available (more complete)
        if detail.get('title_detail'):
            merged['title'] = detail['title_detail']
        if detail.get('location_detail') and not merged.get('location'):
            merged['location'] = detail['location_detail']
        if detail.get('post_date_detail') and not merged.get('date'):
            merged['date'] = detail['post_date_detail']

        enriched.append(merged)

        if idx < len(listings):
            time.sleep(DETAIL_DELAY)

    return enriched
