# 06 AI analysis and breakdown

Status: **read end to end (2026-12-15).** Every statement below was read in the code at the cited line. Nothing is assumed. Items that need the database or a live run are listed separately under "Not verified".

`R` = `backend/routes/supabase_routes.py`. Line numbers are as of branch `fix/close-public-db-access`, commit `ab83350`.

## 1. What "the breakdown" is, in data terms

A breakdown is **per scene**, stored as columns on the `scenes` row. It is not a separate table.

AI-written columns (the exact set, `R:2989-3011` single scene and `R:3553-3575` bulk, identical keys):

| Column | Type written | Source |
|---|---|---|
| `characters` | list of strings | speakers from parser merged with AI names, then alias-mapped |
| `props`, `wardrobe`, `special_fx`, `vehicles`, `makeup_hair`, `locations`, `sound` | list of strings | AI |
| `atmosphere`, `description` | string | AI |
| `time_transition`, `is_new_story_day`, `timeline_code` | string / bool / string | AI |
| `story_day_confidence` | constant `0.7` | hard-coded (`R:3009`, `R:3573`) |
| `page_length_eighths` | int | recomputed from stored `scene_text` (see 4.7) |
| `setting`, `location_canonical` | string | `_apply_location_alias` (`R:3549`) |
| `analysis_status`, `analysis_error`, `analysis_error_category` | state | code |

Columns the code path **requests from the AI but never stores**: `extras` (requested in the prompt, `R:3121-3123,3146`; absent from both `update_data` dicts). Columns that reports and the item API treat as breakdown categories but **nothing in the live AI path ever writes**: `extras`, `animals`, `stunts` (`R:3941` allowed list; `report_service.py:782,2411`). They can only come from user-added items.

Deterministic columns written at upload, before AI (`services/scene_records.py:7-51`): `scene_number`, `scene_order`, `int_ext`, `setting`, `time_of_day`, `scene_text` (**cut to 5,000 chars**, line 33), `text_start`, `text_end`, `page_start`, `page_end`, `page_length_eighths`, `location_parent/specific/hierarchy/canonical`, `shot_type`, `speakers` (names only, counts dropped, line 49), `transitions`, `parse_method`, `analysis_status='pending'`, `is_manual=False`.

User-created breakdown lives in a **different table**, `department_items` (`R:3745-3846`): `item_type`, `item_name`, `department_id`, `status`, `priority`, `source_type='manual'`, `created_by`. Reports merge both sources (`report_service.py:659-676`, `797-809`, `1256-1263`).

## 2. Flow, step by step

### Stage A. Upload (`R:395-571`, `POST /api/upload`, `@require_auth` only)

1. Reads the whole file into memory (`R:425`). No size, page-count or type check beyond `.fdx` vs not (`R:429`).
2. Uploads the original to Storage bucket `scripts` at `{script_id}/{filename}` (`R:445-453`). A failure is only printed; the script row is still created with that path.
3. **FDX**: `parse_fdx_upload` (`R:455-456`). **PDF**: pdfplumber `page.extract_text()` per page (`R:463-473`), title-page regexes (`R:477`, function `R:574-726`).
4. Inserts `scripts` row (`R:492-515`) with `full_text` and `analysis_status:'pending'`, then `script_pages` in batches of 50 (`R:519-532`).
5. Scene detection:
   - FDX: `create_scenes_from_parsed` (`R:537`).
   - PDF: `detect_and_create_scenes_v2` (`R:547`, defined `R:735`). It calls `parse_screenplay` (`R:749`). If that raises, or returns 0 scenes, it runs a third detector `detect_and_create_scenes` (`R:754-759`, defined `R:904`).
6. Returns 201 with `script_id`, count, `parse_method` (`R:551-558`). The user is then sent to `/scenes/:id` (`ScriptUpload.jsx:168-169`).

### Stage B. Parse (`services/screenplay_parser.py`)

