"""
Craigslist Job Scraper - core scraping logic
"""
import time
import requests
from bs4 import BeautifulSoup
from urllib.parse import urlencode, urljoin


HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    )
}

REQUEST_DELAY = 1.5  # seconds between requests
MAX_PAGES = 3
RESULTS_PER_PAGE = 120  # Craigslist default


def build_search_url(city: str, query: str, start: int = 0) -> str:
    params = {"query": query}
    if start > 0:
        params["s"] = start
    return f"https://{city}.craigslist.org/search/jjj?{urlencode(params)}"


def parse_listing(item, base_url: str) -> dict | None:
    """Extract job data from a single result row (handles all known layouts)."""
    try:
        # ── Static layout (current): <li class="cl-static-search-result">
        #    <a href="..."><div class="title">...</div><div class="location">...</div></a>
        title_el = item.select_one("div.title")
        if title_el:
            title = title_el.get_text(strip=True)
            anchor = item.find("a")
            href = anchor.get("href", "") if anchor else ""
            url = href if href.startswith("http") else urljoin(base_url, href)
            location_el = item.select_one("div.location")
            location = location_el.get_text(strip=True) if location_el else ""
            # Static layout carries no inline date; leave blank
            return {"title": title, "date": "", "location": location, "url": url}

        # ── Dynamic/SPA layout: <li class="cl-search-result">
        title_el = item.select_one("a.cl-app-anchor.cl-anchor-text")
        if not title_el:
            title_el = item.select_one("a.titlestring")
        # ── Legacy layout: .result-row
        if not title_el:
            title_el = item.select_one(".result-title")
        if not title_el:
            return None

        title = title_el.get_text(strip=True)
        href = title_el.get("href", "")
        url = href if href.startswith("http") else urljoin(base_url, href)

        date_el = item.select_one("div.meta time, time.cl-date, .date, time")
        date_str = ""
        if date_el:
            date_str = date_el.get("datetime", "") or date_el.get_text(strip=True)
            if date_str and "T" in date_str:
                date_str = date_str.split("T")[0]

        location_el = item.select_one(
            ".location, .meta .separator ~ span, span.separator + span"
        )
        location = location_el.get_text(strip=True) if location_el else ""

        return {"title": title, "date": date_str, "location": location, "url": url}
    except Exception:
        return None


def scrape_page(city: str, query: str, start: int, session: requests.Session) -> tuple[list[dict], bool]:
    """
    Scrape one page of results.
    Returns (listings, has_more_pages).
    """
    url = build_search_url(city, query, start)
    resp = session.get(url, headers=HEADERS, timeout=15)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")

    # Priority order: static (current) -> SPA -> legacy
    items = soup.select("li.cl-static-search-result")
    if not items:
        items = soup.select("li.cl-search-result")
    if not items:
        items = soup.select(".result-row")

    listings = []
    base_url = f"https://{city}.craigslist.org"
    for item in items:
        listing = parse_listing(item, base_url)
        if listing:
            listings.append(listing)

    # Pagination: static layout uses data-totalcount + page offset logic;
    # fall back to explicit next-page buttons in older layouts.
    total_el = soup.select_one("[data-totalcount]")
    if total_el:
        total = int(total_el.get("data-totalcount", 0))
        has_more = (start + RESULTS_PER_PAGE) < total
    else:
        has_more = bool(
            soup.select_one("a.cl-next-page")
            or soup.select_one(".paginator a[title='next page']")
            or soup.select_one(".buttons a.next")
        )

    return listings, has_more


def scrape_jobs(
    city: str,
    query: str,
    progress_callback=None,
    stop_event=None,
) -> list[dict]:
    """
    Scrape up to MAX_PAGES pages of Craigslist job results.

    progress_callback(status_str) — called with status updates.
    stop_event          — threading.Event; checked between pages.
    Raises requests.RequestException or ValueError on failure.
    """
    city = city.strip().lower()
    query = query.strip()

    if not city:
        raise ValueError("City cannot be empty.")
    if not query:
        raise ValueError("Search term cannot be empty.")

    session = requests.Session()
    all_listings: list[dict] = []

    for page in range(MAX_PAGES):
        if stop_event and stop_event.is_set():
            break

        start = page * RESULTS_PER_PAGE
        if progress_callback:
            progress_callback(f"Fetching page {page + 1} of {MAX_PAGES}...")

        listings, has_more = scrape_page(city, query, start, session)
        all_listings.extend(listings)

        if not listings or not has_more:
            break

        if page < MAX_PAGES - 1:
            time.sleep(REQUEST_DELAY)

    return all_listings
