"""
Craigslist Job Scraper -- tkinter GUI

Run normally:          python app.py
Troubleshoot mode:     python app.py --troubleshoot [--city sfbay] [--query python]
"""
import argparse
import os
import socket
import sys
import threading
import time
import webbrowser
import tkinter as tk
from tkinter import ttk, messagebox, font as tkfont

import requests
from bs4 import BeautifulSoup

import config
from scraper import (
    HEADERS, MAX_PAGES, RESULTS_PER_PAGE, REQUEST_DELAY,
    build_search_url, scrape_page, scrape_jobs,
)
from detail_scraper import enrich_listings
from exporter import save_to_excel

RESULTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'results')


# Popular Craigslist city slugs shown in the dropdown
CITY_SUGGESTIONS = [
    "sfbay", "newyork", "chicago", "losangeles", "seattle",
    "boston", "denver", "austin", "portland", "atlanta",
    "miami", "dallas", "phoenix", "sandiego", "minneapolis",
    "detroit", "philadelphia", "houston", "washingtondc", "lasvegas",
]

APP_TITLE = "Craigslist Job Scraper"
LINK_COLOR = "#0066CC"
HOVER_COLOR = "#003D7A"
BG = "#F5F5F5"
RESULT_BG = "#FFFFFF"
ROW_ALT = "#F0F4FF"


