# Import, breakdown and analysis: architectural floorplan

Audit date 2026-12-15. Scope: script upload, scene detection, AI breakdown, and how progress and results reach the UI.

**Evidence labels.** *verified* = read in the code this session. *estimate* = reasoned from the code, not measured. *unchecked* = needs the database or a production run. The Supabase connector was on the wrong account, so **no live data was queried**: every timing and failure rate below is an estimate until `/mcp` is re-authed and the queries in section 9 are run.

---

## 1. The live path today (what actually runs)

```
Browser (ScriptUpload.jsx)
  POST /api/upload  (multipart, one request, waits for everything)
        │
        ▼
routes/supabase_routes.py :: upload_script            [gunicorn web process]
  1. write temp file; upload original to Storage ('scripts' bucket)   (failure only logged)
  2. PDF: pdfplumber pass #1  → page.extract_text()  → scripts.full_text + script_pages
     FDX: services/fdx_parser.py (structured, no pdfplumber)
  3. title-page regex metadata (extract_title_page_metadata)
  4. INSERT scripts, INSERT script_pages (batches of 50)
  5. services/screenplay_parser.parse_screenplay:
        pdfplumber pass #2 and #3 (raw + layout=True per page)
        text_normalizer → vendored lib/screenpy grammar parser
        fallback: regex on raw text (services/extraction_pipeline.detect_scene_headers)
     if the parser throws or finds 0 scenes → a THIRD detector (detect_and_create_scenes, regex inline in the route)
  6. build_scene_record → INSERT scenes + scene_candidates (batches of 25, one-by-one fallback)
  7. 201 {script_id, scene_candidates, parse_method}

Browser → /scenes/:id → user clicks Analyze
  POST /api/scripts/:id/analyze/bulk   (or POST /api/scenes/:id/analyze for one scene)
        │  @require_breakdown_entitlement + consume_breakdown (one credit per script, ever)
        ▼
  threading.Thread(daemon) → process_bulk_analysis_job      [same web process, dies on deploy]
     for each scene, strictly serial:
        analyze_scene_internal:
           SELECT scene; UPDATE status='analyzing'; SELECT previous scene (for context)
           build prompt (scene_text[:8000], speakers, hierarchy, previous scene summary)
           Gemini generate_content (gemini-flash-latest, free-text JSON, temp 0.3)
           SELECT character_aliases; _apply_location_alias (more queries)
           recompute eighths; UPDATE scenes (characters, props, wardrobe, ... story-day fields)
        UPDATE analysis_jobs.progress
        sleep 3s (more after rate limits)
     recalculate_story_days (one UPDATE per changed scene)

Browser polls GET /api/scripts/:id/scenes every 3 s (full scene list incl. all text/JSON)
  until no scene is 'pending' or 'analyzing'.
```

Revision import (`/versions/import`) reuses the same parser and the same bulk worker for changed scenes (`revision_reanalysis` job), so everything in section 3 hits it too.

Data touched: `scripts`, `script_pages`, `scenes` (breakdown arrays live here as JSONB), `scene_candidates` (write-only mirror), `analysis_jobs`, `character_aliases`, `department_items` (user-added items, separate table), `breakdown_credits`.

## 2. Dead and misleading code (verified)

CLAUDE.md describes a "two-phase, resumable, job-queue" pipeline with aggregate character/location/story-arc jobs. That is **not what runs**.

| Item | Status |
|---|---|
| `services/analysis_queue_service.py`, `services/analysis_worker.py` | SQLite (`db/script_breakdown.db`), no live importer path for the worker; queue only reached by `analysis_routes.py` |
| `routes/analysis_routes.py` | routes use `<int:script_id>`; scripts are UUIDs, so they cannot match real scripts |
| `services/analysis_service.py`, `ai_scene_detector.py`, `script_service.py`, `scene_enhancer.py`, `gemini_service.analyze_script` (first 3 scenes only), `langextract_*` | no importers outside scripts/dead modules |
| `frontend AnalysisContext.jsx`, `AnalysisStatusBadge.jsx`, `ScriptLibrary` badge | call `/api/analysis/status`, `/analysis/start`, `/analysis/retry`, which do not exist in the live backend. The only code mentioning those paths is a test asserting they are gated |
| `ScriptUpload.jsx` "AI scene detection" button | calls `/scripts/:id/detect-scenes-ai`; no such route found |
| Aggregate jobs (characters, locations, story arc) | **do not exist**. Character/location views are derived from per-scene arrays |
| `backend/db/script_breakdown.db` and `backend/uploads/*.pdf` | **tracked in git**. These look like customer or test screenplays. Privacy/IP exposure; remove from the repo (and history if they are real client scripts) |

