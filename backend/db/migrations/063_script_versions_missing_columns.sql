-- 063: script_versions columns the revision feature writes.
-- 003 used CREATE TABLE IF NOT EXISTS, and the table already existed in
-- production with a different shape, so these were never added.
ALTER TABLE script_versions ADD COLUMN IF NOT EXISTS imported_at TIMESTAMPTZ DEFAULT NOW();
ALTER TABLE script_versions ADD COLUMN IF NOT EXISTS notes TEXT;
ALTER TABLE script_versions ADD COLUMN IF NOT EXISTS pdf_path TEXT;

-- Make PostgREST see the new columns immediately.
NOTIFY pgrst, 'reload schema';
