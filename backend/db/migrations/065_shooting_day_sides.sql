-- 065: record of each sides PDF issued for a shooting day.
-- scene_snapshot holds the scenes (id, number, revision_number) at issue time
-- so later script changes can be flagged as making the sides out of date.
CREATE TABLE IF NOT EXISTS shooting_day_sides (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    shooting_day_id UUID NOT NULL REFERENCES shooting_days(id) ON DELETE CASCADE,
    script_version_id UUID REFERENCES script_versions(id) ON DELETE SET NULL,
    version_number INT,
    revision_label TEXT NOT NULL,
    scene_snapshot JSONB NOT NULL,
    generated_by UUID,
    generated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_shooting_day_sides_day_generated
    ON shooting_day_sides (shooting_day_id, generated_at DESC);

ALTER TABLE shooting_day_sides ENABLE ROW LEVEL SECURITY;

-- The newest issue per day, so status reads one row per day however many
-- times sides were reprinted. security_invoker keeps the table's RLS.
CREATE OR REPLACE VIEW latest_shooting_day_sides
WITH (security_invoker = true) AS
SELECT DISTINCT ON (shooting_day_id) *
FROM shooting_day_sides
ORDER BY shooting_day_id, generated_at DESC;

-- Make PostgREST see the new table immediately.
NOTIFY pgrst, 'reload schema';
