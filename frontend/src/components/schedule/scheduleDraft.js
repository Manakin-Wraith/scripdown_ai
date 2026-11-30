// Unsaved stripboard moves. A draft is { base, layout }, both { dayId: [rowId] },
// where rowId is shooting_day_scenes.id (one scene can sit on two days).
// base is what was saved when the user started moving; layout is what they see.

export const layoutOf = (days) =>
    Object.fromEntries(days.map((day) => [day.id, (day.scenes || []).map((row) => row.id)]));

const sameIds = (a, b) => !!a && !!b && a.length === b.length && a.every((id, i) => id === b[i]);

// Lay the draft over the server's days. Every server row appears exactly once.
export function applyDraft(days, draft) {
    if (!draft) return days;
    const rows = new Map(days.flatMap((day) => (day.scenes || []).map((row) => [row.id, row])));
    const placed = new Set(days.flatMap((day) => draft.layout[day.id] || []));

    return days.map((day) => {
        const drafted = (draft.layout[day.id] || []).map((id) => rows.get(id)).filter(Boolean);
        // Rows the draft doesn't place on any existing day stay where the server has them.
        const rest = (day.scenes || []).filter((row) => !placed.has(row.id));
        return {
            ...day,
            scenes: [...drafted, ...rest].map((row) => ({ ...row, shooting_day_id: day.id })),
        };
    });
}

// Move rows to targetDayId at index (null appends). Rows whose scene is already
// on the target day are left where they are and returned in `refused`.
export function moveRows(days, draft, rowIds, targetDayId, index = null) {
    const view = applyDraft(days, draft).map((day) => ({ ...day, scenes: [...(day.scenes || [])] }));
    const target = view.find((day) => day.id === targetDayId);
    const refused = [];
    let moved = false;

    for (const rowId of rowIds) {
        const source = view.find((day) => day.scenes.some((row) => row.id === rowId));
        if (!source || !target) continue;
        const row = source.scenes.find((r) => r.id === rowId);
        if (source !== target && target.scenes.some((r) => r.scene_id === row.scene_id)) {
            refused.push(rowId);
            continue;
        }
        source.scenes.splice(source.scenes.indexOf(row), 1);
        target.scenes.splice(index ?? target.scenes.length, 0, row);
        moved = true;
    }
    if (!moved) return { draft, refused };

    // Days added since the draft began join the base as they are on the server.
    const base = { ...layoutOf(days), ...draft?.base };
    const layout = layoutOf(view);
    const clean = Object.keys(base).length === Object.keys(layout).length
        && Object.keys(layout).every((dayId) => sameIds(base[dayId], layout[dayId]));
    return { draft: clean ? null : { base, layout }, refused };
}

// Scenes now on a different day than the server has them, so anything worked
// out for their saved day (availability warnings) no longer applies.
export function movedSceneIds(days, draft) {
    const savedDay = new Map(days.flatMap((day) => (day.scenes || []).map((row) => [row.id, day.id])));
    return new Set(applyDraft(days, draft).flatMap((day) => (day.scenes || [])
        .filter((row) => savedDay.get(row.id) !== day.id)
        .map((row) => row.scene_id)));
}
