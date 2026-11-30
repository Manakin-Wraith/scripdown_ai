-- Migration 064: save a whole stripboard layout in one transaction.
-- p_base / p_layout: {"<shooting_day_id>": ["<shooting_day_scenes.id>", ...]}
-- Returns 'ok', 'conflict' (p_base is stale) or 'invalid'. Called by the backend only.
-- Saving deletes and reinserts day-scene rows. Refuse to install if the live table
-- has anything that makes that unsafe (it would lose child rows or fail).
DO $guard$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_constraint
               WHERE contype = 'f' AND confrelid = 'shooting_day_scenes'::regclass)
       OR EXISTS (SELECT 1 FROM pg_trigger
                  WHERE tgrelid = 'shooting_day_scenes'::regclass AND NOT tgisinternal)
       OR EXISTS (SELECT 1 FROM pg_attribute
                  WHERE attrelid = 'shooting_day_scenes'::regclass AND attnum > 0
                    AND NOT attisdropped AND (attgenerated <> '' OR attidentity <> ''))
    THEN
        RAISE EXCEPTION 'migration 064: shooting_day_scenes has a referencing foreign key, trigger or generated column; do not apply';
    END IF;
END $guard$;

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
