# ScripDown AI status

Living progress doc. Update it at the end of each work session: Current state, Next steps, the Backlog board and a dated Changelog line. Full detail for every backlog entry lives in `docs/BACKLOG.md` (the long-form file this was split from on 2026-11-18).

## Current state (2026-12-26)

- **The 5,000-character scene cut is gone (PRs #16 and #17, deployed by push to `main`, not checked on a real upload).** New uploads keep full scene text and the AI sees all of it; scenes over 100k chars fail with a split-it message. 55 existing scenes are still truncated until the backfill. Import and analysis audit and 10x floorplan are in `docs/`. Backend tests: 1270 pass, 1 skipped.
- **Parked after the client feedback check; the location and set fix is live (PR #14, 5bf34d5).** The one-liner and shooting schedule keep the set name (not yet checked on a real report). The other client items are recorded in `docs/BACKLOG.md` and not started. Backend tests: 1266 pass, 1 skipped.
- **Sides are live and working in the app (reported 2026-12-02).** Merged in PRs #10 (e9ee2e6), #11 (page lookup fix) and #12 (strike-out). From a shoot day you download the day's script pages cut from the current revision PDF, in schedule order, with a footer stamp and scenes not on that day struck out; sides go out of date when a revision changes the day's scenes. Open: the schedule day column header is cramped (see Next steps); the changed-pages and out-of-date flows were not exercised against a real revision change. Backend tests: 1254 pass, 1 skipped.
- **Call sheet fixes are live (73b9df7), not yet clicked through in a browser.** Locations, cast and crew can't be added twice, the editor stays put after edits, the production Call Sheet tab lists every shoot day with its status, and the schedule's Generate menu is readable. Backend tests: 1120 pass, 1 skipped.
- **Client testing is under way; the 2026-11-30 fixes are live (e639073).** Schedule Save, report access, production pickers, PDF download and omitted scenes, all described below. Backend tests: 1111 pass, 1 skipped.
- **Schedule stripboard saves with a Save button.** Migration 064 applied. Clicked through against a stand-in backend only; no real save has reached the database yet.
- **Reports work for production members, and generation is confirmed live.** Download now saves a PDF (button not yet clicked in a browser). Omitted scenes are left out of new reports; reports saved before the fix keep them until regenerated.
- **Linking locations to a production works.** A first location was linked in production on 2026-11-30. The same fix covers the first crew contact.
- **Revision import works in production.** ebc582a, migration 063; confirmed by a real revision import.
- **Page-load fixes are live.** Frontend Lighthouse (mobile, login page): score 84 to 99, LCP 4.5 s to 2.0 s. The backend half is deployed, since later builds from `main` are running; logged-in pages and API response times are still not measured.
- **Checkout is live.** PayFast live credentials are set and outbound checkout is verified (2026-08-27). The inbound payment notification (ITN) has not been exercised on a real transaction yet. Renewals and cancellations are handled by hand while volume is low.
- **Production-first navigation, Phase 1, is on `main` and live on Vercel (2026-11-10).** Production tabs are URLs, the top bar is Productions, Scripts, Contacts and Locations, and the production Overview is a dashboard. Verified by tests and build only; never clicked through in a browser.
- **Cast tab now lives inside the production page (2026-11-10).** Cast is still stored per script, so the same actor on two scripts is two unrelated rows. Also verified by tests and build only.
- **Character rename shipped (2026-11-11).** Known gaps: no Rename in the Characters view, writes are not atomic, and merge may not repoint existing aliases.
- **Production data model is in place:** productions, crew and contacts, members with permissions, locations, call sheets with per-production templates, and production-level script access (all shipped Aug to Sept 2026).
- **Deploy:** frontend on Vercel, backend on Railway, both from `main`. Two Railway services deploy from this repo.

## Next steps

1. **Escape text in report HTML and CSV:** scene text from uploaded scripts is printed unescaped, and PDF generation does not restrict what it fetches.
2. **Client feedback, daily workflow:** save-and-add-another for crew, and get manually added cast into the schedule, day-out-of-days and cast list.
3. **Ask the client what "stripboard" means** (the Stripboard tab, the Board or the one-liner report) before removing anything.
4. **Test the recent fixes on real data:** set names on a one-liner and shooting schedule; the call sheet list; adding a location, crew and cast on Video Village Day 2; the Generate menu; one schedule Save then reload; the two-tab "schedule changed" message; Download on a report; regenerate the Video Village breakdown and shooting schedule (48 scenes, no repeated numbers).
5. **Check the team member's plan:** one profile shows an active team plan that expired on 2026-11-25. The app does not enforce `subscription_expires_at`.
6. **Make the schedule board load faster:** `get_shooting_days` queries once per day.
7. **Click through navigation Phase 1 and the production Cast tab in a real browser.** Neither was ever run by hand.
8. **Finish slow page loads:** measure `/api/scripts/:id/scenes`, then Supabase advisors and indexes, `select('*')` trimming, caching headers, polling backoff. Remove `CORS_EXTRA_ORIGINS` from Railway.
9. **Navigation Phase 2 (~3 to 5 days, frontend):** production shell with a Prep / Plan / Output / Admin sidebar, a production switcher, nested routes, one place for team management.

## Backlog board

Read by the Bridge board. Four columns, one line per item. The long-form entry for each is in `docs/BACKLOG.md`.

### Now

- **Escape text in report HTML and CSV** — scene text is printed unescaped, and CSV cells can start a formula; found in security review of PR 14
- **Manual cast reaches scheduling** — missing from schedule, day-out-of-days and cast list; client feedback
- **Crew save and add another** — the window closes after each save; client feedback
- **Test recent fixes on real data** — call sheet list and adds, Generate menu, schedule Save, two-tab message, PDF download, regenerated reports, set names on the one-liner and shooting schedule
- **Expired plan still active** — check the profile; decide whether to enforce `subscription_expires_at`
- **Schedule board load speed** — `get_shooting_days` queries once per day
- **Revision import gaps** — viewer PDF and `scripts.full_text` stay on the old draft; edits past 5000 characters in one scene go undetected
- **Remove `CORS_EXTRA_ORIGINS`** — preview testing is done; also revoke any preview share link
- **Page-load follow-ups** — Supabase advisors and indexes, `select('*')` trimming, `/api` caching headers, polling backoff
- **Browser click-through of nav Phase 1 and the production Cast tab** (by 2026-11-20) — never verified by hand
- **Navigation Phase 2** (2026-11-23 to 2026-12-01) — production shell, sidebar, switcher, nested routes
- **Character rename follow-ups** — merge alias repoint, atomic writes, rename in Characters view
- **First real PayFast payment check** — confirm the inbound ITN row goes `complete` and the grant lands

### Next
- **Import and analysis rebuild** — floorplan in `docs/ARCH_Import_and_Analysis_Floorplan.md`; baselines measured; start with the parser (33% regex fallback, merged scenes) or the analysis worker
- **Backfill truncated scene text** — 55 scenes at exactly 5,000 chars; 29 recoverable from `scripts.full_text` via `text_start`/`text_end`, 26 need their offsets checked; analysis of those scenes is stale until re-run

- **Hide removed scenes toggle** — client feedback
- **Call sheet redesign and logo upload** — compact header, printed layout; client feedback
- **Report PDF redesign** — client finds it too clinical
- **Scene count per cast member on a shoot day** — call times need planned scene times, which do not exist; client feedback
- **Keyboard shortcuts for data entry** — client feedback
- **Production and script switching** — return to where you were; fold into Navigation Phase 2; client feedback
- **Remove the stripboard** — confirm which view the client means first
- **Sides follow-ups** — no size cap on revision PDF upload; FDX-revised scripts have no stored PDF so sides refuse; no highlighting of the day's scenes on shared pages
- **Sides for multi-script days and per-actor sides** — one script per shoot day today; per-actor sides not built
- **Call sheet follow-ups** — day button on the schedule is hidden until hover
- **Schedule save follow-ups** — plain error messages, lock order, warn early about a stale restored draft
- **PDF page breaks** — a scene's header row can be split from its details
- **Second Railway service** — confirm whether both are needed
- **Call sheets, next slice** — multi-script shoot days, extras from `casting_groups`, live preview in the template builder, CSV template import (brainstorm paused 2026-09-23)
- **Auto AI scheduling, first pass** — cast availability is now a real constraint; brainstorm
- **Cast and Casting closeout** — DOOD conflict overlay (Task 13), icon consistency
- **Role-aware edit controls on script pages** — viewers still see write controls that return 403
- **CI gates** — make `backend-tests` required, add a frontend `npm run build` gate
- **Breakdown element CRUD** — drill-down editing, extras first
- **Separate Location from Sets** — production element versus creative element
- **Merged cast list across scripts** — shared actor identity within a production

### Later
- **Input length limits on scene fields** — `scene_text`, `setting`, `description` in manual create/update/split/merge, Flask `MAX_CONTENT_LENGTH`, per-user re-analysis rate limit; from security review of PR #16 (the Gemini prompt itself is already capped)

- **Series page redesign and Series Phase 2** — finish or drop `worktree-series-accordion`
- **Report version control** — and a CSV export that matches industry format
- **Script re-upload change highlight** — partially built
- **Department workspaces** — and user workspace with department-specific access
- **Production budget** — not scoped, no dependencies
- **Crew detail for scheduling, call sheets and sides** — crew detail not built
- **Productions page as the owner's workspace** — brainstorm
- **UI passes** — production pages, Crew tab, Members tab (incl. the owner-missing-seat message), Locations tab, app-wide alignment
- **Settings theme toggle does nothing** — remove it or build a light theme
- **FAQ page** — and fix `landing-faq.md`, which still describes the old $49/month model
- **FDX Tagger ingestion** — blocked on a sample file; revision-import FDX path too
- **Daily Production Reporting** — spec complete, not started; waits on schedule and call sheet maturity
- **Narrative Intelligence Dashboard** — spec from 2026-02-24; reassess whether it fits the direction
- **Production analytics, offline mode, wrap reports** — downstream of DPR, no spec
- **Navigation Phase 3** — production-wide schedule and reports (needs backend)

### Deferred

- **Renewal automation** — deferred until scale (2026-08-27)
- **Failed-renewal downgrade** — blocked on renewal automation
- **Teams to Solo downgrade** — deferred until scale
- **Live PayFast ITN verification** — opportunistic, with the first real transaction

### Shipped
- **Full scene text, no 5,000-char cut** (shipped 2026-12-26) — PR #16 (3a02561) and prompt-size cap PR #17 (57b8e2a)
- **Location and set in reports** (shipped 2026-12-14) — one-liner and shooting schedule, PDF and CSV
- **Schedule day header two-row layout** (shipped 2026-12-03) — PR #13, "Day N" no longer wraps

- **Sides: printable script pages per shoot day** (shipped 2026-12-02) — PRs #10, #11, #12; page lookup from the PDF and strike-out of other scenes added after the first real download; changed-pages reprint and the out-of-date badge still to exercise on a real revision
- **Cast and crew re-add on call sheets** (shipped 2026-12-01) — 73b9df7
- **Call sheet location re-add and editor reload** (shipped 2026-11-30) — ff5b451
- **Call sheet list on the production tab** (shipped 2026-11-30) — 16b41b5
- **Generate menu contrast** (shipped 2026-11-30) — 16b41b5
- **Stripboard Save button** (shipped 2026-11-30) — migration 064, 573e2ee
- **Reports for production members** (shipped 2026-11-30) — 6295a21
- **First location or crew link** (shipped 2026-11-30) — 05dc427
- **Report PDF download and layout** (shipped 2026-11-30) — a7a7b7d
- **Omitted scenes out of reports** (shipped 2026-11-30) — e639073
- **Revision import fix** (shipped 2026-11-30) — ebc582a, migration 063; confirmed with a real revision
- **Slow page loads, frontend** (shipped 2026-11-19) — code splitting, scoped `get_scenes`, compression merged as a4eca72; Lighthouse 84 to 99, LCP 4.5 s to 2.0 s; production serves the split bundle

## Changelog

- **2026-12-26 (scene text cut removed):** scene text was cut to 5,000 chars at ingest, so the AI never saw the tail of long scenes and revision diffs ignored edits past the cut. Full text is now stored and analyzed (PR #16, 3a02561), with a 100k scene / 120k prompt cap that fails the scene with a "split it" message (PR #17, 57b8e2a). `tests/test_scene_text_not_truncated.py`; 1270 pass, 1 skipped. Deployed by push to `main`, not checked on a real upload. Existing scenes are not backfilled: 55 scenes in 23 scripts are still stored at 5,000 chars (29 recoverable from `scripts.full_text`).
- **2026-12-15 (import and analysis audit):** audit of upload, parsing and AI breakdown, with read-only queries on the live database. Floorplan and 10x plan in `docs/ARCH_Import_and_Analysis_Floorplan.md`; current-behavior reference with file:line citations in `docs/rebuild/06-ai-analysis.md`. Measured: 33% of scenes came from the regex fallback, analysis runs 4.4 to 6.6 s per scene (3 s is a fixed sleep), 15 of 35 scripts never analyzed. Docs only.
- **2026-12-14 (parked):** recorded the 11 client feedback items and what the code shows for each in `docs/BACKLOG.md`; fix from PR #14 merged and deployed.
- **2026-12-14 (location and set fix):** one-liner and shooting schedule printed the base place and dropped the set; all four outputs (PDF and CSV) now print the scene's setting. `tests/test_report_set_names.py`; 1266 pass, 1 skipped. Merged and deployed (PR #14, 5bf34d5); not yet checked on a real report.
- **2026-12-14 (client feedback check):** Checked the 11-item client feedback backlog against the code (read only, nothing clicked in a browser). Confirmed: one-liner and shooting schedule reports print the base location without the set, while the schedule and call sheet show both; manually added cast reaches breakdown reports and CSV but not the schedule, day-out-of-days or cast list; no save-and-add-another for crew, no hide-removed-scenes toggle, no logo upload, no per-day scene count per cast member.
- **2026-12-02 (sides):** merged and deployed (PR #10, e9ee2e6; migration 065 applied): `sides_pages.py`, `sides_service.py`, `sides_routes.py` (per-day status, production-wide status, PDF with `changed_only`), table `shooting_day_sides` and view `latest_shooting_day_sides`. Revision import now stores the revised PDF at `{script_id}/revisions/v{n}-{uuid}.pdf` and the viewer serves it; earlier revisions have no PDF, so sides refuse (409) until re-imported. Staleness fires on scene-level change only. Sides button and menu on the Call Sheet tab and schedule day. Spec `docs/superpowers/specs/2026-12-02-sides-design.md`; detail in BACKLOG.
- **2026-12-02 (sides page fix):** the first real download showed sides cut the wrong pages, because `scenes.page_start/page_end` are parser estimates, not PDF pages. Pages are now found by scanning the stored PDF for each scene's printed number and heading (`sides_locator.py`); scenes not found are reported and left out. Verified on Video Village Day 2 against the real database and PDF (no issue row written). Branch `fix/sides-locate-pages`.
- **2026-12-02 (sides strike-out):** sides now strike out scenes that are not on the day (grey wash, X, "NOT THIS DAY" label) on shared pages, using per-scene page regions from `sides_locator.py`. Verified on Video Village Day 2 against the real database and PDF (rendered and viewed; no issue row written). Branch `feat/sides-strike-out`.
- **2026-12-02 (sides in use):** sides confirmed working in the app. Layout note: the schedule day column header is cramped ("Day 1" wraps, date, count and Sides button share one row); logged as a Now item, no code change yet.
- **2026-12-01 (call sheet cast and crew):** duplicate adds hidden in the dropdowns and refused with 409, as for locations.
- **2026-11-30 (call sheet list):** new GET `/api/productions/:id/call-sheets` and a list above the template editor. No migration. Also fixed the unreadable Generate menu.
- **2026-11-30 (call sheet locations):** picker hides added locations and says where to link new ones; duplicate add returns 409 instead of 500; edits no longer remount the editor.

- **2026-11-30 (omitted scenes):** The omitted filter only ran when a report had filters. It now always runs, including filter choices and preview counts.
- **2026-11-30 (report PDF):** Download called the print view; it now fetches `/pdf`. WeasyPrint ignores flex `gap` and shrank the breakdown labels, so those styles use margins and table cells.
- **2026-11-30 (production pickers):** `list_locations` and `list_contacts` filtered `id` by a placeholder `"-"` when nothing was attached, so Postgres rejected the query. The filter is now skipped.
- **2026-11-30 (report access):** `utils/report_access.py` only allowed the owner or a `script_members` row. It now uses `get_script_role`. Segment writes require member. Found for two production members on Video Village.
- **2026-11-30 (stripboard save):** Each drag saved on its own and the first slow reload overwrote later moves. Added a Save/Discard bar, `PUT /api/schedules/:id/layout` and the `save_schedule_layout` function (migration 064). Migration applied, merged and pushed.
- **2026-11-30 (revision import):** Fixed `PGRST204` on import. Live `script_versions` lacked columns (migration 063), the code wrote nonexistent `scenes` columns and diffed an empty field, and matching by position-based scene numbers would have shifted breakdowns. Migration applied, deployed as ebc582a and confirmed working with a real revision.
- **2026-11-19 (page-load merge and deploy):** Merged `perf/page-load-audit` to `main` (a4eca72) and pushed. Vercel auto-deployed production; the live bundle matches the one Lighthouse measured. Railway: `/health` 200 throughout, CORS fine, but the new image was not confirmed running (see Next steps 1).
- **2026-11-19 (CORS extra origins):** `CORS_EXTRA_ORIGINS` env var (comma-separated exact origins) so a Vercel preview can call the API. Exact match only, not a pattern: a `*.vercel.app` regex could be matched by another Vercel account. Remove the Railway variable when not testing a preview.
- **2026-11-19 (page-load audit fixes):** lazy-loaded all routes except login and layout, vendor chunks for react and supabase, `get_scenes` schedule query scoped to the script (was reading every script's rows), Flask-Compress, gunicorn gthread x4 in Dockerfile and Procfile, polling skips hidden tabs and fetches in parallel, supabase preconnect, `profile_pic.png` 3 MB to 107 kB (kept, a live email links to it).
- **2026-11-11 (character rename):** Rename a character from the Cast drawer. Spec `docs/superpowers/specs/2026-11-11-character-rename-design.md`. Follow-ups are in the Now column.
- **2026-11-10 (cast tab in the production page):** New production Cast tab at `/productions/:id/cast` and `/productions/:id/cast/:scriptId`; the script-level Cast tab is hidden for scripts in a production. Merged to `main`.
- **2026-11-10 (navigation Phase 1):** Production-first navigation shipped and live on Vercel: breadcrumb, production tabs as URLs, new top bar, production dashboard, `scene_count` fields on `GET /api/productions/:id`. Gotcha: `scripts.analysis_status` is not maintained, so derive progress from scenes.
- **2026-09-23 (production script access):** Membership grants access to every script in a production through a per-member `script_access` level. Migration 056 applied. Series and season delete shipped the same day. Mapbox tokens set the same day as step 3.
- **2026-09-22 (call sheet customization):** Per-production templates, section order and visibility, custom columns, department calls, boilerplate blocks. Migration 055.
- **2026-09-21 (call sheets v1):** Functional call sheets with PDF render, wired into the shooting-schedule kanban. Migration 054. Sides not built.
- **2026-09-03 (locations and directory redesign):** Account-level locations directory with Mapbox geocoding (migration 053). Contacts and Locations rebuilt as centred split-pane pages.
- **2026-09-02 (production members):** Role and capability layer with invites (migration 052).
- **2026-08-31 (production spine and crew):** Production entity, crew and contacts directory (migrations 050, 051).
- **2026-08-29 (cast tab v2):** Multi-photo gallery, cast tiers, extras as groups, in-app conflict resolution.
- **2026-08-28 (cast and casting v1):** Cast contacts, headshots, availability, schedule conflict detection.
- **2026-08-27 (checkout live):** PayFast live credentials verified outbound. Pricing change dropped; current prices kept.