class ResultRow:
    """One job listing rendered as a frame inside the scrollable canvas."""

    def __init__(self, parent, idx: int, listing: dict, open_cb):
        bg = ROW_ALT if idx % 2 else RESULT_BG
        self.frame = tk.Frame(parent, bg=bg, pady=6, padx=10)
        self.frame.pack(fill="x", expand=True)

        # Title as a clickable label
        title_lbl = tk.Label(
            self.frame,
            text=listing["title"],
            fg=LINK_COLOR,
            bg=bg,
            cursor="hand2",
            font=("Segoe UI", 10, "underline"),
            wraplength=560,
            justify="left",
            anchor="w",
        )
        title_lbl.pack(fill="x", anchor="w")
        url = listing["url"]
        title_lbl.bind("<Button-1>", lambda _e, u=url: open_cb(u))
        title_lbl.bind("<Enter>", lambda _e: title_lbl.config(fg=HOVER_COLOR))
        title_lbl.bind("<Leave>", lambda _e: title_lbl.config(fg=LINK_COLOR))

        # Meta line: date + location
        meta_parts = []
        if listing.get("date"):
            meta_parts.append(listing["date"])
        if listing.get("location"):
            meta_parts.append(listing["location"])
        meta_text = "  |  ".join(meta_parts) if meta_parts else "No details available"

        meta_lbl = tk.Label(
            self.frame,
            text=meta_text,
            fg="#666666",
            bg=bg,
            font=("Segoe UI", 9),
            anchor="w",
        )
        meta_lbl.pack(fill="x", anchor="w")

        # URL as selectable text
        url_var = tk.StringVar(value=url)
        url_entry = tk.Entry(
            self.frame,
            textvariable=url_var,
            fg="#888888",
            bg=bg,
            relief="flat",
            font=("Segoe UI", 8),
            state="readonly",
            readonlybackground=bg,
        )
        url_entry.pack(fill="x", anchor="w")

        # "Open in Browser" button
        btn = tk.Button(
            self.frame,
            text="Open in Browser",
            command=lambda u=url: open_cb(u),
            font=("Segoe UI", 8),
            bg="#E8F0FE",
            fg=LINK_COLOR,
            relief="flat",
            cursor="hand2",
            padx=6,
            pady=2,
        )
        btn.pack(anchor="w", pady=(2, 0))

        # Separator
        tk.Frame(parent, height=1, bg="#DDDDDD").pack(fill="x")


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.configure(bg=BG)
        self.minsize(680, 520)

        self._cfg = config.load()
        geometry = self._cfg.get("window_geometry", "")
        if geometry:
            try:
                self.geometry(geometry)
            except tk.TclError:
                self.geometry("780x620")
        else:
            self.geometry("780x620")

        self._stop_event = threading.Event()
        self._search_thread: threading.Thread | None = None
        self._save_thread:   threading.Thread | None = None
        self._result_rows:  list[ResultRow] = []
        self._current_listings: list[dict] = []   # raw listings from last search
        self._current_city  = ''
        self._current_query = ''

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------------ UI build

    def _build_ui(self):
        # -- Top bar ------------------------------------------------------
        top = tk.Frame(self, bg=BG, pady=10, padx=12)
        top.pack(fill="x")

        tk.Label(top, text="City:", bg=BG, font=("Segoe UI", 10)).grid(
            row=0, column=0, sticky="w", padx=(0, 4)
        )

        self._city_var = tk.StringVar(value=self._cfg.get("last_city", "sfbay"))
        city_combo = ttk.Combobox(
            top,
            textvariable=self._city_var,
            values=CITY_SUGGESTIONS,
            width=16,
            font=("Segoe UI", 10),
        )
        city_combo.grid(row=0, column=1, sticky="w", padx=(0, 12))

        tk.Label(top, text="Search:", bg=BG, font=("Segoe UI", 10)).grid(
            row=0, column=2, sticky="w", padx=(0, 4)
        )

        self._query_var = tk.StringVar(value=self._cfg.get("last_query", ""))
        query_entry = tk.Entry(
            top,
            textvariable=self._query_var,
            width=30,
            font=("Segoe UI", 10),
        )
        query_entry.grid(row=0, column=3, sticky="ew", padx=(0, 8))
        query_entry.bind("<Return>", lambda _e: self._start_search())
        top.columnconfigure(3, weight=1)

        self._search_btn = tk.Button(
            top,
            text="Search",
            command=self._start_search,
            font=("Segoe UI", 10, "bold"),
            bg="#1A73E8",
            fg="white",
            relief="flat",
            padx=14,
            pady=4,
            cursor="hand2",
        )
        self._search_btn.grid(row=0, column=4, padx=(0, 6))

        self._save_btn = tk.Button(
            top,
            text="Save to Excel",
            command=self._start_save,
            font=("Segoe UI", 10),
            bg="#34A853",
            fg="white",
            relief="flat",
            padx=10,
            pady=4,
            cursor="hand2",
            state="disabled",
        )
        self._save_btn.grid(row=0, column=5, padx=(0, 6))

        self._clear_btn = tk.Button(
            top,
            text="Clear",
            command=self._clear_results,
            font=("Segoe UI", 10),
            bg="#E0E0E0",
            fg="#333333",
            relief="flat",
            padx=10,
            pady=4,
            cursor="hand2",
        )
        self._clear_btn.grid(row=0, column=6)

        # -- Results area -------------------------------------------------
        results_frame = tk.Frame(self, bg=BG, padx=12)
        results_frame.pack(fill="both", expand=True)

        self._canvas = tk.Canvas(results_frame, bg=RESULT_BG, highlightthickness=0)
        scrollbar = ttk.Scrollbar(
            results_frame, orient="vertical", command=self._canvas.yview
        )
        self._canvas.configure(yscrollcommand=scrollbar.set)

        scrollbar.pack(side="right", fill="y")
        self._canvas.pack(side="left", fill="both", expand=True)

        self._inner = tk.Frame(self._canvas, bg=RESULT_BG)
        self._inner_id = self._canvas.create_window(
            (0, 0), window=self._inner, anchor="nw"
        )

        self._inner.bind("<Configure>", self._on_inner_configure)
        self._canvas.bind("<Configure>", self._on_canvas_configure)
        self._canvas.bind_all("<MouseWheel>", self._on_mousewheel)

        # -- Status bar ---------------------------------------------------
        status_frame = tk.Frame(self, bg="#E0E0E0", pady=3, padx=12)
        status_frame.pack(fill="x", side="bottom")

        self._status_var = tk.StringVar(value="Ready. Enter a city and search term.")
        tk.Label(
            status_frame,
            textvariable=self._status_var,
            bg="#E0E0E0",
            fg="#444444",
            font=("Segoe UI", 9),
            anchor="w",
        ).pack(fill="x")

    # ------------------------------------------------------------------ scrolling

    def _on_inner_configure(self, _event=None):
        self._canvas.configure(scrollregion=self._canvas.bbox("all"))

    def _on_canvas_configure(self, event):
        self._canvas.itemconfig(self._inner_id, width=event.width)

    def _on_mousewheel(self, event):
        self._canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    # ------------------------------------------------------------------ actions

    def _start_search(self):
        city = self._city_var.get().strip()
        query = self._query_var.get().strip()

        if not city:
            messagebox.showwarning("Missing input", "Please enter a city slug (e.g. sfbay).")
            return
        if not query:
            messagebox.showwarning("Missing input", "Please enter a search term.")
            return

        # Cancel any running search
        if self._search_thread and self._search_thread.is_alive():
            self._stop_event.set()
            self._search_thread.join(timeout=3)

        self._clear_results(keep_status=True)
        self._stop_event.clear()
        self._search_btn.config(state="disabled", text="Searching…")
        self._status_var.set("Searching...")

        self._search_thread = threading.Thread(
            target=self._run_search,
            args=(city, query),
            daemon=True,
        )
        self._search_thread.start()

    def _run_search(self, city: str, query: str):
        try:
            results = scrape_jobs(
                city,
                query,
                progress_callback=lambda msg: self.after(0, self._status_var.set, msg),
                stop_event=self._stop_event,
            )
            self.after(0, self._display_results, results, city, query)
        except Exception as exc:
            self.after(0, self._show_error, str(exc))

    def _display_results(self, listings: list, city: str, query: str):
        self._search_btn.config(state="normal", text="Search")

        if not listings:
            self._status_var.set(
                f"No results found for '{query}' in {city}. Try a different search."
            )
            return

        self._current_listings = listings
        self._current_city     = city
        self._current_query    = query

        for idx, listing in enumerate(listings):
            row = ResultRow(self._inner, idx, listing, self._open_url)
            self._result_rows.append(row)

        count = len(listings)
        self._status_var.set(
            f"Found {count} listing{'s' if count != 1 else ''}.  "
            f"Click 'Save to Excel' to export with full details."
        )
        self._save_btn.config(state="normal")

        # Persist last successful search inputs
        self._cfg["last_city"]  = city
        self._cfg["last_query"] = query
        config.save(self._cfg)

    def _show_error(self, msg: str):
        self._search_btn.config(state="normal", text="Search")
        self._status_var.set(f"Error: {msg}")
        messagebox.showerror("Scrape error", msg)

    def _clear_results(self, keep_status: bool = False):
        for widget in self._inner.winfo_children():
            widget.destroy()
        self._result_rows.clear()
        self._current_listings = []
        self._save_btn.config(state="disabled")
        if not keep_status:
            self._status_var.set("Results cleared.")

    # ------------------------------------------------------------------ save

    def _start_save(self):
        if not self._current_listings:
            messagebox.showwarning("No results", "Run a search first.")
            return
        if self._save_thread and self._save_thread.is_alive():
            return

        self._save_btn.config(state="disabled", text="Saving...")
        self._search_btn.config(state="disabled")
        count = len(self._current_listings)
        self._status_var.set(
            f"Fetching details for {count} listing{'s' if count != 1 else ''}  "
            f"(~{count} sec)..."
        )
        self._save_thread = threading.Thread(
            target=self._run_save,
            args=(self._current_listings, self._current_city, self._current_query),
            daemon=True,
        )
        self._save_thread.start()

    def _run_save(self, listings: list, city: str, query: str):
        try:
            enriched = enrich_listings(
                listings,
                progress_callback=lambda msg: self.after(0, self._status_var.set, msg),
            )
            filepath = save_to_excel(enriched, city, query, RESULTS_DIR)
            self.after(0, self._on_save_done, filepath, len(enriched))
        except Exception as exc:
            self.after(0, self._on_save_error, str(exc))

    def _on_save_done(self, filepath: str, count: int):
        self._save_btn.config(state="normal", text="Save to Excel")
        self._search_btn.config(state="normal")
        short = os.path.relpath(filepath, os.path.dirname(os.path.abspath(__file__)))
        self._status_var.set(f"Saved {count} listings -> {short}")
        if messagebox.askyesno(
            "Saved",
            f"Exported {count} listings.\n\n{filepath}\n\nOpen file?",
        ):
            import subprocess
            subprocess.Popen(f'explorer /select,"{filepath}"')

    def _on_save_error(self, msg: str):
        self._save_btn.config(state="normal", text="Save to Excel")
        self._search_btn.config(state="normal")
        self._status_var.set(f"Export error: {msg}")
        messagebox.showerror("Export failed", msg)

    def _open_url(self, url: str):
        try:
            webbrowser.open(url)
        except Exception as exc:
            messagebox.showerror("Browser error", str(exc))

    # ------------------------------------------------------------------ lifecycle

    def _on_close(self):
        self._cfg["window_geometry"] = self.geometry()
        config.save(self._cfg)
        if self._search_thread and self._search_thread.is_alive():
            self._stop_event.set()
        self.destroy()



