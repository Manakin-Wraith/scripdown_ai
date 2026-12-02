import test from 'node:test';
import assert from 'node:assert/strict';
import { sidesBadge, sidesDisabledReason, downloadNotice, canDownloadChangedOnly } from './sidesStatus.js';

test('canDownloadChangedOnly needs a changed or added scene, not just a removed one', () => {
  assert.equal(canDownloadChangedOnly(undefined), false);
  assert.equal(canDownloadChangedOnly({ out_of_date: false, changed_scenes: [] }), false);
  assert.equal(canDownloadChangedOnly({ out_of_date: true, removed_scenes: ['4'] }), false);
  assert.equal(
    canDownloadChangedOnly({ out_of_date: true, changed_scenes: [], added_scenes: [], removed_scenes: ['4'] }),
    false,
  );
  assert.equal(canDownloadChangedOnly({ out_of_date: true, changed_scenes: ['15'] }), true);
  assert.equal(canDownloadChangedOnly({ out_of_date: true, added_scenes: ['30'], removed_scenes: ['4'] }), true);
});

test('downloadNotice names unpaged scenes and dropped pages, or is null', () => {
  assert.equal(downloadNotice({ unpaged: [], dropped: [] }), null);
  assert.equal(downloadNotice(undefined), null);
  assert.equal(
    downloadNotice({ unpaged: ['4', '9'], dropped: [] }),
    'Scenes not found in the script PDF were left out: 4, 9.',
  );
  assert.equal(
    downloadNotice({ unpaged: [], dropped: ['12', '13'] }),
    'Pages beyond the end of the script PDF were left out: 12, 13.',
  );
  assert.equal(
    downloadNotice({ unpaged: ['4'], dropped: ['12'] }),
    'Scenes not found in the script PDF were left out: 4. Pages beyond the end of the script PDF were left out: 12.',
  );
});

test('sidesBadge is null when sides are not out of date or status is missing', () => {
  assert.equal(sidesBadge(undefined), null);
  assert.equal(sidesBadge(null), null);
  assert.equal(sidesBadge({ available: true, out_of_date: false, changed_scenes: ['15'] }), null);
});

test('sidesBadge lists changed, added then removed scenes, deduplicated', () => {
  const badge = sidesBadge({
    available: true,
    out_of_date: true,
    changed_scenes: ['15', '22'],
    added_scenes: ['22', '30'],
    removed_scenes: ['4', '15'],
  });
  assert.deepEqual(badge, { label: 'Sides out of date: Sc 15, 22, 30, 4', tone: 'warn' });
});

test('sidesBadge copes with missing scene lists', () => {
  assert.deepEqual(sidesBadge({ out_of_date: true }), { label: 'Sides out of date', tone: 'warn' });
});

test('sidesDisabledReason returns the message only when unavailable', () => {
  assert.equal(sidesDisabledReason(undefined), null);
  assert.equal(sidesDisabledReason({ available: true, message: 'x' }), null);
  assert.equal(sidesDisabledReason({ available: false, message: 'No scenes yet' }), 'No scenes yet');
  assert.equal(sidesDisabledReason({ available: false }), 'Sides are not available for this day.');
});
