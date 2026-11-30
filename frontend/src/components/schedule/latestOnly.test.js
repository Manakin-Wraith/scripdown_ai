import test from 'node:test';
import assert from 'node:assert/strict';
import { latestOnly } from './latestOnly.js';

const deferred = () => {
    let resolve;
    const promise = new Promise((r) => { resolve = r; });
    return { promise, resolve };
};

test('an older reload that lands last is dropped', async () => {
    const latest = latestOnly();
    const shown = [];
    const older = deferred();
    const newer = deferred();
    const a = latest(older.promise, (v) => shown.push(v));
    const b = latest(newer.promise, (v) => shown.push(v));
    newer.resolve('saved');
    await b;
    older.resolve('before save');
    await a;
    assert.deepEqual(shown, ['saved']);
});

test('applies a reload when nothing newer was asked for', async () => {
    const shown = [];
    await latestOnly()(Promise.resolve('days'), (v) => shown.push(v));
    assert.deepEqual(shown, ['days']);
});
