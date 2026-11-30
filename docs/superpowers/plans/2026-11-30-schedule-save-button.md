# Stripboard Save Button Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Scene moves and reorders on the stripboard stay local until the user presses Save, which writes them in one all-or-nothing request.

**Architecture:** The page holds a draft (`{base, layout}` of day-scene row ids) laid over the server's days. Save sends it to one Flask route that calls a Postgres function, which rejects stale bases and applies the layout in one transaction.

**Tech Stack:** React 18 (JSX), `@dnd-kit`, Flask + supabase-py, Postgres plpgsql, `node --test`, pytest.

**Spec:** `docs/superpowers/specs/2026-11-30-schedule-save-button-design.md`

## Global Constraints

- Branch `fix/schedule-save-button` off `main`. `docs/STATUS.md` already has uncommitted edits: look at them first and do not fold them into code commits unknowingly.
- Layout ids are `shooting_day_scenes.id`, never scene ids.
- Only moving and reordering are batched. Add day, delete day, remove scene, shoot date and conflict actions stay instant.
- Copy: bar text `Unsaved changes`, buttons `Discard` and `Save`; disabled-control tooltip `Save or discard your changes first`.
- `save_schedule_layout` is executable by `service_role` only.
- No new dependencies. Frontend gate: `node --test` + `npm run build` (lint is broken repo-wide). Backend gate: `pytest tests/`.
- Rollout: migration, then backend, then frontend. Applying the migration and pushing/deploying need the user's go-ahead.

## Review Focus

- Same scene on two days, dragged together: refused with a message, never a failed save. (Task 3)
- A day added or deleted by someone else while a draft is open: new day shows; deleted day makes Save return a conflict, and no card disappears silently. (Tasks 1, 3)
- Moves made while a Save is in flight: dragging is locked until it returns. (Task 4)
- Existing duplicate `sort_order` values left by the old race: must not cause a permanent false conflict. (Tasks 1, 2)
- A viewer-role user drags and saves: sees the permission error and keeps the Discard button. (Task 4)

---

### Task 1: Database function

**Files:**
- Create: `backend/db/migrations/064_save_schedule_layout.sql`
- Create: `backend/db/migrations/064_save_schedule_layout_check.sql` (verification, ends in `ROLLBACK`)

**Interfaces:**
- Produces: `save_schedule_layout(p_schedule_id uuid, p_base jsonb, p_layout jsonb) returns text`, one of `'ok'`, `'conflict'`, `'invalid'`. Both jsonb values are `{"<day_id>": ["<row_id>", ...]}`.

- [ ] **Step 1: Write the migration**

```sql
CREATE OR REPLACE FUNCTION save_schedule_layout(p_schedule_id uuid, p_base jsonb, p_layout jsonb)
RETURNS text LANGUAGE plpgsql SET search_path = public AS $$
DECLARE
    v_rows jsonb;
BEGIN
    PERFORM 1 FROM shooting_days WHERE schedule_id = p_schedule_id FOR UPDATE;
    PERFORM 1 FROM shooting_day_scenes s JOIN shooting_days d ON d.id = s.shooting_day_id
      WHERE d.schedule_id = p_schedule_id FOR UPDATE OF s;

    -- Stale base: a day in it is gone, or any day's ordered rows differ.
    IF EXISTS (SELECT 1 FROM jsonb_object_keys(p_base || p_layout) k
               WHERE NOT EXISTS (SELECT 1 FROM shooting_days d
                                 WHERE d.id = k::uuid AND d.schedule_id = p_schedule_id))
    THEN RETURN 'conflict'; END IF;

    IF EXISTS (
        SELECT 1 FROM shooting_days d
        WHERE d.schedule_id = p_schedule_id
          AND COALESCE(p_base -> d.id::text, '[]'::jsonb) IS DISTINCT FROM COALESCE(
              (SELECT jsonb_agg(s.id::text ORDER BY s.sort_order, s.id)
                 FROM shooting_day_scenes s WHERE s.shooting_day_id = d.id), '[]'::jsonb)
    ) THEN RETURN 'conflict'; END IF;

    -- The layout must be a permutation of the rows on the days it names.
    IF (SELECT COALESCE(array_agg(v ORDER BY v), '{}')
          FROM jsonb_each(p_layout) e, jsonb_array_elements_text(e.value) v)
       IS DISTINCT FROM
       (SELECT COALESCE(array_agg(s.id::text ORDER BY s.id::text), '{}')
          FROM shooting_day_scenes s WHERE p_layout ? s.shooting_day_id::text)
    THEN RETURN 'invalid'; END IF;

    -- Delete and reinsert so UNIQUE (shooting_day_id, scene_id) cannot trip mid-swap.
    SELECT jsonb_agg(to_jsonb(s) || jsonb_build_object(
               'shooting_day_id', e.key,
               'sort_order', a.ord - 1,
               'conflict_ack', s.conflict_ack AND s.shooting_day_id = e.key::uuid,
               'conflict_ack_reason', CASE WHEN s.shooting_day_id = e.key::uuid THEN s.conflict_ack_reason END,
               'conflict_ack_at', CASE WHEN s.shooting_day_id = e.key::uuid THEN s.conflict_ack_at END,
               'conflict_ack_by', CASE WHEN s.shooting_day_id = e.key::uuid THEN s.conflict_ack_by END))
      INTO v_rows
      FROM jsonb_each(p_layout) e
      CROSS JOIN LATERAL jsonb_array_elements_text(e.value) WITH ORDINALITY a(row_id, ord)
      JOIN shooting_day_scenes s ON s.id = a.row_id::uuid;

    IF v_rows IS NULL THEN RETURN 'ok'; END IF;

    DELETE FROM shooting_day_scenes
     WHERE id IN (SELECT (r ->> 'id')::uuid FROM jsonb_array_elements(v_rows) r);
    INSERT INTO shooting_day_scenes
        SELECT * FROM jsonb_populate_recordset(NULL::shooting_day_scenes, v_rows);
    RETURN 'ok';
END;
$$;

REVOKE ALL ON FUNCTION save_schedule_layout(uuid, jsonb, jsonb) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION save_schedule_layout(uuid, jsonb, jsonb) TO service_role;
```

