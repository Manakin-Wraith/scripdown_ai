"""Shoot-day sides: find the current script PDF, cut stamped pages from it,
record each issue, and say when an issued set has gone out of date."""
import logging

import fitz  # PyMuPDF

from db.supabase_client import get_supabase_admin
from middleware.authorization import SCRIPT_NOT_FOUND, get_script_role
from services import call_sheet_service
from services.revision_service import is_script_owned_path
from services.sides_pages import (
    evaluate_staleness,
    revision_label,
    select_pages,
    stamp_text,
)
from services.sides_locator import normalize_scene_number, scan_pdf, strike_ranges

logger = logging.getLogger(__name__)

BUCKET = "scripts"
PAGE_SIZE = 1000  # PostgREST's default max_rows on Supabase
STAMP_FONT_SIZE = 8
STAMP_OFFSET_FROM_BOTTOM = 20  # points above the page bottom
STAMP_MIN_BOTTOM_GAP = 6       # lowest the stamp may be pushed to avoid content
STRIKE_SIDE_MARGIN = 24        # strike-outs stop this far from the page edges
STRIKE_BOTTOM_MARGIN = 40      # and keep the footer (stamp) margin clear
STRIKE_MIN_HEIGHT = 14         # blocks thinner than this are not worth marking
STRIKE_LABEL = "NOT THIS DAY"
STRIKE_LABEL_RIGHT_GAP = 56    # keeps the label clear of the right-margin scene number


class SidesError(Exception):
    """code: not_found | forbidden | source_missing | no_pages | nothing_changed | storage_error"""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def resolve_source(supabase, script_id):
    """Pick the PDF that sides are cut from for a script."""
    found = _sources_by_script(supabase, [script_id])[script_id]
    if found["error"]:
        raise found["error"]
    return found["source"]


def _sources_by_script(supabase, script_ids):
    """script_id -> {"source", "error", "latest_version_number"}, in two queries.

    Exactly one of source (resolve_source's dict) and error (a SidesError) is set.
    """
    script_ids = list(script_ids)
    scripts = (
        supabase.table("scripts")
        .select("id, file_path, preview_pdf_path")
        .in_("id", script_ids)
        .execute()
        .data
        or []
    )
    versions = (
        supabase.table("script_versions")
        .select("id, script_id, version_number, revision_color, pdf_path")
        .in_("script_id", script_ids)
        .execute()
        .data
        or []
    )
    scripts_by_id = {s["id"]: s for s in scripts}
    latest_by_script = {}
    for v in versions:
        current = latest_by_script.get(v["script_id"])
        if current is None or (v.get("version_number") or 0) > (current.get("version_number") or 0):
            latest_by_script[v["script_id"]] = v

    result = {}
    for script_id in script_ids:
        latest = latest_by_script.get(script_id)
        entry = {
            "source": None,
            "error": None,
            "latest_version_number": latest["version_number"] if latest else None,
        }
        try:
            entry["source"] = _source_from_rows(scripts_by_id.get(script_id), latest)
        except SidesError as exc:
            entry["error"] = exc
        result[script_id] = entry
    return result


def _source_from_rows(script, latest):
    if not script:
        raise SidesError("not_found", "Script not found.")
    if latest:
        if not latest.get("pdf_path"):
            raise SidesError(
                "source_missing",
                f"Revision {latest['version_number']} was imported without its PDF. "
                "Import the revised PDF again.",
            )
        _require_owned_path(script["id"], latest["pdf_path"])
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
    _require_owned_path(script["id"], path)
    return {
        "storage_path": path,
        "version_id": None,
        "version_number": None,
        "revision_label": revision_label(None, None),
    }


def _require_owned_path(script_id, path):
    """Script rows are client-writable, so a stored path must sit in this
    script's own Storage folder before the service role downloads it."""
    if not is_script_owned_path(script_id, path):
        logger.warning("Sides: refusing PDF path outside script %s folder: %r", script_id, path)
        raise SidesError("source_missing", "This script's stored PDF could not be used for sides.")


def download_source(supabase, storage_path):
    try:
        data = supabase.storage.from_(BUCKET).download(storage_path)
    except Exception as exc:
        logger.warning("Sides: downloading %s from storage failed: %s", storage_path, exc)
        raise SidesError("storage_error", "Could not download the script PDF.") from exc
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


def _strike_out(page, y_ranges):
    """Mark blocks of scenes that are not on this day: a light grey wash, an X
    through the block and a small label. The text stays legible underneath."""
    width, height = page.rect.width, page.rect.height
    for y0, y1 in y_ranges:
        top = max(0.0, y0 - 2)
        bottom = min(y1 - 2, height - STRIKE_BOTTOM_MARGIN)
        if bottom - top < STRIKE_MIN_HEIGHT:
            continue
        rect = fitz.Rect(STRIKE_SIDE_MARGIN, top, width - STRIKE_SIDE_MARGIN, bottom)
        shape = page.new_shape()
        shape.draw_rect(rect)
        shape.finish(fill=(0.5, 0.5, 0.5), fill_opacity=0.18, color=None)
        shape.draw_line(rect.top_left, rect.bottom_right)
        shape.draw_line(rect.top_right, rect.bottom_left)
        shape.finish(color=(0.25, 0.25, 0.25), width=1.2, closePath=False)
        shape.commit()
        label_width = fitz.Font("helv").text_length(STRIKE_LABEL, fontsize=8)
        page.insert_text((rect.x1 - label_width - STRIKE_LABEL_RIGHT_GAP, rect.y0 + 11), STRIKE_LABEL,
                         fontsize=8, fontname="helv", color=(0.25, 0.25, 0.25))


