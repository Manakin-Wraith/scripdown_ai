# SlateOne app map (2026-12-14)

Made for the rebuild. Sources: the repo on `main`, plus the live Supabase project `twzfaizeyqwevmhjyicz` (schema and row counts only).

## Fix before any rebuild: the public key can read private data

The anon key ships inside the frontend bundle, so anyone can use it. Confirmed with count-only requests (no row contents read):

| Readable without logging in | Rows |
|---|---|
| `scripts`, including `full_text` | 36 of 36 |
| `script_pages` / `scenes` text | 1,723 / 1,955 |
| `profiles.email` | 22 |
| `profiles.subscription_payfast_token` (recurring billing token) | 1 |
| `early_access_users.email` | 46 |
| `reports.share_token` | 1 |
| also `scene_candidates`, `analysis_jobs`, `reports`, `department_items`, `department_notes` | |

Not tested: whether the same key can write or delete. Not inspected: the RLS policies themselves (needs SQL access).

`GET /api/scripts/<id>/stripboard/pdf` also has no auth check, and the other routes in `script_routes.py` have none either.

## System

```
Browser (React 18 + Vite, Vercel: app.slateone.studio)
   │  auth, profiles, avatars ───────────────► Supabase (Postgres, Auth, Storage)
   │  everything else, /api/* + Supabase JWT ─► Flask (Railway, Docker, gunicorn)
   │                                              │ service-role key ► Supabase
   │                                              ├ Gemini (analysis)
   │                                              ├ Resend (email)  ◄ webhooks
   │                                              ├ PayFast         ◄ ITN
   │                                              └ WeasyPrint (PDFs)
```

## Size

| Part | Lines |
|---|---|
| Frontend JS/JSX | 40,900 |
| Frontend CSS | 34,300 |
| Backend routes | 13,600 |
| Backend services | 20,100 |
| Backend one-off scripts | 8,800 |
| Backend tests | 17,700 |
| API route decorators | 277 |
| Live tables and views | 74 |

## Features by domain

| Domain | Frontend | Backend | Tables (live rows) |
|---|---|---|---|
| Accounts | LoginPage, Profile, AuthContext | `auth_routes`, `middleware/auth` | profiles 22, departments 21 |
| Script upload and parse | ScriptUpload, ScriptLibrary | `supabase_routes` upload, `screenplay_parser`, `extraction_pipeline`, `fdx_parser` | scripts 36, script_pages 1723, scene_candidates 1272 |
| Scenes and breakdown | SceneViewer, SceneDetail, BreakdownDrawer, SceneManager | `supabase_routes`, `gemini_service`, `scene_enhancer` | scenes 1955 (64 columns), analysis_jobs 23, department_items 2 |
| Revisions | RevisionImportWizard | `revision_service` | script_versions 2, scene_history 180 |
| Characters, locations, story days | Cast, LocationManager, StoryDayContext | `entity_resolver`, `location_resolver`, `story_day_service` | character_aliases 6, location_aliases 2, timeline_segments 0 |
| Cast | CastPage, CastingDetailPanel | `casting_routes` | casting 10, casting_groups 0, casting_unavailability 0 |
| Schedule and board | ShootingSchedulePage, ZoomableStripboard, Stripboard | `schedule_routes`, RPC `save_schedule_layout` | shooting_schedules 6, shooting_days 21, shooting_day_scenes 145 |
| Productions | ProductionsList/Detail and tabs | `production_routes` | productions 1, units 1, production_crew 22, production_members 2 |
| Directories | Contacts, Locations pages | `contact_routes`, `location_routes` | contacts 26, locations 2 |
| Call sheets and sides | CallSheetEditor, SidesButton | `call_sheet_*`, `sides_*` | call_sheets 3, shooting_day_sides 5 |
| Reports | ReportStudio, SharedReportView | `report_service` (2,900 lines) | reports 34, report_templates 7, presets 8 |
| Billing | BillingPage, SubscriptionGate | `payfast_*`, `entitlement_service`, RPC `payfast_claim_and_grant` | payfast_transactions 6, breakdown_credits 4, account_seats 0 |
| Team and notifications | TeamDrawer, InviteModal, NotificationBell | `invite_routes` | script_members 0, script_invites 0, notifications 0 |
| Series | Series, Season pages | `series_routes` | series 1, seasons 1 |
| Admin and marketing | `pages/Admin/*`, campaigns | `admin_routes`, `email_campaign_routes`, `analytics_service` | email_campaigns 2, email_tracking 42, early_access_users 46 |

## Frontend

- Entry: `App.jsx`; providers Auth, Toast, ConfirmDialog, Analysis, Script, StoryDay. Pages are lazy loaded.
- Top level: `/scripts` (landing), `/productions`, `/contacts`, `/locations`, `/series`, `/billing`, `/profile`, `/admin/*`, `/shared/:token`.
- Two navigation models: script tools hang off `/scripts/:scriptId/*`, production tools off `/productions/:id/:tab`.
- One API client, `services/apiService.js` (3,254 lines).
- `lib/supabase.js` also has direct table helpers (threads, activity log, department items) that bypass the backend.
- Appears unused (nothing imports it): PaymentSuccessPage, LocationList, LocationDashboard, CharacterList, CharacterDashboard, FilteredSceneList, SceneCard, AnalyzePrompt, AnalysisStatusBadge, AnalysisStepper, EmotionalArcChart, PersonalEmailModal, DepartmentNotesSection. Commented out of routes: SettingsPage, DepartmentWorkspace, ScriptEditorPage, ShootingScriptPreview, CharacterProfile.

## Backend

- `app.py` registers 21 blueprints. `supabase_routes.py` (5,646 lines) holds scripts, upload, scenes, analysis, items, notes, versions, characters and locations.
- Analysis runs in in-process threads started from `supabase_routes.py` (`process_bulk_analysis_job`, `analyze_scene_internal`). A restart or deploy loses running work.
- Legacy SQLite code is still registered or imported: `script_routes`, `db/db_connection`, `analysis_service`, `analysis_queue_service`, `analysis_worker`, and `analysis_routes` (integer script ids, while live ids are UUIDs).
- Deploy: root `Dockerfile` (Python 3.11, 2 sync workers, 300 s timeout). `backend/Procfile` is not used by it, and CLAUDE.md says Python 3.13.

## Database

- **In use:** the tables in the domain map above.
- **No app code names them:** beta_payment_attempts, early_access_users (one-off scripts only), email_logs, extraction_visualizations, feedback_stats, feedback_submissions, payment_leads, report_shares, script_annotations, shared_item_tasks, shared_items, subscription_payment_summary, user_feedback_summary. Database functions or triggers may still use some.
- **Empty, from features never used:** threads, thread_messages, thread_participants, activity_log, user_departments, waitlist, extraction_metadata, character_analysis, subscription_payments.
- **Storage buckets:** `scripts` (private), `avatars` (public), `feedback-screenshots` (public).
- **Schema history:** `backend/db/migrations/` 001 to 065, applied by hand, with duplicate numbers. Several live tables have no code left, so the migrations are not a reliable picture of the database. `schema.sql` and `schema_sqlite.sql` are old.

## What this means for a rebuild

- **Real data is small.** 22 accounts, 36 scripts, 1 production. Migrating or re-importing is cheap now.
- **The valuable logic** is screenplay and FDX parsing, revision diffing, sides page location, report and call sheet rendering, PayFast handling, and permissions. Most of it has tests.
- **The main debts** are the open database access, the legacy SQLite layer, two very large files (`supabase_routes.py`, `apiService.js`), character, cast and location data split per script as text, in-process background jobs, and unused tables and components.