- [ ] **Step 2: Write the check script**

Inside `BEGIN; ... ROLLBACK;`, a `DO` block picks an existing script and two of its scenes, inserts a schedule with two days and two rows (both `sort_order = 0`, one acknowledged), and `ASSERT`s:
  - a stale base returns `'conflict'` and changes nothing;
  - a layout missing a row returns `'invalid'`;
  - reorder within a day returns `'ok'` and keeps `conflict_ack = true`;
  - moving the acknowledged row returns `'ok'`, same row `id`, new day, `conflict_ack = false`;
  - `has_function_privilege('authenticated', 'save_schedule_layout(uuid,jsonb,jsonb)', 'execute')` is false.

- [ ] **Step 3: Verify**

Run both files against a local Postgres if one is available. The session had no permission on the Supabase project, so otherwise ask the user to run the migration then the check in the SQL editor. Expected: no assertion errors. Do not report this as verified until one of those has run.

- [ ] **Step 4: Commit** — `feat(schedule): add save_schedule_layout function`

### Task 2: Backend route

**Files:**
- Modify: `backend/routes/schedule_routes.py` (new route; add `.order('id')` after `.order('sort_order', ...)` in `get_shooting_days`)
- Test: `backend/tests/test_schedule_layout_route.py` (follow the fixtures in `test_conflict_ack_route.py`)

**Interfaces:**
- Consumes: the RPC from Task 1.
- Produces: `PUT /api/schedules/<schedule_id>/layout`, body `{base, layout}`; 200 `{success: true}`, 409 `{error}`, 400 `{error}`.

- [ ] **Step 1: Write the failing tests**

  - `test_requires_member`: viewer → 403, RPC not called.
  - `test_saves_layout`: RPC data `'ok'` → 200; `rpc` called once with `'save_schedule_layout', {'p_schedule_id': 'sch1', 'p_base': base, 'p_layout': layout}`.
  - `test_stale_base`: `'conflict'` → 409.
  - `test_invalid_layout`: `'invalid'` → 400; RPC raising an error containing `23505` → 400.
  - `test_missing_body`: `{}` or non-object `layout` → 400, RPC not called.
  - `test_days_have_stable_order`: `get_shooting_days` orders day scenes by `sort_order` then `id`.

- [ ] **Step 2: Run** `pytest tests/test_schedule_layout_route.py -v` — expected FAIL (404 / missing order).
- [ ] **Step 3: Implement** `save_schedule_layout(schedule_id)` with `@require_auth` and `@require_script_role('member', resolver=from_schedule)`. The 409 message is `This schedule changed since you opened it. Discard your changes to load the latest.`
- [ ] **Step 4: Run** `pytest tests/` — expected PASS.
- [ ] **Step 5: Commit** — `feat(schedule): add bulk layout save endpoint`

### Task 3: Draft logic