def cut_sides(pdf_bytes, pages, stamps, strikes=None):
    """Copy 1-based `pages` in order into a new PDF, stamping each from `stamps`.
    `strikes` maps a source page to [(y0, y1), ...] blocks to strike out."""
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
            if strikes and strikes.get(number):
                _strike_out(out[-1], strikes[number])
            text = stamps.get(number)
            if text:
                _stamp_page(out[-1], text)
        return out.tobytes()
    finally:
        out.close()
        src.close()


# ---- day data ----

def _load_day(supabase, day_id):
    days = (
        supabase.table("shooting_days")
        .select("id, schedule_id, day_number, shoot_date")
        .eq("id", day_id)
        .limit(1)
        .execute()
        .data
    )
    if not days:
        raise SidesError("not_found", "Shooting day not found.")
    day = days[0]
    schedules = (
        supabase.table("shooting_schedules")
        .select("script_id")
        .eq("id", day.get("schedule_id"))
        .limit(1)
        .execute()
        .data
    )
    if not schedules:
        raise SidesError("not_found", "Shooting day not found.")
    return {
        "day_id": day["id"],
        "day_number": day.get("day_number"),
        "shoot_date": day.get("shoot_date"),
        "script_id": schedules[0].get("script_id"),
    }


def require_script_access(day_id, user_id):
    """Production role is not enough: the caller must also be able to open the
    day's script (script pages are what sides expose). Raises SidesError."""
    supabase = get_supabase_admin()
    day = _load_day(supabase, day_id)
    role = get_script_role(day["script_id"], user_id, supabase)
    if role is SCRIPT_NOT_FOUND:
        raise SidesError("not_found", "Script not found.")
    if not role:
        raise SidesError("forbidden", "You do not have access to this script.")


def _snapshot_entry(scene):
    return {
        "scene_id": scene["id"],
        "scene_number": scene.get("scene_number"),
        "revision_number": scene.get("revision_number") or 0,
    }


def _fetch_all(make_query, order_column):
    """Every row of a query, read PAGE_SIZE rows at a time so PostgREST's
    max_rows cap can't silently cut the result. make_query() must build a
    fresh filtered query each call; order_column must be unique."""
    rows = []
    offset = 0
    while True:
        page = (
            make_query()
            .order(order_column)
            .range(offset, offset + PAGE_SIZE - 1)
            .execute()
            .data
            or []
        )
        rows.extend(page)
        if len(page) < PAGE_SIZE:
            return rows
        offset += PAGE_SIZE


def _scenes_by_day(supabase, days):
    """day_id -> snapshot entries for its current scenes in sort_order.
    Scenes are read by script (a short id list) and joined here. A day-scene
    link whose scene row is gone, or whose scene is omitted (a revision keeps
    an omitted scene's stale position), counts as off the day."""
    day_ids = [d["day_id"] for d in days]
    script_ids = list({d["script_id"] for d in days})
    links = _fetch_all(
        lambda: supabase.table("shooting_day_scenes")
        .select("id, shooting_day_id, scene_id, sort_order")
        .in_("shooting_day_id", day_ids),
        "id",
    )
    scenes = _fetch_all(
        lambda: supabase.table("scenes")
        .select("id, scene_number, scene_order, revision_number, is_omitted")
        .in_("script_id", script_ids),
        "id",
    )
    scenes_by_id = {s["id"]: s for s in scenes}

    result = {day_id: [] for day_id in day_ids}
    links.sort(key=lambda link: (link.get("sort_order") is None, link.get("sort_order") or 0))
    for link in links:
        scene = scenes_by_id.get(link["scene_id"])
        if scene and not scene.get("is_omitted"):
            result[link["shooting_day_id"]].append(_snapshot_entry(scene))
    return result


def _latest_issues(supabase, day_ids):
    """day_id -> its most recent shooting_day_sides row (highest generated_at),
    read from the latest_shooting_day_sides view: one row per day."""
    rows = _fetch_all(
        lambda: supabase.table("latest_shooting_day_sides")
        .select("shooting_day_id, version_number, revision_label, scene_snapshot, "
                "generated_by, generated_at")
        .in_("shooting_day_id", day_ids),
        "shooting_day_id",
    )
    return {row["shooting_day_id"]: row for row in rows}


def _issued_snapshot(issue):
    return [
        {**entry, "revision_number": entry.get("revision_number") or 0}
        for entry in (issue.get("scene_snapshot") or [])
    ]


# ---- status ----

