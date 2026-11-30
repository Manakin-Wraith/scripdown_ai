import test from 'node:test';
import assert from 'node:assert/strict';
import { layoutOf, applyDraft, moveRows, movedSceneIds } from './scheduleDraft.js';

// row ids are letters; scene_id defaults to "s-<row>"
const day = (id, ...rows) => ({
    id,
    scenes: rows.map((r) => (typeof r === 'string' ? { id: r, scene_id: `s-${r}` } : r)),
});
const shown = (days, draft) => layoutOf(applyDraft(days, draft));
const move = (days, draft, ids, target, index) => moveRows(days, draft, ids, target, index).draft;

test('reorders within a day', () => {
    const days = [day('d1', 'a', 'b', 'c')];
    assert.deepEqual(shown(days, move(days, null, ['a'], 'd1', 2)), { d1: ['b', 'c', 'a'] });
});

test('moves across days at an index, or appends with null', () => {
    const days = [day('d1', 'a', 'b'), day('d2', 'c', 'd')];
    assert.deepEqual(shown(days, move(days, null, ['a'], 'd2', 1)), { d1: ['b'], d2: ['c', 'a', 'd'] });
    assert.deepEqual(shown(days, move(days, null, ['a'], 'd2')), { d1: ['b'], d2: ['c', 'd', 'a'] });
});

test('successive moves all survive and base stays the saved layout', () => {
    const days = [day('d1', 'a', 'b', 'c'), day('d2')];
    let draft = move(days, null, ['a'], 'd2');
    draft = move(days, draft, ['c'], 'd1', 0);
    draft = move(days, draft, ['b'], 'd2', 0);
    assert.deepEqual(shown(days, draft), { d1: ['c'], d2: ['b', 'a'] });
    assert.deepEqual(draft.base, { d1: ['a', 'b', 'c'], d2: [] });
});

test('moving back to the saved arrangement clears the draft', () => {
    const days = [day('d1', 'a', 'b'), day('d2')];
    const draft = move(days, null, ['a'], 'd2');
    assert.equal(move(days, draft, ['a'], 'd1', 0), null);
});

test('refuses a scene already on the target day, applies the rest', () => {
    const days = [
        day('d1', { id: 'a', scene_id: 's1' }, { id: 'b', scene_id: 's2' }),
        day('d2', { id: 'c', scene_id: 's1' }),
    ];
    const single = moveRows(days, null, ['a'], 'd2');
    assert.deepEqual(single, { draft: null, refused: ['a'] });
    const bulk = moveRows(days, null, ['a', 'b'], 'd2');
    assert.deepEqual(bulk.refused, ['a']);
    assert.deepEqual(shown(days, bulk.draft), { d1: ['a'], d2: ['c', 'b'] });
});

test('a day added after the draft shows, and can be moved into', () => {
    const days = [day('d1', 'a', 'b')];
    const draft = move(days, null, ['a'], 'd1', 1);
    const later = [...days, day('d3', 'z')];
    assert.deepEqual(shown(later, draft), { d1: ['b', 'a'], d3: ['z'] });
    const next = move(later, draft, ['b'], 'd3');
    assert.deepEqual(next.base.d3, ['z']);
    assert.deepEqual(shown(later, next), { d1: ['a'], d3: ['z', 'b'] });
});

test('a day deleted on the server loses and duplicates no card', () => {
    const days = [day('d1', 'a', 'b'), day('d2', 'c')];
    const draft = move(days, null, ['a'], 'd2');
    assert.deepEqual(shown([days[0]], draft), { d1: ['b', 'a'] });
});

test('rows removed on the server are skipped', () => {
    const days = [day('d1', 'a', 'b')];
    const draft = move(days, null, ['a'], 'd1', 1);
    assert.deepEqual(shown([day('d1', 'a')], draft), { d1: ['a'] });
});

test('no draft returns the same days', () => {
    const days = [day('d1', 'a')];
    assert.equal(applyDraft(days, null), days);
});

test('lists scenes that left their saved day, not ones only reordered', () => {
    const days = [day('d1', 'a', 'b', 'c'), day('d2')];
    let draft = move(days, null, ['a'], 'd2');
    draft = move(days, draft, ['c'], 'd1', 0);
    assert.deepEqual([...movedSceneIds(days, draft)], ['s-a']);
    assert.equal(movedSceneIds(days, null).size, 0);
});