**Files:**
- Create: `frontend/src/components/schedule/scheduleDraft.js`
- Test: `frontend/src/components/schedule/scheduleDraft.test.js`

**Interfaces:**
- Consumes: days as returned by `getShootingDays`: `[{id, scenes: [{id, scene_id, ...}]}]`.
- Produces (`Draft = {base, layout} | null`, both maps of `dayId -> rowId[]`):
  - `layoutOf(days) -> {dayId: rowId[]}`
  - `applyDraft(days, draft) -> days`
  - `moveRows(days, draft, rowIds, targetDayId, index = null) -> {draft, refused: rowId[]}`; `days` are server days, `null` index appends.

- [ ] **Step 1: Write the failing tests**

  - reorder within a day: `[a,b,c]`, move `a` to index 2 → `[b,c,a]`.
  - move across days at an index, and append with `null`.
  - several successive moves all survive in `applyDraft`.
  - moving back to the saved arrangement returns `draft === null`.
  - `base` stays the pre-first-move layout after later moves.
  - target day already holds that `scene_id` → row id in `refused`, draft unchanged; bulk moves apply the rest.
  - day added on the server after the draft: shown with its own rows; moving into it records `base[newDay] = []`.
  - day deleted on the server: its drafted-in cards show in their server day, none lost, none duplicated.
  - `applyDraft(days, null)` returns `days`.

- [ ] **Step 2: Run** `node --test src/components/schedule/scheduleDraft.test.js` — expected FAIL.
- [ ] **Step 3: Implement** as pure functions with no imports. Every server row appears exactly once in `applyDraft` output.
- [ ] **Step 4: Run** the same command — expected PASS.
- [ ] **Step 5: Commit** — `feat(schedule): add stripboard draft logic`

### Task 4: Wire up the page

**Files:**
- Modify: `frontend/src/services/apiService.js` (add `saveScheduleLayout(scheduleId, {base, layout})`)
- Modify: `frontend/src/components/schedule/ShootingSchedulePage.jsx`, `ScheduleKanban.jsx`, `DayColumn.jsx`, `ScheduleSceneCard.jsx`, `SelectionSummary.jsx`, `ConflictPanel.jsx`, `ShootingSchedule.css`

**Interfaces:**
- Consumes: Task 2 route, Task 3 functions.
- Produces: page state `draft`, `saving`; props `dirty` (to `DayColumn`, `ConflictPanel`) and `onMove(rowIds, targetDayId, index)` (to `ScheduleKanban`).

- [ ] **Step 1: Page owns the draft.** Kanban receives `applyDraft(days, draft)`; `ConflictPanel` and the call sheet keep receiving saved `days`. `onMove` calls `moveRows` and toasts `That scene is already on that day` for refused rows.
- [ ] **Step 2: Kanban stops saving.** Remove `localDays`, the optimistic helpers and the move/reorder calls. Sortable ids, `sceneMap` and selection key on the row id (`ds.id`), including in `SelectionSummary`; conflict maps stay keyed by `scene_id`. Drag handles and "Move to day" are disabled while `saving`.
- [ ] **Step 3: Save bar** above the board, shown when `draft !== null`. Save calls `saveScheduleLayout`, then `await getShootingDays`, then clears the draft, so cards never flash back. On error keep the draft and toast the server's `error`. Discard clears the draft and reloads days. Both buttons are disabled while `saving`.
- [ ] **Step 4: Gate the instant actions** while `dirty`: card remove, delete day, date button, conflict Move/Unassign/Acknowledge/Un-acknowledge. Tooltip `Save or discard your changes first`. The conflict panel also says it reflects the saved schedule.
- [ ] **Step 5: Guards.** Confirm dialog (variant `warning`, confirm text `Discard changes`) before switching, creating or deleting a schedule, using the Generate menu, or following a same-origin `a[href]` (capture-phase document listener); `beforeunload` while dirty. Persist the draft to `sessionStorage` under `schedule-draft:<scheduleId>` and restore it on load; remove it on save or discard.
- [ ] **Step 6: Verify** `node --test src/components/schedule/scheduleDraft.test.js` passes and `npm run build` succeeds.
- [ ] **Step 7: Browser check** against a running app (needs the migration applied): five quick moves then one Save and a reload keeps all five, with one `PUT` in the network log and none before Save; Discard restores; Back then return restores the draft; two tabs produce the 409 message; each gated control is disabled while dirty. Say which of these were not run.
- [ ] **Step 8: Update `docs/STATUS.md`** per `CLAUDE.md`, then commit — `fix(schedule): save stripboard moves with a Save button`