def _build_status(scenes, issue, source_entry):
    status = {
        "available": True,
        "reason": None,
        "message": None,
        "latest_issue": None,
        "out_of_date": False,
        "changed_scenes": [],
        "added_scenes": [],
        "removed_scenes": [],
        "newer_version": False,
    }
    if issue:
        status["latest_issue"] = {
            "generated_at": issue.get("generated_at"),
            "revision_label": issue.get("revision_label"),
            "generated_by": issue.get("generated_by"),
        }
        status.update(evaluate_staleness(
            _issued_snapshot(issue), scenes,
            issue.get("version_number"), source_entry["latest_version_number"],
        ))

    error = source_entry["error"]
    if error and error.code != "source_missing":
        raise error
    if error:
        status.update(available=False, reason="source_missing", message=error.message)
    elif not scenes:
        status.update(available=False, reason="no_pages",
                      message="This day has no scenes to print.")
    return status


def _statuses_for_days(supabase, days):
    if not days:
        return {}
    day_ids = [d["day_id"] for d in days]
    scenes_by_day = _scenes_by_day(supabase, days)
    issues = _latest_issues(supabase, day_ids)
    sources = _sources_by_script(supabase, {d["script_id"] for d in days})
    return {
        d["day_id"]: _build_status(scenes_by_day[d["day_id"]], issues.get(d["day_id"]),
                                   sources[d["script_id"]])
        for d in days
    }


def get_status(day_id):
    supabase = get_supabase_admin()
    day = _load_day(supabase, day_id)
    return _statuses_for_days(supabase, [day])[day_id]


def get_production_statuses(production_id, user_id):
    """day_id -> get_status shape for every day the user can see, in bulk queries."""
    days = call_sheet_service.list_shoot_days(production_id, user_id)
    return _statuses_for_days(get_supabase_admin(), days)


# ---- generation ----

def _changed_or_added(issue, scenes):
    if not issue:
        return []
    issued = {s["scene_id"]: s["revision_number"] for s in _issued_snapshot(issue)}
    return [
        s for s in scenes
        if s["scene_id"] not in issued or issued[s["scene_id"]] != s["revision_number"]
    ]


def _scan_pdf(pdf_bytes):
    """Where each printed scene sits in the PDF (see sides_locator)."""
    try:
        return scan_pdf(pdf_bytes)
    except Exception as exc:
        logger.warning("Sides: stored script PDF could not be read: %s", exc)
        raise SidesError("storage_error", "The stored script PDF could not be read.") from exc


def _place_scenes(scenes, ranges):
    """Copies of `scenes` with page_start/page_end set to where the scene's
    printed number is found in the PDF (None when it is not found there).
    The scenes table's own page numbers are the parser's estimate, not PDF
    pages, so they are never used for cutting."""
    placed = []
    for scene in scenes:
        found = ranges.get(normalize_scene_number(scene.get("scene_number")))
        placed.append({**scene,
                       "page_start": found[0] if found else None,
                       "page_end": found[1] if found else None})
    return placed


def generate(day_id, user_id, changed_only=False):
    """Cut the day's sides PDF and record the issue (full current day snapshot)."""
    supabase = get_supabase_admin()
    day = _load_day(supabase, day_id)
    scenes = _scenes_by_day(supabase, [day])[day_id]
    if not scenes:
        raise SidesError("no_pages", "This day has no scenes to print.")

    to_print = scenes
    if changed_only:
        to_print = _changed_or_added(_latest_issues(supabase, [day_id]).get(day_id), scenes)
        if not to_print:
            raise SidesError("nothing_changed",
                             "No scenes have changed or been added since sides were last issued.")

    source = resolve_source(supabase, day["script_id"])
    pdf_bytes = download_source(supabase, source["storage_path"])
    scan = _scan_pdf(pdf_bytes)
    selection = select_pages(_place_scenes(to_print, scan["ranges"]), scan["page_count"])
    if not selection["pages"]:
        raise SidesError("no_pages", "None of this day's scenes could be found in the script PDF.")

    on_this_day = {normalize_scene_number(s.get("scene_number")) for s in scenes}
    strikes = strike_ranges(scan["regions"], selection["pages"], on_this_day)
    shoot_date = str(day["shoot_date"])[:10] if day["shoot_date"] else None
    stamps = {
        page: stamp_text(day["day_number"], shoot_date, labels, source["revision_label"])
        for page, labels in selection["scenes_by_page"].items()
    }
    try:
        pdf = cut_sides(pdf_bytes, selection["pages"], stamps, strikes)
    except SidesError:
        raise
    except Exception as exc:
        logger.exception("Sides: cutting pages for day %s failed", day_id)
        raise SidesError("storage_error", "The stored script PDF could not be read.") from exc

    supabase.table("shooting_day_sides").insert({
        "shooting_day_id": day_id,
        "script_version_id": source["version_id"],
        "version_number": source["version_number"],
        "revision_label": source["revision_label"],
        "scene_snapshot": scenes,
        "generated_by": user_id,
    }).execute()

    return {
        "pdf": pdf,
        "filename": f"Sides - Day {day['day_number']} - {shoot_date or 'undated'}.pdf",
        "unpaged_scenes": selection["unpaged"],
        "dropped_pages": selection["dropped_pages"],
    }
