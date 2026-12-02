"""Pure logic for shoot-day sides: page selection, stamp text, staleness."""
from datetime import datetime


def scene_label(scene_number):
    return "?" if scene_number is None or scene_number == "" else str(scene_number)


def select_pages(scenes, page_count):
    """Pick whole script pages for a day's scenes, in day scene order.

    A scene with no page_end, or page_end before page_start, is one page.
    Each page appears once, at its first use. Pages past page_count are
    reported in dropped_pages rather than selected. A scene never spans more
    than page_count pages, so a corrupt page_end is cut short there.
    """
    pages = []
    scenes_by_page = {}
    unpaged = []
    dropped = []

    for scene in scenes:
        label = scene_label(scene.get("scene_number"))
        start = scene.get("page_start")
        if start is None:
            unpaged.append(label)
            continue
        end = scene.get("page_end")
        if end is None or end < start:
            end = start
        end = min(end, start + max(page_count, 0))
        for page in range(start, end + 1):
            if page < 1 or page > page_count:
                if page not in dropped:
                    dropped.append(page)
                continue
            if page not in scenes_by_page:
                scenes_by_page[page] = []
                pages.append(page)
            if label not in scenes_by_page[page]:
                scenes_by_page[page].append(label)

    return {
        "pages": pages,
        "scenes_by_page": scenes_by_page,
        "unpaged": unpaged,
        "dropped_pages": dropped,
    }


def stamp_text(day_number, shoot_date, scene_numbers, revision_label):
    """Footer stamp, e.g. 'Day 3 · Mon 14 Dec · Sc 14, 15 · Blue rev'."""
    parts = [f"Day {day_number}"]
    if shoot_date:
        d = datetime.strptime(shoot_date, "%Y-%m-%d")
        parts.append(f"{d:%a} {d.day} {d:%b}")
    parts.append("Sc " + ", ".join(scene_label(n) for n in scene_numbers))
    parts.append(revision_label)
    return " · ".join(parts)


def revision_label(revision_color, version_number):
    if version_number is None:
        return "Original"
    color = (revision_color or "").strip()
    if color:
        return f"{color.capitalize()} rev"
    return f"Rev {version_number}"


def evaluate_staleness(snapshot, current, issued_version_number, latest_version_number):
    """Compare issued scene snapshot against current scenes (matched by scene_id).

    Only scene-level change makes sides out of date. A newer script version
    on its own is reported as information via newer_version.
    """
    snap = {s["scene_id"]: s for s in snapshot}
    cur = {s["scene_id"]: s for s in current}

    changed = [
        scene_label(cur[sid].get("scene_number"))
        for sid, s in snap.items()
        if sid in cur and cur[sid].get("revision_number") != s.get("revision_number")
    ]
    added = [scene_label(s.get("scene_number")) for sid, s in cur.items() if sid not in snap]
    removed = [scene_label(s.get("scene_number")) for sid, s in snap.items() if sid not in cur]

    newer = (
        latest_version_number is not None
        and (issued_version_number is None or latest_version_number > issued_version_number)
    )
    return {
        "out_of_date": bool(changed or added or removed),
        "changed_scenes": changed,
        "added_scenes": added,
        "removed_scenes": removed,
        "newer_version": newer,
    }
