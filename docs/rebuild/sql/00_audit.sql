-- Read-only. Run in the Supabase SQL editor and share the result.
select 'table' as section, c.relname as object,
       c.relkind::text || ' rls=' || c.relrowsecurity::text as detail
from pg_class c join pg_namespace n on n.oid = c.relnamespace
where n.nspname = 'public' and c.relkind in ('r','v','m','p')
union all
select 'policy', schemaname || '.' || tablename,
       policyname || ' | ' || cmd || ' | ' || roles::text || ' | using ' || coalesce(qual,'-') || ' | check ' || coalesce(with_check,'-')
from pg_policies where schemaname in ('public','storage')
union all
select 'table_grant', table_name, grantee || ': ' || string_agg(privilege_type, ',' order by privilege_type)
from information_schema.role_table_grants
where table_schema = 'public' and grantee in ('anon','authenticated')
group by table_name, grantee
union all
select 'function', p.proname,
       'definer=' || p.prosecdef::text
       || ' anon=' || has_function_privilege('anon', p.oid, 'execute')::text
       || ' authenticated=' || has_function_privilege('authenticated', p.oid, 'execute')::text
from pg_proc p join pg_namespace n on n.oid = p.pronamespace
where n.nspname = 'public'
  and not exists (select 1 from pg_depend d where d.objid = p.oid and d.deptype = 'e')
union all
select 'check', 'profiles email differs from login email', count(*)::text
from public.profiles pr join auth.users u on u.id = pr.id
where lower(pr.email) is distinct from lower(u.email)
union all
select 'check', 'superusers', count(*)::text from public.profiles where is_superuser
order by 1, 2;
