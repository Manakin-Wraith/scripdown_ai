-- Verification for migration 064. Run after the migration; changes nothing (ROLLBACK).
-- Success: no assertion error. Needs one script that has at least two scenes.
BEGIN;
DO $$
DECLARE
    v_script uuid; v_s1 uuid; v_s2 uuid; v_sched uuid; v_d1 text; v_d2 text; v_a text; v_b text;
    v_base jsonb; v_res text; r shooting_day_scenes%ROWTYPE;
BEGIN
    SELECT script_id INTO v_script FROM scenes GROUP BY script_id HAVING count(*) >= 2 LIMIT 1;
    ASSERT v_script IS NOT NULL, 'no script with two scenes';
    SELECT id INTO v_s1 FROM scenes WHERE script_id = v_script ORDER BY id LIMIT 1;
    SELECT id INTO v_s2 FROM scenes WHERE script_id = v_script ORDER BY id OFFSET 1 LIMIT 1;

    INSERT INTO shooting_schedules (script_id, name) VALUES (v_script, 'check 064') RETURNING id INTO v_sched;
    INSERT INTO shooting_days (schedule_id, day_number) VALUES (v_sched, 1) RETURNING id::text INTO v_d1;
    INSERT INTO shooting_days (schedule_id, day_number) VALUES (v_sched, 2) RETURNING id::text INTO v_d2;
    -- Both sort_order 0 on purpose: duplicates exist from the old move race.
    INSERT INTO shooting_day_scenes (id, shooting_day_id, scene_id, sort_order, conflict_ack, conflict_ack_reason)
        VALUES ('00000000-0000-0000-0000-00000000000a', v_d1::uuid, v_s1, 0, true, 'cleared');
    INSERT INTO shooting_day_scenes (id, shooting_day_id, scene_id, sort_order)
        VALUES ('00000000-0000-0000-0000-00000000000b', v_d1::uuid, v_s2, 0);
    v_a := '00000000-0000-0000-0000-00000000000a';
    v_b := '00000000-0000-0000-0000-00000000000b';
    v_base := jsonb_build_object(v_d1, jsonb_build_array(v_a, v_b), v_d2, '[]'::jsonb);

    v_res := save_schedule_layout(v_sched,
        jsonb_build_object(v_d1, jsonb_build_array(v_b, v_a)),
        jsonb_build_object(v_d1, jsonb_build_array(v_a, v_b)));
    ASSERT v_res = 'conflict', 'stale base: ' || v_res;

    v_res := save_schedule_layout(v_sched, v_base, jsonb_build_object(v_d1, jsonb_build_array(v_a)));
    ASSERT v_res = 'invalid', 'missing row: ' || v_res;
    ASSERT (SELECT count(*) FROM shooting_day_scenes WHERE shooting_day_id = v_d1::uuid AND sort_order = 0) = 2,
        'refused saves must change nothing';

    v_res := save_schedule_layout(v_sched, v_base,
        jsonb_build_object(v_d1, jsonb_build_array(v_b, v_a), v_d2, '[]'::jsonb));
    ASSERT v_res = 'ok', 'reorder: ' || v_res;
    SELECT * INTO r FROM shooting_day_scenes WHERE id = v_a::uuid;
    ASSERT r.sort_order = 1 AND r.conflict_ack AND r.conflict_ack_reason = 'cleared', 'reorder keeps ack';

    v_base := jsonb_build_object(v_d1, jsonb_build_array(v_b, v_a), v_d2, '[]'::jsonb);
    v_res := save_schedule_layout(v_sched, v_base,
        jsonb_build_object(v_d1, jsonb_build_array(v_b), v_d2, jsonb_build_array(v_a)));
    ASSERT v_res = 'ok', 'move: ' || v_res;
    SELECT * INTO r FROM shooting_day_scenes WHERE id = v_a::uuid;
    ASSERT r.shooting_day_id = v_d2::uuid AND r.sort_order = 0, 'same row moved to day 2';
    ASSERT NOT r.conflict_ack AND r.conflict_ack_reason IS NULL, 'move clears ack';

    ASSERT save_schedule_layout(v_sched, jsonb_build_object(gen_random_uuid()::text, '[]'::jsonb), '{}'::jsonb)
        = 'conflict', 'deleted day';

    ASSERT NOT has_function_privilege('authenticated', 'save_schedule_layout(uuid,jsonb,jsonb)', 'execute'),
        'authenticated must not execute';
    ASSERT NOT has_function_privilege('anon', 'save_schedule_layout(uuid,jsonb,jsonb)', 'execute'),
        'anon must not execute';
    ASSERT has_function_privilege('service_role', 'save_schedule_layout(uuid,jsonb,jsonb)', 'execute'),
        'service_role must execute';
    RAISE NOTICE 'migration 064 checks passed';
END $$;
ROLLBACK;