Roughly 3,500 lines (the queue, worker, legacy services) can be deleted with no behavior change. Confirm with the test suite first.

## 3. Problems, ranked by impact on speed and output quality

### A. Throughput (why analysis is slow)

1. **Fully serial, with a fixed 3 s sleep between scenes** (`process_bulk_analysis_job`). One scene = Gemini latency + ~8 DB round trips + 3 s sleep. *Estimate:* 120 scenes ≈ 15 to 25 minutes. The sleep alone is 6 minutes. This is the single biggest lever.
2. **Serial dependency on the previous scene's AI-written `description`** (prompt context). It is the only reason scenes cannot run in parallel today, and it is weak: it feeds the story-day guess only.
3. **Work runs inside the web process** (`threading.Thread(daemon=True)`, gunicorn 2 workers x 4 threads). A deploy or restart kills the job silently. A bulk job also competes with API traffic.
4. **Retry multiplication.** `generate_with_retry` already retries up to 3 times; the bulk loop retries the whole scene 3 more times (up to 9 Gemini calls per scene, with long backoffs). Non-rate-limit errors retry immediately with no delay.
5. **Per-scene overhead that should be per-job:** alias map re-queried for every scene, previous scene re-fetched, `_apply_location_alias` queries, progress UPDATE per scene.
6. **Story-day recalculation** issues one UPDATE per changed scene (`bulk_update_story_days` is a loop), and the single-scene path can trigger a full recalculation.
7. **Upload parses the PDF three times** (pdfplumber plain in the route, then plain + `layout=True` in the parser). `layout=True` is the expensive one. Everything is synchronous in one HTTP request under a 120 s gunicorn timeout, with no file size or page cap. *Estimate:* a 100+ page script risks the timeout. *Unchecked:* actual upload durations.
8. **Parser inner loops are quadratic:** `normalized_text.split("\n")` and a prefix sum are recomputed inside the per-scene loop; `_collect_scene_speakers` rescans all segments per scene.
9. **Frontend polls the whole scene list every 3 s** instead of a small job/status endpoint. The `job_id` returned by the server is never used by the UI.

### B. Correctness and output quality

