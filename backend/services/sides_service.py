"""Shoot-day sides: find the current script PDF and cut stamped pages from it."""
import fitz  # PyMuPDF

from services.sides_pages import revision_label

BUCKET = "scripts"
STAMP_FONT_SIZE = 8
STAMP_OFFSET_FROM_BOTTOM = 20  # points above the page bottom
STAMP_MIN_BOTTOM_GAP = 6       # lowest the stamp may be pushed to avoid content


class SidesError(Exception):
    """code: not_found | source_missing | no_pages | nothing_changed | storage_error"""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def resolve_source(supabase, script_id):
    """Pick the PDF that sides are cut from for a script."""
    script_rows = (
        supabase.table("scripts")
        .select("id, file_path, preview_pdf_path")
        .eq("id", script_id)
        .limit(1)
        .execute()
        .data
    )
    if not script_rows:
        raise SidesError("not_found", "Script not found.")
    script = script_rows[0]

    latest_rows = (
        supabase.table("script_versions")
        .select("id, version_number, revision_color, pdf_path")
        .eq("script_id", script_id)
        .order("version_number", desc=True)
        .limit(1)
        .execute()
        .data
    )
    if latest_rows:
        latest = latest_rows[0]
        if not latest.get("pdf_path"):
            raise SidesError(
                "source_missing",
                f"Revision {latest['version_number']} was imported without its PDF. "
                "Import the revised PDF again.",
            )
        return {
            "storage_path": latest["pdf_path"],
            "version_id": latest["id"],
            "version_number": latest["version_number"],
            "revision_label": revision_label(latest.get("revision_color"), latest["version_number"]),
        }

    path = script.get("preview_pdf_path")
    if not path and (script.get("file_path") or "").lower().endswith(".pdf"):
        path = script["file_path"]
    if not path:
        raise SidesError("source_missing", "This script has no PDF to cut sides from.")
    return {
        "storage_path": path,
        "version_id": None,
        "version_number": None,
        "revision_label": revision_label(None, None),
    }


def download_source(supabase, storage_path):
    try:
        data = supabase.storage.from_(BUCKET).download(storage_path)
    except Exception as exc:
        raise SidesError("storage_error", f"Could not download the script PDF: {exc}") from exc
    if not data:
        raise SidesError("storage_error", "The script PDF is empty or missing in storage.")
    return data


def _stamp_page(page, text):
    width, height = page.rect.width, page.rect.height
    font = fitz.Font("helv")
    text_width = font.text_length(text, fontsize=STAMP_FONT_SIZE)
    x = (width - text_width) / 2
    content = [fitz.Rect(w[:4]) for w in page.get_text("words")]

    baseline = height - STAMP_OFFSET_FROM_BOTTOM
    while True:
        box = fitz.Rect(x, baseline - STAMP_FONT_SIZE, x + text_width, baseline + 2)
        if not any(box.intersects(c) for c in content) or baseline >= height - STAMP_MIN_BOTTOM_GAP:
            break
        baseline += 1
    page.insert_text((x, baseline), text, fontsize=STAMP_FONT_SIZE, fontname="helv")


def cut_sides(pdf_bytes, pages, stamps):
    """Copy 1-based `pages` in order into a new PDF, stamping each from `stamps`."""
    if not pages:
        raise SidesError("no_pages", "No script pages to cut.")
    if len(set(pages)) != len(pages):
        raise ValueError("A page number may not repeat.")

    src = fitz.open(stream=pdf_bytes, filetype="pdf")
    out = fitz.open()
    try:
        for number in pages:
            if number < 1 or number > src.page_count:
                raise ValueError(f"Page {number} is outside the script ({src.page_count} pages).")
            out.insert_pdf(src, from_page=number - 1, to_page=number - 1)
            text = stamps.get(number)
            if text:
                _stamp_page(out[-1], text)
        return out.tobytes()
    finally:
        out.close()
        src.close()
