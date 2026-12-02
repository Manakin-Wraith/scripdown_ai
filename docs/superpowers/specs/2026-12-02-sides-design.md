# Sides: design

Date: 2026-12-02. Status: awaiting approval.

## Intent

A 1st AD picks a shoot day and prints **sides**: the script pages for only that day's scenes, cut from the real script PDF, ready to hand out with the call sheet. Sides must follow script revisions, because revisions arrive as already-colored PDFs and the right pages must come from the right draft.

## Goals

- One click from a shoot day to a PDF of that day's pages, in schedule order, whole pages, each page once.
- Pages come from the **current script PDF**, so revision-colored pages and margin asterisks print as the writer issued them.
- A header strip on each page says which day, which scenes and which revision the pages belong to.
- The app remembers what each day's sides were cut from and flags a day as **out of date** when a later revision changes its scenes. The user can reprint everything or only the pages that changed.
- Revision import stores the revised PDF. This also closes the backlog gap "viewer PDF stays on the old draft".

## Non-goals

- No marking up clean scripts (detecting changed lines, adding asterisks or tinting pages). Revisions arrive already colored.
- No greying out or highlighting the other scenes on a shared page.
- No per-actor sides (one actor's scenes only).
- No keeping every old revision selectable for printing. Step 1 stores each file, so this can be added later.
- No multi-script shoot days. A shoot day belongs to one schedule and so to one script today (`shooting_days.schedule_id` to `shooting_schedules.script_id`). Multi-script days are an existing call-sheet follow-up and will need sides updated when they land.
- No re-rendering the FDX preview PDF when an FDX revision is imported (see Constraints).

## Anti-goals

- Printing pages from a superseded draft without saying so. A wrong-draft set is worse than no set.
- Page numbers from the new revision pointing into the old PDF.

## Constraints

- Pages are copied from a stored PDF. `scenes.page_start` and `page_end` already track the current draft: revision import updates them (`revision_service.position_fields`).
- `import_revision` currently passes `pdf_path=None` and never keeps the revised file. Only the original upload (`scripts.file_path`) or, for FDX uploads, the generated `scripts.preview_pdf_path` exists today.
- FDX scripts print from the generated preview PDF with its own pagination. An FDX revision import does not regenerate that preview, so sides for a script whose latest revision came from an FDX are unavailable (same rule as "no stored PDF" below).
- Revisions imported before this change have `script_versions.pdf_path = NULL` (the Video Village production has one). Sides must refuse for those, with a clear message, rather than guess.
- The backend uses the service role key, so access checks live in the routes. Reuse `require_production_role` with the `can_edit_call_sheets` capability, the same as call sheets.
- DB migrations are applied manually (Supabase MCP `apply_migration`) before the code that needs them is pushed. The next migration number is 065.
- PyMuPDF 1.25.1 is already in `requirements.txt` and does the page copying and stamping.

## Approaches considered

- **A. Sides belong to the shoot day, next to the call sheet. Chosen.** Button on each day in the production Call Sheet tab and on the schedule day. Saves an "issued" record per day, which enables the out-of-date warning and changed-pages reprint. Cost: one table and a hook in revision import.
- **B. Separate Sides tab on the production.** Works without a call sheet but adds a second place to find a shoot day. Not chosen.
- **C. Generate on demand, save nothing.** Quickest, but can never say a printed set has gone stale. Not chosen.

Decided by the user: A, whole pages, no highlighting of other scenes, header strip, generation gated by call-sheet edit permission.

## Design

### Which PDF is "current"

For a script, the sides source is, in order:

1. The latest `script_versions` row (highest `version_number`). If it has a `pdf_path`, that file (Storage bucket `scripts`).
2. If the script has version rows but the latest has no `pdf_path`: **unavailable**. Return 409 with reason `source_missing` ("Revision N was imported without its PDF. Import the revised PDF again."). The same applies to an FDX revision.
3. If the script has no version rows: `scripts.preview_pdf_path` if set (FDX upload), else `scripts.file_path` if it is a PDF.

### Revision import change

In `import_revision`, when `apply_changes` is true and the upload is a PDF, upload it to Storage (`{script_id}/revisions/v{version_number}-{uuid}.pdf` (random suffix, upsert false, so two concurrent imports cannot overwrite each other)) and pass that path to `create_version_record`. Upload happens before the version row is created, so a failed upload does not leave a version without a file. An FDX revision keeps `pdf_path=NULL` and the rule above applies. The existing viewer endpoint (`supabase_routes.py` near line 2787) should serve the latest version's PDF when present, which closes the viewer gap; this is the only viewer change.

### Page selection

For the day's scenes (`shooting_day_scenes` ordered by `sort_order`):

- Each scene contributes `page_start` through `page_end` (inclusive). A scene with no page numbers is reported as `unpaged_scenes` in the response and left out; if every scene is unpaged the request fails with a clear message.
- Pages are emitted in scene order, each page once. Two scenes that share a page produce that page once, at the position of the first scene that needs it.
- Page numbers are 1-based indexes into the stored PDF. Any page number beyond the PDF's page count is dropped and reported (the stored scene ranges and the PDF disagreeing means the user should check the revision).

### Header strip

Stamp a small line (8 pt) in the bottom margin of every output page: `Day {n} · {shoot date} · Sc {scene numbers on this page} · {revision label}`, for example `Day 3 · Mon 14 Dec · Sc 14, 15 · Blue rev`. The revision label is the revision color of the source version, or "Original" when there is no version row. Scenes listed on a page are the day's scenes whose range includes that page. Bottom margin chosen because screenplay PDFs use the top for revision headers and page numbers.

### Issued record

New table `shooting_day_sides` (migration 065): `id`, `shooting_day_id` (FK, on delete cascade), `script_version_id` (nullable FK to `script_versions`; null means the original upload), `revision_label`, `scene_snapshot` JSONB (`[{scene_id, scene_number, revision_number, page_start, page_end}]` in day order), `generated_by`, `generated_at`. One row per generation; the latest per day is the one used for staleness. RLS is enabled on the table (service role bypasses it). Index on `shooting_day_id`.

### Staleness

A day's sides are **out of date** when, comparing the latest issued record to now, any of these is true (as built, a newer script version alone does not trigger it, only scene-level change does): a snapshot scene's `revision_number` is higher now; a scene is on the day that was not in the snapshot; or a snapshot scene is no longer on the day. The status response lists which scene numbers changed or were added or removed.

"Reprint changed pages" regenerates only the pages of scenes whose `revision_number` increased or that were added, from the current PDF, with the same header strip. It records a new issued record covering the full current day, because the day's set is now current once the user swaps those pages in. This is the user's workflow choice; the doc does not change it.

### Backend

- `services/sides_service.py`: source resolution, page selection, stamping, the issued-record write, and the staleness check. No Flask, no HTTP.
- Routes in `call_sheet_routes.py`, or a new `sides_routes.py` blueprint if that file would grow unwieldy, all under `require_production_role` with `can_edit_call_sheets`:
  - `GET /api/shooting-days/<day_id>/sides/status`: `{available, reason?, latest_issue?, out_of_date, changed_scenes[]}`.
  - `GET /api/shooting-days/<day_id>/sides/pdf?changed_only=true|false`: returns the PDF, records the issue, and returns summary stats in response headers or a JSON-wrapped variant (builder's call, see below).
- Resolve the production from the day the same way `call_sheet_service._resolve_production_id` does.

### Frontend

- A "Sides" button next to the call sheet action on each day in the production Call Sheet tab list and on the schedule day column. Disabled with a tooltip when `available` is false, showing the reason.
- An "Out of date" badge on the day when the status says so, with the changed scene numbers, and a menu: Download all / Download changed pages only.
- All calls through `apiService.js`. Download saves a PDF, as report download already does.

### Tests

- `sides_service`: page selection (shared pages once, order, out-of-range pages dropped, unpaged scenes), source resolution (all three branches including `source_missing`), staleness (each of the four triggers), stamping (page count and text present).
- Revision import stores the PDF and passes its path; FDX leaves it null.
- Frontend: pure helpers (status to badge text) tested with Node's runner; gate on `npm run build`.
- Pytest gate: `pytest tests/`. Frontend lint is broken repo-wide, so do not gate on it.

## Left to the builder

- Whether the PDF endpoint reports skipped pages and the stale flag in response headers or via a separate JSON call.
- Exact stamp font, position and wording within the bottom margin, as long as it does not collide with page content.
- Whether to add a small "attach PDF to the current revision" endpoint for revisions imported before this change. Without it, the user's only recovery is to import the revision PDF again; that is acceptable for v1.
- File naming for the download (suggest `Sides - Day {n} - {date}.pdf`).

## Calls I made (flagged for the user to check)

- Bottom-margin stamp, not top.
- `source_missing` refuses instead of falling back to an older PDF.
- FDX scripts are covered only while they have no FDX revision.
- Each generation writes an issued record (even a download that the user discards), kept simple on purpose.
- One script per day for now, since a day can only belong to one schedule.

## Changes during build

- Staleness fires only on scene-level change (changed, added or removed scenes), not on a newer revision alone.
- Revision PDFs upload to a unique key (`v{n}-{uuid}.pdf`, upsert false) for concurrency safety. The revision viewer signs only paths inside the script's own folder.
- Both per-day sides routes require script-level access (403, reason `forbidden`).
- A production-wide status route was added (it still sends all day ids in one URL).
- A `latest_shooting_day_sides` view and paged reads were added to read the latest record per day.

## Fix after release: pages come from the PDF, not the scenes table

Found on the first real download (Video Village, Day 2): `scenes.page_start` and `page_end` are the parser's screenplay-page estimate, not PDF page positions (25 PDF pages, stored pages 1-9), so the cut pages did not match the day's scenes. The "Page selection" section above assumed they were PDF pages; that assumption was wrong and is superseded.

`services/sides_locator.py` now scans the stored PDF at generation time: a scene heading is a text block shaped `13 / INT. HOUSE - NIGHT / 13`. A scene runs from its heading's page to the next heading's page, including that page only if the scene's text continues onto it. A scene whose printed number is not found is reported in `X-Sides-Unpaged` (the toast says "not found in the script PDF") and left out; if none are found the request fails with `no_pages`. The stored page fields are ignored for cutting and are no longer written to the issued snapshot. Day status no longer reports `unpaged_scenes`, and `no_pages` in status now means the day has no scenes. Pages stay in the day's scene (schedule) order.

## Strike-out of scenes not on the day

The Non-goal "no greying or highlighting of the other scenes on a shared page" is reversed at the user's request (2026-12-02). Whole pages are still cut, but on each page every block owned by a scene that is not on the day is marked: a light grey wash, an X through the block and a small "NOT THIS DAY" label (text stays legible underneath). `sides_locator.scan_pdf` now also returns `regions` (each page cut into the vertical block owned by each scene; text above a page's first heading belongs to the scene running over from the previous page) and `strike_ranges` picks the blocks to mark. The day's scenes are the "relevant" set, including on a "changed pages only" reprint (unchanged day scenes are not struck there). The page's top margin, the footer stamp margin and blocks thinner than 14 pt are left alone. Pages are still in schedule order.

