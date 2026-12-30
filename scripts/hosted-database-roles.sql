-- Run once in the Supabase SQL editor of a hosted project, after the migrations.
-- Gives the three restricted roles new random passwords and shows their connection addresses.
-- Copy each address straight into the host's settings. Don't put them in chat or in the
-- repository. Running this again replaces the passwords, so the old addresses stop working.
--
-- First replace POOLER_HOST: Connect > Transaction pooler shows it, for example
-- aws-1-eu-central-1.pooler.supabase.com. Replace PROJECT_REF with the project's reference.
drop table if exists pg_temp.addresses;
create temp table addresses (setting text, value text);
do $$
declare
  host constant text := 'POOLER_HOST';
  ref constant text := 'PROJECT_REF';
  item record;
  secret text;
begin
  if host = 'POOLER' || '_HOST' or ref = 'PROJECT' || '_REF' then
    raise exception 'Replace POOLER_HOST and PROJECT_REF first';
  end if;
  for item in
    select * from (values
      ('DATABASE_URL', 'imboni_api'),
      ('PLATFORM_DATABASE_URL', 'imboni_platform'),
      ('WORKER_DATABASE_URL', 'imboni_worker')) as t (setting, role)
  loop
    secret := encode(extensions.gen_random_bytes(24), 'hex');
    execute format('alter role %I password %L', item.role, secret);
    insert into addresses values (item.setting, format(
      'postgresql://%s.%s:%s@%s:6543/postgres?sslmode=require', item.role, ref, secret, host));
  end loop;
end $$;
select * from addresses;