- `parse_screenplay` (`:116`) calls `extract_text_dual_path` (`:75`), which re-opens the PDF and extracts every page **twice** (`extract_text()` and `extract_text(layout=True)`). Together with step A3 that is three extractions per page.
- Layout text → `normalize_screenplay_text` (`text_normalizer.py:48-87`: kerning collapse, CONTINUED/(MORE) removal, standalone number lines removed, smart quotes replaced, whitespace collapsed) → vendored grammar parser `ScreenplayParser.parse` (`lib/screenpy/parser/core.py:104-259`).
- The grammar parser is **indentation based** (`core.py:73-102`: character names ~30+ spaces, dialogue 10-29). A line is a scene heading only if it passes `_parse_shot_heading` (`core.py:262-292`): all-caps, or starts with `INT.`/`EXT.`, numbered `1. INT.`/`1 INT.`/`A1 INT.`, or `FLASHBACK -`-style prefix. "Master" headings become scenes (`screenplay_parser.py:200-210`).
- Per scene (`:218-320`): location hierarchy from heading, time of day (default `"DAY"`, `:239`), scene number from the heading text, **else the position `i+1`** (`:252`), char offsets, page range, `scene_text = finalize_scene_text(...)`, `content_hash` (md5, first 16 hex; `extraction_pipeline.py` `compute_content_hash`), speakers and transitions between this master and the next.
- `text_start`/`text_end` are offsets into the **normalized layout text** (`:262-279`), not into `scripts.full_text` (which is raw text joined by `"\n\n"`, `R:473`). The two are different strings.
- Regex fallback (`:322-396`): `detect_scene_headers` (`extraction_pipeline.py:147-196`) with the 11 patterns at `:66-104`. It sets `'position': text.find(line)` (`:185`), which returns the **first** occurrence of that line, so two scenes with an identical heading line get the same start offset.
- Speakers in the regex path are `{}` (`screenplay_parser.py:379`), so the AI prompt takes its "full" branch.

### Stage C. Scene rows (`R:764-837`)

`build_scene_record` for each parsed scene, inserted in chunks of 25 into `scenes`, and a mirror row into `scene_candidates` (`R:781-799`). If a chunk fails it is retried row by row, and row failures are only printed (`R:808-834`). The endpoint still returns 201 with whatever count succeeded. `scene_candidates` has no readers in the live path (only `analysis_queue_service.py` and `script_service.py`, both legacy).

### Stage D. Trigger (user clicks Analyze in `SceneViewer.jsx`)

- All scenes: `analyzeBulkScenes` → `POST /api/scripts/:id/analyze/bulk` (`R:3200-3267`).
- One scene: `analyzeScene` → `POST /api/scenes/:id/analyze` (`R:2862-3050`).
- Retry: `POST /api/scripts/:id/scenes/retry-failed` (`R:3276-3327`).
- Revision import re-queues changed/added scenes through the same worker (see 5).

Gate (all three): `@require_auth`, `@require_script_role('member')`, `@require_breakdown_entitlement` (`entitlement_service.py:291-304`, one `get_entitlement` call), then `consume_breakdown` (`entitlement_service.py:201-222`, which calls `get_entitlement` again). Rule: Tier 2 active → free; else if a negative ledger row already exists for this `script_id` → free; else balance must be > 0 and one row of `-1` is inserted. This happens **before** any scene is processed and is **not** undone on failure. A second analysis of the same script never charges again. `retry-failed` calls it too (no extra charge, per the rule above).

### Stage E. The worker (`R:3336-3447`, `process_bulk_analysis_job`)

