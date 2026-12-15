-- DRAFT. Do not run yet: the backend change in 00-database-access.md must be deployed first,
-- and this must be checked against the 00_audit.sql result.
begin;

-- 1. RLS on every table (the service role is not affected).
do $$ declare t record; begin
  for t in select tablename from pg_tables where schemaname = 'public' loop
    execute format('alter table public.%I enable row level security', t.tablename);
  end loop;
end $$;

-- 2. Remove all access for the public and logged-in roles.
revoke all on all tables in schema public from anon, authenticated;
revoke all on all sequences in schema public from anon, authenticated;
do $$ declare f record; begin
  for f in select p.oid::regprocedure as sig from pg_proc p join pg_namespace n on n.oid = p.pronamespace
           where n.nspname = 'public' and p.prokind = 'f'
             and not exists (select 1 from pg_depend d where d.objid = p.oid and d.deptype = 'e')
  loop
    execute format('revoke execute on function %s from public, anon, authenticated', f.sig);
    execute format('grant execute on function %s to service_role', f.sig);
  end loop;
end $$;

-- 3. New objects start closed.
alter default privileges in schema public revoke all on tables from anon, authenticated;
alter default privileges in schema public revoke all on sequences from anon, authenticated;
alter default privileges in schema public revoke execute on functions from anon, authenticated;
alter default privileges revoke execute on functions from public;

-- 4. Replace old policies on the tables the browser still uses.
do $$ declare p record; begin
  for p in select policyname, tablename from pg_policies
           where schemaname = 'public'
             and tablename in ('profiles','departments','user_departments','notifications') loop
    execute format('drop policy %I on public.%I', p.policyname, p.tablename);
  end loop;
end $$;

-- 5. Give back only what the browser needs. is_superuser and subscription columns are never writable.
grant select on public.profiles to authenticated;
grant insert (id, email, full_name, created_at, updated_at) on public.profiles to authenticated;
grant update (id, email, full_name, job_title, phone, avatar_url, created_at, updated_at) on public.profiles to authenticated;
create policy own_profile_read on public.profiles for select to authenticated
  using (id = auth.uid());
create policy own_profile_insert on public.profiles for insert to authenticated
  with check (id = auth.uid() and lower(email) = lower(auth.jwt() ->> 'email'));
create policy own_profile_update on public.profiles for update to authenticated
  using (id = auth.uid())
  with check (id = auth.uid() and lower(email) = lower(auth.jwt() ->> 'email'));

grant select on public.departments to authenticated;
create policy departments_read on public.departments for select to authenticated using (true);

grant select, insert, delete on public.user_departments to authenticated;
create policy own_departments on public.user_departments for all to authenticated
  using (user_id = auth.uid()) with check (user_id = auth.uid());

grant select on public.notifications to authenticated;
create policy own_notifications on public.notifications for select to authenticated
  using (user_id = auth.uid());

commit;