# ------------------------------------------------------------------------------
# Troubleshoot mode
# ------------------------------------------------------------------------------

def _ok(msg: str) -> None:
    print(f"  [OK]   {msg}")

def _warn(msg: str) -> None:
    print(f"  [WARN] {msg}")

def _fail(msg: str) -> None:
    print(f"  [FAIL] {msg}")

def _section(title: str) -> None:
    print(f"\n{'-' * 60}")
    print(f"  {title}")
    print(f"{'-' * 60}")


def run_troubleshoot(city: str, query: str) -> None:
    print("=" * 60)
    print("  Craigslist Job Scraper -- Troubleshoot Mode")
    print("=" * 60)

    # -- 1. Python & library versions ---------------------------------
    _section("1. Environment")
    print(f"  Python   : {sys.version}")

    try:
        import requests as _r
        _ok(f"requests  {_r.__version__}")
    except ImportError:
        _fail("requests not installed  ->  pip install requests")

    try:
        import bs4
        _ok(f"beautifulsoup4  {bs4.__version__}")
    except ImportError:
        _fail("beautifulsoup4 not installed  ->  pip install beautifulsoup4")

    try:
        import tkinter as _tk
        _ok(f"tkinter  (Tk {_tk.TkVersion})")
    except ImportError:
        _fail("tkinter not available -- reinstall Python with Tcl/Tk support")

    # -- 2. Config file -----------------------------------------------
    _section("2. Config file")
    import os
    cfg_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
    print(f"  Path     : {cfg_path}")
    if os.path.exists(cfg_path):
        _ok("config.json exists")
        cfg = config.load()
        for k, v in cfg.items():
            print(f"    {k:20s} = {v!r}")
    else:
        _warn("config.json not found -- will be created on first successful search")
        cfg = config.load()

    # -- 3. URL construction ------------------------------------------
    _section("3. URL construction")
    city_clean = city.strip().lower()
    query_clean = query.strip()
    print(f"  City     : {city_clean!r}")
    print(f"  Query    : {query_clean!r}")

    pages = []
    for p in range(MAX_PAGES):
        start = p * RESULTS_PER_PAGE
        url = build_search_url(city_clean, query_clean, start)
        pages.append(url)
        label = f"Page {p+1}"
        print(f"  {label:8s}: {url}")

    # -- 4. DNS resolution --------------------------------------------
    _section("4. DNS resolution")
    host = f"{city_clean}.craigslist.org"
    print(f"  Resolving: {host}")
    try:
        ip = socket.gethostbyname(host)
        _ok(f"Resolved to {ip}")
    except socket.gaierror as exc:
        _fail(f"DNS failed: {exc}")
        print("\n  Cannot continue -- check the city slug or your network.")
        return

    # -- 5. HTTP connection -------------------------------------------
    _section("5. HTTP request (page 1 only)")
    target_url = pages[0]
    print(f"  GET {target_url}")
    try:
        t0 = time.time()
        session = requests.Session()
        resp = session.get(target_url, headers=HEADERS, timeout=15)
        elapsed = time.time() - t0

        print(f"  Status   : {resp.status_code} {resp.reason}")
        print(f"  Elapsed  : {elapsed:.2f}s")
        print(f"  Final URL: {resp.url}")
        print(f"  Content  : {len(resp.content):,} bytes")
        print(f"  Encoding : {resp.encoding}")

        if resp.history:
            print(f"  Redirects:")
            for r in resp.history:
                print(f"    {r.status_code} -> {r.url}")

        if resp.status_code == 200:
            _ok("HTTP 200 -- connection successful")
        elif resp.status_code == 403:
            _fail("HTTP 403 -- Craigslist blocked the request (try again later)")
            return
        elif resp.status_code == 404:
            _fail(f"HTTP 404 -- city slug '{city_clean}' may not exist on Craigslist")
            return
        else:
            _warn(f"Unexpected status {resp.status_code}")

    except requests.exceptions.ConnectionError as exc:
        _fail(f"Connection error: {exc}")
        return
    except requests.exceptions.Timeout:
        _fail("Request timed out after 15s")
        return
    except requests.exceptions.RequestException as exc:
        _fail(f"Request failed: {exc}")
        return

    # -- 6. HTML parsing ----------------------------------------------
    _section("6. HTML parsing")
    soup = BeautifulSoup(resp.text, "html.parser")

    # Page title sanity-check
    page_title = soup.title.string.strip() if soup.title else "(none)"
    print(f"  <title>  : {page_title}")

    # Try every selector the scraper uses, in priority order
    selectors = [
        ("Static layout (current)", "li.cl-static-search-result"),
        ("SPA layout              ", "li.cl-search-result"),
        ("Legacy layout           ", ".result-row"),
    ]
    found_items = []
    for label, sel in selectors:
        items = soup.select(sel)
        status = _ok if items else _warn
        status(f"{label} ({sel!r})  ->  {len(items)} element(s) found")
        if items and not found_items:
            found_items = items

    # Pagination detection
    total_el = soup.select_one("[data-totalcount]")
    if total_el:
        total_count = int(total_el.get("data-totalcount", 0))
        has_more = total_count > RESULTS_PER_PAGE
        print(f"  Pagination (data-totalcount): total={total_count}, has_more={has_more}")
    else:
        next_new = soup.select_one("a.cl-next-page")
        next_leg1 = soup.select_one(".paginator a[title='next page']")
        next_leg2 = soup.select_one(".buttons a.next")
        has_more = bool(next_new or next_leg1 or next_leg2)
        print(f"  Pagination detected: {has_more}")
        print(f"    a.cl-next-page                  : {bool(next_new)}")
        print(f"    .paginator a[title='next page'] : {bool(next_leg1)}")
        print(f"    .buttons a.next                 : {bool(next_leg2)}")

    # -- 7. Parsed listings preview -----------------------------------
    _section("7. Parsed listings (first 5)")
    parsed = 0
    if not found_items:
        _warn("No listing elements found -- the page structure may have changed")

        # Show all unique tag+class combos to help identify new selectors
        all_classes: dict[str, set] = {}
        for tag in soup.find_all(True):
            classes = tag.get("class", [])
            if classes:
                key = tag.name
                all_classes.setdefault(key, set()).update(classes)

        interesting = {
            k: v for k, v in all_classes.items()
            if k in ("li", "div", "article", "section", "ul")
        }
        if interesting:
            print("\n  Tags with classes found in the page (potential new selectors):")
            for tag_name, cls_set in sorted(interesting.items()):
                # Show at most 8 classes per tag to keep output readable
                sample = sorted(cls_set)[:8]
                suffix = f"  (+{len(cls_set)-8} more)" if len(cls_set) > 8 else ""
                print(f"    <{tag_name}>  {', '.join(sample)}{suffix}")
        else:
            print("  No classed block-level elements found at all.")

        print(f"\n  Page size: {len(resp.text):,} chars")
        if len(resp.text) < 20_000:
            _warn(
                "Page is unusually small -- Craigslist may require JavaScript "
                "or is returning a CAPTCHA / bot-challenge page."
            )
        print("\n  First 1000 chars of raw HTML:")
        # Print in chunks so Windows console doesn't choke on repr escapes
        chunk = resp.text[:1000]
        for i in range(0, len(chunk), 120):
            print(f"  {chunk[i:i+120]}")
    else:
        from scraper import parse_listing
        base_url = f"https://{city_clean}.craigslist.org"
        skipped = 0
        for item in found_items:
            listing = parse_listing(item, base_url)
            if listing is None:
                skipped += 1
                continue
            parsed += 1
            if parsed <= 5:
                print(f"\n  [{parsed}]")
                print(f"    title    : {listing['title']}")
                print(f"    date     : {listing['date'] or '(none)'}")
                print(f"    location : {listing['location'] or '(none)'}")
                print(f"    url      : {listing['url']}")

        print(f"\n  Parsed: {parsed}  |  Skipped (no title): {skipped}")
        if parsed:
            _ok(f"Scraper can extract {parsed} listing(s) from this page")
        else:
            _fail("Parsed 0 listings -- selector or parse logic needs updating")

    # -- Summary ------------------------------------------------------
    _section("Summary")
    print(f"  City    : {city_clean}")
    print(f"  Query   : {query_clean}")
    print(f"  URL p.1 : {pages[0]}")
    print(f"  Results : {parsed} on first page")
    print()


# ------------------------------------------------------------------------------
# Entry point
# ------------------------------------------------------------------------------

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Craigslist Job Scraper",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  python app.py                                  # launch GUI\n"
            "  python app.py --troubleshoot                   # diagnose with defaults\n"
            "  python app.py --troubleshoot --city chicago    # test specific city\n"
            "  python app.py --troubleshoot --city newyork --query devops\n"
        ),
    )
    parser.add_argument(
        "--troubleshoot",
        action="store_true",
        help="Run diagnostics without opening the GUI",
    )
    parser.add_argument(
        "--city",
        default=None,
        metavar="SLUG",
        help="City slug to test (default: last saved city, or 'sfbay')",
    )
    parser.add_argument(
        "--query",
        default=None,
        metavar="TERM",
        help="Search term to test (default: 'python')",
    )
    args = parser.parse_args()

    if args.troubleshoot:
        cfg = config.load()
        city = args.city or cfg.get("last_city") or "sfbay"
        query = args.query or cfg.get("last_query") or "python"
        run_troubleshoot(city, query)
    else:
        app = App()
        app.mainloop()
