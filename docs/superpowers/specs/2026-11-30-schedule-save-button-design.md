# Stripboard Save button — design

Approved 2026-11-30. Small change.

## Why
Every drag on the schedule stripboard saves at once and then reloads the board.
With several drags in a row, the first reload (about 10s) overwrites the later
ones. The user wants to arrange freely, press Save once, and keep every change.

Cause, from the code (not reproduced live):
- `ScheduleKanban.jsx`: each drag fires its own request, then `refreshDays()`
  replaces `localDays` wholesale.
- `schedule_routes.py`: reorder and move renumber one row per database call;
  `get_shooting_days` queries once per day.
- Move is delete-then-insert across several calls, so concurrent moves can
  collide or drop a row.

## Goals / non-goals
- Moving and reordering scenes (drag, and "Move to Day") changes only the screen
  until Save. Save is one request, all or nothing.
- Non-goals: batching add/delete day, remove scene, shoot date or conflict
  actions (they stay instant); undo history; speeding up board loading.
- Anti-goal: any path where pending moves vanish or overwrite someone else's
  work without saying so.

## Approaches
1. **Save button + one transactional save (chosen).** Needs a migration.
2. Keep auto-save and queue the moves. No button, more complex, still slow.
3. Save button that replays the moves one by one. Slow and can half-fail.

## Behaviour
- A bar shows `Unsaved changes  [Discard] [Save]` while the board differs from
  what is saved. Moving everything back clears it.
- Failed save: the changes stay on screen for retry.
- Schedule changed by someone else since it was loaded: Save is refused with a
  message; the user chooses Discard to load the latest.
- While changes are pending, remove scene, delete day, shoot date and conflict
  panel actions are disabled with "Save or discard your changes first".
- Add Day stays available (builder's call): it only appends an empty day, and
  people need somewhere to drag to.
- Conflict panel, reports and call sheets reflect the saved schedule.
- Warn before switching or deleting schedules, following an in-app link, or
  closing/reloading the tab. The app uses `BrowserRouter`, which cannot block
  the browser Back button, so pending changes are also kept in `sessionStorage`
  and restored on return (builder's call).

## How
- Pure module `scheduleDraft.js` (tested with `node --test`): the draft is
  `{dayId: [shooting_day_scenes.id]}` laid over the server's days.
- Row ids, not scene ids: one scene can sit on two days. A drag onto a day that
  already holds that scene is refused.
- `PUT /api/schedules/<id>/layout` with `{base, layout}`, member role.
- Postgres function `save_schedule_layout` (migration 064): locks the rows,
  returns a conflict if they differ from `base`, then applies `layout`.
  Executable by `service_role` only.
- A scene that ends on the same day keeps its conflict acknowledgement; one that
  ends on a different day loses it, as today.
- Rollout order: migration, backend, frontend. Old move/reorder routes stay.
