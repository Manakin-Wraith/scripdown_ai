// Pure helpers for the Sides button. `status` is the object from
// GET /api/shooting-days/<id>/sides/status (may be undefined until loaded).

/** Badge for sides that are out of date, or null when there is nothing to flag. */
export function sidesBadge(status) {
  if (!status || !status.out_of_date) return null;
  const scenes = [
    ...(status.changed_scenes || []),
    ...(status.added_scenes || []),
    ...(status.removed_scenes || []),
  ];
  const unique = [...new Set(scenes.map(String))];
  const label = unique.length
    ? `Sides out of date: Sc ${unique.join(', ')}`
    : 'Sides out of date';
  return { label, tone: 'warn' };
}

/**
 * True when "Download changed pages only" has pages to give: a scene changed or
 * was added. Removed scenes alone leave nothing to reprint, so a full download
 * is the way to bring the sides up to date.
 */
export function canDownloadChangedOnly(status) {
  if (!status || !status.out_of_date) return false;
  return Boolean((status.changed_scenes || []).length || (status.added_scenes || []).length);
}

/**
 * Toast text after a download: `unpaged` are scene numbers not found in the PDF, `dropped` are page numbers.
 * Null when nothing was left out.
 */
export function downloadNotice({ unpaged = [], dropped = [] } = {}) {
  const notes = [];
  if (unpaged.length) notes.push(`Scenes not found in the script PDF were left out: ${unpaged.join(', ')}.`);
  if (dropped.length) notes.push(`Pages beyond the end of the script PDF were left out: ${dropped.join(', ')}.`);
  return notes.length ? notes.join(' ') : null;
}

/** Why the Sides button is disabled, or null when sides can be downloaded. */
export function sidesDisabledReason(status) {
  if (!status || status.available !== false) return null;
  return status.message || 'Sides are not available for this day.';
}