- Started as `threading.Thread(daemon=True)` inside the web process (`R:3255-3260`). Gunicorn runs `--workers 2 --worker-class gthread --threads 4` (`backend/Procfile`).
- Selected scenes: bulk = `analysis_status in ('pending','error')` ordered by `scene_number` (`R:3230`); retry = `'failed'` (`R:3297-3298`); revision = the ids from `apply_revision_changes`.
- Strictly serial `for` loop. Per scene up to `max_retries = 3` attempts (`R:3350, 3365`). Rate-limit detection is substring match on `str(e).lower()` for `429`, `resource_exhausted`, `rate`, `quota` (`R:3374-3375`). Backoff `base_delay*2**attempt` (6/12/24 s). On any other error the loop retries immediately with no delay.
- After each scene: updates `analysis_jobs.progress` (`R:3402-3409`), then `time.sleep(current_delay)` (`R:3413`); `current_delay` starts at 3 s, +2 s per rate-limit retry up to 10 s, reset to 3 on success.
- After the loop: `recalculate_story_days(script_id)` if anything succeeded (`R:3416-3422`), then job status `completed` or `completed_with_errors` (`R:3425-3431`).
- Nothing records the thread. If the process dies, no code resets scenes left in `analyzing`, and no code resumes the job. `grep "'analyzing'"` shows it is set at `R:2893` and `R:3469` and read at `R:2856` (and in an admin script); never reset.

### Stage F. One scene (`analyze_scene_internal`, `R:3450-3578`; the endpoint version `R:2866-3050` is a near-copy)

