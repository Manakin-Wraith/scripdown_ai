// Unsaved stripboard moves survive the browser Back button, which
// BrowserRouter cannot block.
const key = (scheduleId) => `schedule-draft:${scheduleId}`;

export function readDraft(scheduleId) {
    try {
        const draft = JSON.parse(sessionStorage.getItem(key(scheduleId)));
        return draft?.base && draft?.layout ? draft : null;
    } catch {
        return null;
    }
}

export function storeDraft(scheduleId, draft) {
    try {
        if (draft) sessionStorage.setItem(key(scheduleId), JSON.stringify(draft));
        else sessionStorage.removeItem(key(scheduleId));
    } catch {
        // Storage full or blocked: the draft still lives in memory.
    }
}