1. **Scene text is truncated to 5,000 characters at ingest** (`scene_text[:5000]`), and the prompt then slices `[:8000]`, so the effective limit is 5,000. Long scenes silently lose props, wardrobe and characters from their second half.
2. **Scene length (eighths) is recomputed after analysis from the truncated text**, overwriting the value computed at upload from the full text. Scenes over about two pages are under-measured, and this feeds the stripboard and schedule. Line-count heuristic (55 lines per page) also counts blank lines and page-header artifacts.
3. **Two different text coordinate systems.** `scenes.text_start/text_end` index the *normalized layout text*, but `scripts.full_text` is plain extraction joined with `\n\n`. The analysis fallback (`full_text[text_start:text_end]`) and anything else using those offsets against `full_text` reads the wrong slice. *Unchecked:* how often the fallback fires.
4. **Free-text JSON from the model**, parsed after stripping code fences. No response schema; a malformed answer costs a retry. Model is the floating alias `gemini-flash-latest`, so output can change under you with no deploy. The code uses the `google.generativeai` SDK (Google's newer SDK is `google-genai`; check its current status before the rebuild).
5. **Re-analysis overwrites the scene's JSONB arrays wholesale.** Manual removals made via `remove-ai-item` live in those arrays, so they are lost when a scene is re-analyzed. Items users *added* live in `department_items` and survive. (Answers the open question in `docs/rebuild/06-ai-analysis.md`.)
6. **Stuck scenes.** A scene set to `analyzing` is never recovered if the process dies. The UI poll treats `analyzing` as unfinished forever, so the progress bar never completes. No lease, heartbeat or sweeper exists.
7. **Inconsistent status vocabulary:** `pending / analyzing / complete / error / failed`. Bulk picks `pending + error` but not `failed`; "retry failed" picks only `failed`. `scripts.analysis_status` is never maintained.
8. **Credit charged before any work** (`consume_breakdown` at request start). A job that fails entirely still consumed the script's one-time charge.
9. **Duplicate code:** `analyze_scene` and `analyze_scene_internal` are ~150 lines of near-identical logic, already diverging (story-day handling, error status).
10. **Ingest partial failure is silent:** scene batch inserts fall back to one-by-one and just print errors, so a script can end up with missing scenes and a 201 response. Storage upload failure is only logged, leaving `scripts.file_path` pointing at nothing. There is no transaction around script + pages + scenes.
11. **Three scene detectors** (grammar, `extraction_pipeline` regex, inline route regex) with different rules and different scene-number behavior (`str(idx+1)` vs the script's own numbering).
12. **Title-page metadata is regex-only** and unlabeled for confidence; wrong guesses (company, address) are stored as facts.

### C. Not measured yet (need DB access)

Scene counts per script, failed/stuck scene counts, real job durations, Gemini latency and token use per scene, how many scenes exceed 5,000 characters, grammar-vs-regex rate, upload p95. Queries are in section 9.

## 4. Target architecture (the floorplan for the new build)

Principles: one canonical text, deterministic work before AI, AI work as small idempotent tasks on a real queue, and the UI watching state instead of polling heavy payloads.

```
                ┌───────────────────────────────────────────────────────────────┐
 UPLOAD (sync)  │ 0. Receive: size/page/type checks, hash file, dedupe by hash │
  < 2 s         │    store original → create script row status='ingesting'     │
                │    enqueue ingest task, return script_id immediately         │
                └───────────────────────────────────────────────────────────────┘
                                  │
 INGEST (worker, seconds)         ▼
                ┌───────────────────────────────────────────────────────────────┐
                │ 1. Extract ONCE (single pass; per-page text + line positions) │
                │ 2. Canonical text model: one document, per-page line offsets, │
                │    every scene = (start_line, end_line, page_start, page_end) │
                │ 3. Parse: grammar-first, ONE regex fallback, FDX native       │
                │ 4. Deterministic enrich: speakers, hierarchy, transitions,    │
                │    eighths from real page fractions, content_hash per scene   │
                │ 5. Write script+pages+scenes in ONE transaction (RPC/SQL fn) │
                │    status='ready'; store full scene text (no truncation)      │
                └───────────────────────────────────────────────────────────────┘
                                  │ user (or auto) starts analysis
 ANALYZE (worker pool)            ▼
                ┌───────────────────────────────────────────────────────────────┐
                │ 6. Plan: scenes whose content_hash has no valid result        │
                │    → one task row each in `analysis_tasks` (status, lease,    │
                │    attempts, model, prompt_version, input_hash)               │
                │ 7. Script context (cheap, once): character list from grammar, │
                │    location list, alias maps → shared prompt prefix           │
                │    (use Gemini context caching if available)                  │
                │ 8. Extract: N parallel workers (start N=8, adapt to 429s),    │
                │    response schema (structured output), validate, write       │
                │    breakdown ITEMS with source='ai', run_id                   │
                │ 9. Synthesize (one pass over compact scene summaries):        │
                │    story days / timeline, character + location merge         │
                │    → replaces the previous-scene dependency                   │
                └───────────────────────────────────────────────────────────────┘
                                  │
 OBSERVE                          ▼
                ┌───────────────────────────────────────────────────────────────┐
                │ 10. GET /jobs/:id (counts only) or Supabase Realtime on       │
                │     analysis_tasks; UI shows live per-scene status            │
                │ 11. Sweeper: expired leases → requeue; failures retry with    │
                │     jittered backoff once, then 'failed' with a reason        │
                └───────────────────────────────────────────────────────────────┘
```

### Key design decisions

| Decision | Why | Replaces |
|---|---|---|
| Separate worker process (second Railway service, as the repo already runs two) pulling tasks from a Postgres table with `FOR UPDATE SKIP LOCKED` leases | Survives deploys, scales independently, no new infra. Vercel Queues/Workflow are alternatives but the backend is on Railway; a Postgres queue is the smallest step | daemon threads in gunicorn |
| Task per scene, parallel, idempotent by `input_hash` (scene content hash + prompt version + model) | 8 to 16x throughput; unchanged scenes after a revision or re-upload cost nothing | serial loop + 3 s sleep |
| One shared retry layer (the existing `generate_with_retry`) | Removes the 3 x 3 retry multiplication | double retry |
| Gemini structured output (response schema), pinned model id, `prompt_version` stored per result | Fewer unreadable responses, reproducible output, A/B-able prompts | free-text JSON, floating alias |
| Story days as a script-level pass over scene summaries, with the deterministic header cue (time of day, "LATER", "NEXT DAY") as input | Breaks the serial dependency, and sees the whole arc instead of one previous scene | per-scene previous-description context |
| Full scene text stored; eighths from page/line geometry computed once at ingest, never recomputed from truncated text | Fixes silent truncation and the stripboard length bug | `scene_text[:5000]`, recompute-after-AI |
| Breakdown results as rows with `source` (`ai` / `user`), `run_id`, `removed_by_user` flag | Re-analysis merges instead of overwriting; user edits are durable | JSONB arrays overwritten wholesale |
| Progress from task counts via one small endpoint (or Realtime) | Removes the 3 s full-payload poll; survives navigation and refresh | polling `getScenes` |
| Charge on first successful scene result, not at request time | A job that fails outright does not burn the credit | charge up front |
| Single detector contract: `Parser → ParsedScene`, FDX/grammar/regex behind it, with `parse_method` and a confidence flag | One place to fix scene numbering | three detectors |

### Throughput target (all *estimates*, to be validated by the baseline run)

| Stage | Today | Target |
|---|---|---|
| Upload to "scenes visible" (100 pages) | synchronous, 3 PDF passes, unmeasured | < 2 s to return; ingest a few seconds |
| Analyze 120 scenes | ~15 to 25 min | ~1.5 to 3 min at 8 to 16 concurrent |
| Re-analysis after a revision | all changed scenes, serial | only scenes whose hash changed, parallel |
| Progress UI | full scene list every 3 s | one tiny request, or push |

A realistic first 10x comes from three changes alone: parallelism, removing the sleep, and not retrying 9 times. Everything else is correctness and durability.

## 4a. Revised against measured data (2026-12-15)

Measured baseline (see `rebuild/06-ai-analysis.md` section 6a): avg script 56 scenes / 48 pages, max 184 / 124; successful jobs 4.4 to 6.6 s per scene (3 s of that is the fixed sleep, so Gemini plus DB is about 1.2 to 2.9 s); 33% of scenes came from the regex fallback; 54 scenes over 5,000 chars (max 52,924, likely merged scenes); 15 of 35 scripts never analyzed; revision re-analysis re-ran 48 scenes at 13.7 s each.

**Where the 10x comes from, in order of size**

1. Parallel workers (8 to start) and no sleep: a 184-scene script goes from about 1,040 s to about 70 to 100 s. Estimate, not measured: assumes Gemini quota allows 8 concurrent calls (unchecked, tier-dependent).
2. Hash-based skipping: a revision re-analyzes only changed scenes, and a re-upload of the same script costs nothing.
3. Fewer round trips per scene (about 8 now): load the script context once per job, one read and one write per scene.
4. Start analysis automatically after ingest, and stream results into the UI as each scene completes, so time to first result is seconds, not the job total.
5. Optional second lever after measuring: batch several scenes per Gemini call to cut call count.

**Where output quality comes from (data-backed)**

1. Fix boundaries first. Wrong scene splits make every downstream breakdown wrong. 33% regex fallback and a 52,924-char "scene" show the parser, not the AI, is the first quality limit.
2. Never truncate scene text. 54 scenes lost text today (details and rules in the 5,000-character subsection below).
3. Enforce a response schema and a pinned model; validate and retry once.
4. Each extracted item keeps a short evidence quote and a confidence flag, so users verify instead of re-reading. Low-confidence or failed scenes surface as "needs review".
5. User removals and additions persist across re-analysis (rows with `source`, not overwritten arrays).
6. Store `extras`, `animals`, `stunts`: they are in the reports but the AI output is currently discarded.

**The 5,000-character cut is a design constraint, not a detail (added 2026-12-17)**

Scene text is cut to 5,000 characters in two places that write it: `services/scene_records.py:33` (`'scene_text': scene_text[:5000]`) and the legacy path `routes/supabase_routes.py:1066`. The stored value is the only text the rest of the system sees. Consequences, each traced in code:

| Effect | Where | Result |
|---|---|---|
| AI never sees the tail of long scenes | `analyze_scene_internal` reads the stored `scene_text` (`R:3471`); the prompt's `[:8000]` (`R:3120`) is never reached | Props, wardrobe, cast and story-day cues after character 5,000 are not extracted. Measured: 54 scenes at or over the cut, 41 analyzed on truncated text |
| The full-text fallback does not repair it | `R:3473-3480` slices `scripts.full_text` by `text_start`/`text_end`, but only when stored text is empty or under 10 characters | A truncated scene is never re-read in full |
| Eighths are recomputed from truncated text | `R:3521-3523` overwrites the upload value, which was computed from full text (`scene_records.py:17`) | Stripboard length for long scenes drifts down (measured: smaller than first claimed, long scenes avg 24.7 eighths, none below 16) |
| Revision diff is blind past the cut | `revision_service.py:89,130` compare `scene_text` of old and new | An edit after character 5,000 reads as "unchanged", so it is not flagged and not re-analyzed. This follows from reading the comparison, I have not seen it happen in data |
| Any hash or dedupe keyed on `scene_text` is wrong | Proposed in section 4 | Two different long scenes with the same first 5,000 characters would hash equal |

Design rules for the new build:

1. Store the full scene text. Postgres `text` has no practical limit, so there is no storage reason for the cut. Rows already carry `text_start`/`text_end`, so the offsets and the text must agree.
2. Treat any scene over a size threshold (start at 15,000 characters, tune from data) as a parser warning, not a normal scene. The 52,924-character case is a missed heading, and cutting it hid that. Surface it as "needs review: possible merged scene".
3. If a scene is still too long for one Gemini call after the parser is fixed, split it into overlapping chunks inside the worker and merge the results. Never drop the tail.
4. Compute eighths once at ingest from page and line geometry. Nothing downstream recomputes it.
5. Hash the full text, and keep the hash separate from the display text.
6. Open check: whether the UI or reports read `scene_text` for display, and so would change when the cut goes (not verified).

**Build order, each step shippable and measurable on the same 23-job baseline:** parser and canonical text, then worker and task table, then schema and evidence, then streaming UI and auto-start, then batching if call count is still the limit.

**To verify before building:** Gemini rate limits for your key, and the current structured-output and context-caching options in the Google SDK (check docs at build time, not from memory).

## 5. Suggested build order

1. **Baseline first (1 day).** Run the section 9 queries and time a real upload and bulk run. Without this, "10x" has no denominator.
2. **Canonical text + ingest** (single extraction, one coordinate system, full scene text, deterministic eighths, transactional write, size/page limits). Fixes B1, B2, B3, B10 and removes A7, A8.
3. **Task table + worker + parallel extraction + schema'd output** (A1 to A6, B4, B6, B7). Biggest visible win.
4. **Story-day synthesis pass** and the result merge (B5).
5. **Progress endpoint and UI swap**; delete `AnalysisContext` and the dead routes (A9, section 2).
6. **Revision re-analysis on content hash**, credit-on-success.
7. **Delete dead code, remove tracked PDFs/db from git.**

## 6. Open questions for you

- Should analysis auto-start after upload for entitled users, or stay a manual click? (Auto-start hides most of the wait.)
- Are the PDFs in `backend/uploads` and `script_breakdown.db` real client material? If yes they need purging from history.
- Is pay-per-breakdown refunded or retried on a fully failed run today? (Currently the credit is already spent.)
- Typical and maximum script length you need to support (pages and scenes)? Drives concurrency, limits and Gemini cost.
- Do you want the user's manual edits (removed AI items) to survive re-analysis? The design above assumes yes.

## 7. What not to carry over

The queue/worker SQLite stack, `analysis_routes`, `AnalysisContext`, `scene_candidates` as a write-only mirror (keep it only if it is used for A/B parser testing; nothing reads it), the first-3-scenes `gemini_service`, and the second and third scene detectors.

## 8. Test coverage worth keeping

Backend tests exist for the parser (`test_screenplay_parser`, `test_fdx_parser`), single-scene and bulk error states (`test_analyze_scene_*`, `test_bulk_failed_state`, `test_retry_failed_endpoint`), Gemini retry (`test_gemini_client`), entity resolution and story-day completion. These are the regression net for the rebuild. There is no end-to-end or performance test of upload-to-breakdown.

## 9. Baseline queries to run once the Supabase connector is on the right account

```sql
select analysis_status, count(*) from scenes group by 1;
select count(*) stuck_analyzing from scenes where analysis_status = 'analyzing';
select count(*) truncated from scenes where length(scene_text) >= 5000;
select round(avg(c)) avg_scenes, max(c) max_scenes from (select count(*) c from scenes group by script_id) x;
select status, job_type, count(*),
       round(avg(extract(epoch from completed_at - started_at))) avg_s,
       max(extract(epoch from completed_at - started_at))::int max_s
from analysis_jobs group by 1, 2;
select parse_method, count(*) from scenes group by 1;
select analysis_error_category, count(*) from scenes where analysis_status = 'failed' group by 1;
```
