"""Find where each scene sits in a script PDF, from the PDF itself.

The scenes table's page_start/page_end are the parser's estimate of screenplay
pages, not PDF page positions (Video Village: 25 PDF pages, stored pages 1-9),
so cutting sides by them prints the wrong pages. Instead, scan the PDF for
scene headings: a text block shaped "13 / INT. HOUSE - NIGHT / 13" (printed
scene number, heading, printed scene number again). A scene runs from its
heading's page to the page of the next heading, and includes that page only
if the scene's text continues onto it (something precedes the next heading
there other than the page number).
"""
import re

import fitz

_HEADING = re.compile(
    r"^\s*(\d{1,3}[A-Z]{0,2})\s*\n\s*((?:INT|EXT|I/E|EST)[^\n]*)",
    re.IGNORECASE,
)
_PAGE_NUMBER = re.compile(r"^\s*\d+\.?\s*$")


def normalize_scene_number(value):
    """'13', ' 13 ', '13.', 13 -> '13'; '12a' -> '12A'; None -> ''."""
    if value is None:
        return ""
    return str(value).strip().rstrip(".").upper()


def _page_layout(page):
    """(headings, content_top) for one page.

    headings: [(scene_number, y_top, continues_from_before)] in reading order;
    continues_from_before is True when real content (not the page number)
    sits above the heading, i.e. the previous scene runs onto this page.
    content_top: y of the first real content block, or None for an empty page.
    """
    blocks = [b for b in page.get_text("blocks") if b[4].strip()]
    blocks.sort(key=lambda b: (b[1], b[0]))
    found = []
    content_top = None
    for block in blocks:
        text = block[4]
        match = _HEADING.match(text)
        if match:
            found.append((normalize_scene_number(match.group(1)), block[1], content_top is not None))
            if content_top is None:
                content_top = block[1]
        elif not _PAGE_NUMBER.match(text):
            if content_top is None:
                content_top = block[1]
    return found, content_top


def _page_regions(headings, content_top, owner, page_bottom):
    """[(owning_scene_number, y0, y1)] top to bottom for one page. Text above
    the first heading belongs to `owner`, the scene still running from the
    previous page (None before the first scene)."""
    if content_top is None:
        return []
    regions = []
    first_y = headings[0][1] if headings else page_bottom
    if first_y > content_top:
        regions.append((owner, content_top, first_y))
    for i, (number, y_top, _) in enumerate(headings):
        y_end = headings[i + 1][1] if i + 1 < len(headings) else page_bottom
        regions.append((number, y_top, y_end))
    return regions


def scan_pdf(pdf_bytes):
    """Where scenes sit in the PDF (1-based pages):

    {'page_count': int,
     'ranges':  {scene_number: (first_page, last_page)},
     'regions': {page: [(scene_number or None, y0, y1), ...]}}

    ranges: a printed number that appears twice keeps its first occurrence.
    regions: each page cut into the vertical block owned by each scene (text
    above a page's first heading belongs to the scene running over from the
    previous page). Raises ValueError if the bytes are not a readable PDF."""
    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise ValueError("unreadable PDF") from exc
    try:
        page_count = doc.page_count
        headings = []  # (scene_number, page, continues_from_before)
        regions = {}
        owner = None
        for index, page in enumerate(doc, start=1):
            page_headings, content_top = _page_layout(page)
            for number, _y, continues in page_headings:
                headings.append((number, index, continues))
            page_regions = _page_regions(page_headings, content_top, owner, page.rect.height)
            if page_regions:
                regions[index] = page_regions
                owner = page_regions[-1][0]
    finally:
        doc.close()

    ranges = {}
    for i, (number, start, _) in enumerate(headings):
        if i + 1 < len(headings):
            _, next_page, next_continues = headings[i + 1]
            end = next_page if next_continues else next_page - 1
        else:
            end = page_count
        ranges.setdefault(number, (start, max(start, end)))
    return {"page_count": page_count, "ranges": ranges, "regions": regions}


def strike_ranges(regions, pages, relevant):
    """{page: [(y0, y1), ...]} for the blocks on `pages` owned by a scene that
    is not in `relevant` (a set of normalized scene numbers). Text with no
    owning scene (a title page) is never struck."""
    strikes = {}
    for page in pages:
        ranges = [(y0, y1) for owner, y0, y1 in regions.get(page, [])
                  if owner is not None and owner not in relevant]
        if ranges:
            strikes[page] = ranges
    return strikes