1. `SELECT *` the scene (`R:3462`); `UPDATE analysis_status='analyzing'` (`R:3469`).
2. Text = `scenes.scene_text`; only if shorter than 10 chars, falls back to `scripts.full_text[text_start:text_end]` (`R:3473-3480`), which uses offsets from a different text (see Stage B).
3. `known_speakers` from `scenes.speakers`: list → `{name: {}}` (`R:3487-3492`). `scene_shot_type`, `location_hierarchy` from the row.
4. Previous scene: `db.get_scene_by_order(script_id, scene_order - 1)` (`R:3503-3509`; `db/supabase_client.py:369-383`). It returns the previous row's header and its **AI-written `description`**.
5. `analyze_scene_with_gemini` (`R:3053-3197`):
   - API key from env; `genai.configure` on every call (`R:3067-3071`).
   - Prompt (`R:3115-3166`): setting, previous-scene block (header + description, or "FIRST scene"), optional pre-extracted context (speakers, shot type, hierarchy if >1), then `scene_text[:8000]` (`R:3120`; but stored text is already ≤5,000), category list, story-timeline instructions, a JSON template.
   - Two prompt variants (`R:3102-3113`): with speakers, the model is told to return only `non_speaking_characters`; without, `characters`.
   - Call: `generate_with_retry(prompt, GenerationConfig(temperature=0.3))` (`R:3169-3172`). No response schema, no JSON mime type.
   - Cleanup: regex strips a leading ```` ```json ```` and trailing fence (`R:3176-3177`); `json.loads`; failure → `GeminiError("bad_response")` (`R:3179-3182`).
   - If speakers existed: `characters = merge_to_character_list(known_speakers, ai_characters)` (`R:3185-3187`). Otherwise `characters` is whatever the model returned (not uppercased or validated by code).
   - Story fields defaulted (`R:3190-3192`).
6. `gemini_client.generate_with_retry` (`services/gemini_client.py:69-100`): builds `genai.GenerativeModel(get_gemini_model_name())` on every attempt (`:80`); model = env `GEMINI_MODEL` or default `gemini-flash-latest` (`utils/gemini_config.py`). Attempt budgets per error class at `:25-33` (timeout/rate_limit/server 3, model_unavailable 2, bad_response/unknown 1), backoff bases at `:35` (rate_limit 6 s). Empty text → `GeminiError("bad_response")`. Terminal failure raises `GeminiError(category)`.
7. Character merge rules (`services/entity_resolver.py`): speaker names are canonical; an AI name merges into a speaker if equal, or either contains the other when ≥3 chars (`_names_match`, `:120-160`), or last tokens equal (≥3 chars). Substring rule means `"MAN"` merges into `"WOMAN"`. Unmatched AI names are added uppercased (`:77-96`).
8. Alias map: `SELECT alias, canonical_name FROM character_aliases WHERE script_id` per scene (`R:3531-3544`), applied with `.strip().upper()` lookup.
9. Eighths: recomputed from the stored `scene_text` via `calculate_eighths_from_content` (`R:3521-3527`; `utils/scene_calculations.py:9-41`): `round(lines/55*8)`, clamped 1 to 80, where `lines` counts every `\n` including blank lines.
10. Location: `_apply_location_alias` (`R:5006-5033`) does 2 queries (`location_aliases`, `sub_location_aliases`) and calls `resolve_location`, which overwrites `setting` and `location_canonical`.
11. One `UPDATE scenes` with the dict in section 1 (`R:3577`). Status `complete`.
12. Errors: in the bulk path an exception after 3 attempts sets `failed` + message + category (`R:3385-3399`). In the endpoint path a `GeminiError` sets `failed` and returns 200 (`R:2942-2954`); other exceptions set `error` and return 500 (`R:3041-3050`). Status vocabulary in use: `pending`, `analyzing`, `complete`, `failed`, `error`.

### Stage G. Story days (`services/story_day_service.py`)

`recalculate_story_days` (`:17-152`): loads all scenes ordered, walks them once; first scene = Day 1; a scene with `is_new_story_day` increments; locked scenes reset the counter; segment scenes get no day. Writes via `bulk_update_story_days`, which is a loop of one `UPDATE` per changed scene (`db/supabase_client.py:403-417`). Called after a bulk job (`R:3419`) and, for the single-scene endpoint, on every call (`R:3021-3024`, full pass only when no scene is left pending/analyzing, `R:2845-2859`).

### Stage H. How the UI gets the result

- `GET /api/scripts/:id/scenes` (`R:1100-1203`) does `select('*')` on all scenes (`R:1108`), plus two more queries (`shooting_day_scenes`, `timeline_segments`), and returns a whitelist of fields including full `scene_text`.
- During bulk analysis `SceneViewer.jsx` calls that endpoint every 3 s (`startPollingForUpdates`, `setInterval ... 3000`) and stops when no scene is `pending` or `analyzing`. It never uses the returned `job_id`. Polling lives in component state and stops on unmount.
- User edits: add an item → `department_items` (`R:3745`). Remove an AI item → `PATCH .../remove-ai-item` rewrites the scene's JSONB array without that string (`R:3914-3960`, allowed columns at `R:3941`).
- `AnalysisContext.jsx` polls `/api/analysis/status` and starts via `/api/scripts/:id/analysis/start`. No such routes exist in the live backend (`grep` finds them only in a test). It is mounted in `App.jsx` and its status is read by `TopBar`, `ScriptLibrary`, `AnalysisStatusBadge`.

## 3. Revision re-analysis (`services/revision_service.py:270-353`)

- `ADDED`: new scene inserted, id queued for analysis. `MODIFIED`: row updated from the new parse (including `analysis_status='pending'`, `scene_text`), id queued, old breakdown arrays are **not cleared** until analysis finishes. `REMOVED`: `is_omitted=True`. `UNCHANGED`: only position fields updated; breakdown kept.
- Queued through the same `process_bulk_analysis_job` (thread started at `R:4686`, job type `revision_reanalysis`).

## 4. Verified problems in the current breakdown

Each is a defect in code as read, independent of any data.

1. **Truncation to 5,000 characters** at storage (`scene_records.py:33`; `R:1066`). The prompt's `[:8000]` is therefore never reached.
2. **Eighths shrink after analysis.** Upload computes eighths from the full text (`scene_records.py:17`); analysis recomputes from the already-truncated stored text (`R:3521-3523`). Scenes longer than about 5,000 characters are under-measured after analysis.
3. **`extras` requested, discarded** (see section 1).
4. **Offsets point into different strings** (Stage B). The only reader of `text_start/text_end` against `full_text` found here is the fallback at `R:3478-3480`.
5. **Regex fallback duplicate-heading offset** (`extraction_pipeline.py:185`).
6. **Retries multiply.** `generate_with_retry` already retries (≤3); the worker retries the whole call again (≤3) (`R:3365`).
7. **No recovery of `analyzing`.** The worker is a daemon thread; nothing resets or resumes (Stage E). The UI treats `analyzing` as unfinished, so its poll does not terminate.
8. **Credit charged before work and never refunded** (Stage D).
9. **Re-analysis rewrites the AI arrays wholesale.** A removal made through `remove-ai-item` lives in those arrays, so it is lost when the scene is re-analyzed. Items in `department_items` are untouched.
10. **Two near-identical implementations** (`analyze_scene` vs `analyze_scene_internal`) that already differ (story-days handling, `error` vs raise).
11. **`entity_resolver` substring rule** merges distinct names (`MAN`/`WOMAN`).
12. **Ingest is not atomic** and reports success on partial scene insert (Stage C). Storage failure is swallowed (A2).
13. **Per-scene overhead that repeats:** `SELECT *` of the scene, `get_entitlement` queries (twice per request), alias map, two location alias queries, previous-scene query, progress update.

## 5. Dead or misleading (verified by search, not by running)

- `services/analysis_queue_service.py`, `services/analysis_worker.py` (SQLite), `routes/analysis_routes.py` (`<int:script_id>` routes), `services/analysis_service.py`, `scene_enhancer.py`, `ai_scene_detector.py`, `script_service.py`, `gemini_service.analyze_script` (first 3 scenes). No live caller of any of these found.
- Frontend `AnalysisContext`, `AnalysisStatusBadge` call non-existent routes. `ScriptUpload.jsx:181` calls `/scripts/:id/detect-scenes-ai`; no such route found.
- `CLAUDE.md` describes a resumable queue with aggregate jobs. That is not the running code.

## 6a. Measured on the live database (2026-12-15, read-only SELECTs, project slateone)

| Fact | Result |
|---|---|
| Size | 36 scripts, 1,955 scenes, 1,723 pages. Avg 56 scenes/script, max 184; avg 48 pages, max 124 |
| Scene status | 1,354 complete, 600 pending, 1 failed, **0 stuck in `analyzing`** right now |
| Scripts | 35 with scenes: 17 fully done, 2 partly analyzed, **15 never analyzed** |
| Parse method | 1,307 scenes `grammar`, **648 `regex` (33%)** |
| Job speed (23 jobs) | Successful jobs run about 4.4 to 6.6 s per scene (e.g. 184 scenes 1,039 s; 165 scenes 967 s; 48-scene revision 657 s = 13.7 s/scene). One 120-scene job took 1,797 s (15 s/scene). Of that, 3 s/scene is the fixed sleep |
| Failed jobs | 4 jobs finished `completed_with_errors` with 6, 19, 20 and 23 failed scenes, costing about 55 to 73 s per failed scene (retry stacking) |
| Long scenes | 54 scenes stored at 5,000+ chars: true length avg 8,617, **max 52,924** chars. 41 of them are analyzed on truncated text. The 52,924-char scene is almost certainly a missed scene heading, not one scene |
| `extras` | 0 of 1,955 scenes have any (confirmed: AI output discarded) |
| Duplicate-heading offset bug | 0 regex-method scenes share a `text_start` (not observed; note the inline route fallback also stores `regex`) |

Still unmeasured: Gemini latency per call, upload duration, token use, how often the `full_text` fallback runs.

## 6. Not verified (needs database or a run)

- How long upload takes for a 100-page PDF; how long a scene takes in Gemini; real job durations; token use.
- How many existing scenes exceed 5,000 chars, are stuck in `analyzing`, or have `failed`.
- How often grammar vs regex fallback is used; how often the `full_text` fallback at `R:3473` fires.
- Whether `scenes` columns exist for every key written (schema read only from migrations, not the live database).
- Whether Gemini's `gemini-flash-latest` currently resolves to the same model each day.

Baseline queries to close these are in `docs/ARCH_Import_and_Analysis_Floorplan.md` section 9. The Supabase connector must be re-authed first.

## Questions for the owner

- [ ] Must `extras`, `animals`, `stunts` be AI-extracted, or are they user-only by design?
- [ ] Should a user's removal of an AI item survive re-analysis?
- [ ] Is a failed run supposed to cost the credit?
- [ ] Keep `story_day_confidence` as a constant 0.7, or drop it?

## Decision (keep, change, drop)

_Open. Proposed shape: `docs/ARCH_Import_and_Analysis_Floorplan.md` section 4._
