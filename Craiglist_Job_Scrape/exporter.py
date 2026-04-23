"""
Exports enriched job listings to a styled Excel workbook.
"""
import os
import re
from datetime import datetime

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter


# ── Column definitions ─────────────────────────────────────────────────────────
# (header label, dict key, column width, wrap_text)
COLUMNS = [
    ('Job Title',           'title',            36, False),
    ('Company',             'company',          26, False),
    ('Location',            'location',         20, False),
    ('Post Date',           'date',             13, False),
    ('Salary / Comp',       'salary',           22, False),
    ('Employment Type',     'employment_type',  18, False),
    ('Remote',              'remote',           11, False),
    ('Short Description',   'description_short', 72, True),
    ('Apply / Contact',     'apply_contact',    32, False),
    ('Post URL',            'url',              52, False),
    ('Post ID',             'post_id',          14, False),
    ('City Searched',       '_city',            14, False),
    ('Search Query',        '_query',           16, False),
    ('Scraped On',          '_scraped_date',    14, False),
    ('Notes',               '_notes',           28, False),  # empty, for user
]

# ── Style constants ────────────────────────────────────────────────────────────
HEADER_FILL   = PatternFill('solid', fgColor='1A73E8')
HEADER_FONT   = Font(name='Calibri', bold=True, color='FFFFFF', size=11)
ALT_FILL      = PatternFill('solid', fgColor='EEF3FF')
NORMAL_FILL   = PatternFill('solid', fgColor='FFFFFF')
BODY_FONT     = Font(name='Calibri', size=10)
URL_FONT      = Font(name='Calibri', size=10, color='0066CC', underline='single')
THIN_BORDER   = Border(
    bottom=Side(style='thin', color='DDDDDD'),
)


def _safe_filename(city: str, query: str) -> str:
    slug = re.sub(r'[^\w\-]', '_', f'{city}_{query}')
    ts   = datetime.now().strftime('%Y%m%d_%H%M%S')
    return f'jobs_{slug}_{ts}.xlsx'


def save_to_excel(
    enriched: list[dict],
    city: str,
    query: str,
    output_dir: str,
) -> str:
    """
    Write enriched listings to a styled Excel file.
    Returns the absolute path to the saved file.
    """
    os.makedirs(output_dir, exist_ok=True)
    filepath = os.path.join(output_dir, _safe_filename(city, query))

    scraped_date = datetime.now().strftime('%Y-%m-%d')

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Job Listings'

    # ── Header row ─────────────────────────────────────────────────────
    for col_idx, (label, _key, width, _wrap) in enumerate(COLUMNS, 1):
        cell = ws.cell(row=1, column=col_idx, value=label)
        cell.font      = HEADER_FONT
        cell.fill      = HEADER_FILL
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=False)
        ws.column_dimensions[get_column_letter(col_idx)].width = width

    ws.row_dimensions[1].height = 22
    ws.freeze_panes = 'A2'

    # ── Data rows ──────────────────────────────────────────────────────
    for row_idx, listing in enumerate(enriched, 2):
        is_alt = (row_idx % 2 == 0)
        row_fill = ALT_FILL if is_alt else NORMAL_FILL

        for col_idx, (label, key, _width, wrap) in enumerate(COLUMNS, 1):
            if key == '_city':
                value = city
            elif key == '_query':
                value = query
            elif key == '_scraped_date':
                value = scraped_date
            elif key == '_notes':
                value = ''
            else:
                value = listing.get(key, '') or ''

            cell = ws.cell(row=row_idx, column=col_idx, value=value)
            cell.fill      = row_fill
            cell.border    = THIN_BORDER
            cell.alignment = Alignment(
                vertical='top',
                wrap_text=wrap,
                horizontal='left',
            )

            if label == 'Post URL' and value:
                cell.value    = value
                cell.font     = URL_FONT
                cell.hyperlink = value
            else:
                cell.font = BODY_FONT

        # Taller rows for wrapped description
        ws.row_dimensions[row_idx].height = 60 if any(
            COLUMNS[c - 1][3] for c in range(1, len(COLUMNS) + 1)
        ) else 18

    # ── Auto-filter on header ──────────────────────────────────────────
    ws.auto_filter.ref = ws.dimensions

    # ── Summary sheet ──────────────────────────────────────────────────
    ws_meta = wb.create_sheet('Search Info')
    meta_rows = [
        ('City searched',   city),
        ('Search query',    query),
        ('Total listings',  len(enriched)),
        ('Scraped on',      scraped_date),
        ('File',            os.path.basename(filepath)),
    ]
    for r, (k, v) in enumerate(meta_rows, 1):
        ws_meta.cell(r, 1, k).font  = Font(bold=True)
        ws_meta.cell(r, 2, str(v))
    ws_meta.column_dimensions['A'].width = 20
    ws_meta.column_dimensions['B'].width = 40

    wb.save(filepath)
    return filepath
