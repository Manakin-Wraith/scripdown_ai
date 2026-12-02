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


def _page_headings(page):
    """[(scene_number, continues_from_before)] for the headings on one page.
    continues_from_before is True when real content (not the page number)
    sits above the heading, i.e. the previous scene runs onto this page."""
    blocks = [b for b in page.get_text("blocks") if b[4].strip()]
    blocks.sort(key=lambda b: (b[1], b[0]))
    found = []
    content_above = False
    for block in blocks:
        text = block[4]
        match = _HEADING.match(text)
        if match:
            found.append((normalize_scene_number(match.group(1)), content_above))
            content_above = True
        elif not _PAGE_NUMBER.match(text):
            content_above = True
    return found


def scan_pdf(pdf_bytes):
    """{'page_count': int, 'ranges': {scene_number: (first_page, last_page)}}
    with 1-based pages. A printed number that appears twice keeps its first
    occurrence. Raises ValueError if the bytes are not a readable PDF."""
    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise ValueError("unreadable PDF") from exc
    try:
        page_count = doc.page_count
        headings = []  # (scene_number, page, continues_from_before)
        for index, page in enumerate(doc, start=1):
            for number, continues in _page_headings(page):
                headings.append((number, index, continues))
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
    return {"page_count": page_count, "ranges": ranges}
