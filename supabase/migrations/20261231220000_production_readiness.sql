-- Production readiness: sessions that really end, time limits, service measurements and lost files.
-- Nothing here belongs to a company, and nothing here shows what a company does.

-- Sign-in ----------------------------------------------------------------------------------------

-- A token is valid for up to an hour. Its session ends at sign-out, and then the token must too.
create function app.session_is_open(p_session uuid) returns boolean
language sql stable security definer set search_path = ''
as $$
  select exists (select from auth.sessions s where s.id = p_session and s.user_id = app.current_user_id()
    and (s.not_after is null or s.not_after > now()))
$$;

-- Time limits ------------------------------------------------------------------------------------

-- One slow query or a forgotten transaction must not hold up everyone else.
alter role imboni_api set statement_timeout = '30s';
alter role imboni_api set lock_timeout = '10s';
alter role imboni_api set idle_in_transaction_session_timeout = '3min';
alter role imboni_platform set statement_timeout = '30s';
alter role imboni_platform set lock_timeout = '10s';
alter role imboni_platform set idle_in_transaction_session_timeout = '1min';
alter role imboni_worker set statement_timeout = '5min';
alter role imboni_worker set lock_timeout = '30s';
alter role imboni_worker set idle_in_transaction_session_timeout = '1min';

-- What the services measure ----------------------------------------------------------------------

create table app.service_instances (
  id uuid primary key,
  service text not null check (service in ('company_api', 'platform_api', 'engine')),
  started_at timestamptz not null,
  seen_at timestamptz not null default now(),
  memory_bytes bigint not null check (memory_bytes >= 0),
  -- Of one processor, since the last report.
  cpu_percent real not null check (cpu_percent >= 0),
  connections integer not null check (connections >= 0),
  connections_max integer not null check (connections_max >= 0),
  waiting integer not null check (waiting >= 0)
);
create table app.service_minutes (
  service text not null,
  minute timestamptz not null,
  requests integer not null default 0,
  refused integer not null default 0,
  limited integer not null default 0,
  errors integer not null default 0,
  -- How many answers took up to each number of milliseconds in imboni.core.monitoring.STEPS.
  took integer[] not null,
  primary key (service, minute)
);
create index service_minutes_minute_idx on app.service_minutes (minute);
-- The kind of error and where it happened. Never its text, which could hold a company's data.
create table app.service_errors (
  service text not null,
  place text not null check (char_length(place) <= 200),
  kind text not null check (char_length(kind) <= 100),
  day date not null default (now() at time zone 'UTC')::date,
  times integer not null,
  last_at timestamptz not null default now(),
  last_reference text not null default '' check (char_length(last_reference) <= 64),
  primary key (service, place, kind, day)
);

create function app.report_service(p_service text, p_instance uuid, p_state jsonb, p_minutes jsonb, p_errors jsonb)
returns void
language plpgsql security definer set search_path = ''
as $$
begin
  -- Each process can only speak for itself. session_user is who signed in to the database.
  if not (p_service = 'company_api' and session_user = 'imboni_api'
    or p_service = 'platform_api' and session_user = 'imboni_platform'
    or p_service = 'engine' and session_user = 'imboni_worker') then
    raise exception 'Not this service' using errcode = 'insufficient_privilege';
  end if;
  insert into app.service_instances as i
    (id, service, started_at, seen_at, memory_bytes, cpu_percent, connections, connections_max, waiting)
  values (p_instance, p_service, (p_state ->> 'started_at')::timestamptz, now(), (p_state ->> 'memory_bytes')::bigint,
    (p_state ->> 'cpu_percent')::real, (p_state ->> 'connections')::integer, (p_state ->> 'connections_max')::integer,
    (p_state ->> 'waiting')::integer)
  on conflict (id) do update set seen_at = now(), memory_bytes = excluded.memory_bytes, cpu_percent = excluded.cpu_percent,
    connections = excluded.connections, connections_max = excluded.connections_max, waiting = excluded.waiting
    where i.service = p_service;
  insert into app.service_minutes as m (service, minute, requests, refused, limited, errors, took)
    select p_service, x.minute, x.requests, x.refused, x.limited, x.errors, x.took
    from jsonb_to_recordset(p_minutes) as x (minute timestamptz, requests integer, refused integer, limited integer, errors integer, took integer[])
    order by x.minute
  on conflict (service, minute) do update set requests = m.requests + excluded.requests, refused = m.refused + excluded.refused,
    limited = m.limited + excluded.limited, errors = m.errors + excluded.errors,
    took = (select array_agg(coalesce(a, 0) + coalesce(b, 0) order by n)
            from unnest(m.took, excluded.took) with ordinality as t (a, b, n));
  insert into app.service_errors as e (service, place, kind, times, last_reference)
    select p_service, left(x.place, 200), left(x.kind, 100), x.times, left(x.reference, 64)
    from jsonb_to_recordset(p_errors) as x (place text, kind text, times integer, reference text)
    order by x.place, x.kind
  on conflict (service, place, kind, day) do update set times = e.times + excluded.times, last_at = now(),
    last_reference = excluded.last_reference;
end $$;

create function app.worker_tidy_measurements() returns void
language sql security definer set search_path = ''
as $$
  delete from app.service_instances where seen_at < now() - interval '1 day';
  delete from app.service_minutes where minute < now() - interval '30 days';
  delete from app.service_errors where day < (now() at time zone 'UTC')::date - 30;
$$;

-- For a watcher outside that only needs a yes or no. Says nothing about any company.
create function app.services_alive() returns table (name text, alive boolean)
language sql stable security definer set search_path = ''
as $$
  select 'engine', coalesce((select greatest(last_success_at, last_failure_at) > now() - interval '15 minutes'
      from app.worker_jobs where worker_jobs.name = 'engine'), false)
  union all
  select 'worker', coalesce((select max(greatest(last_success_at, last_failure_at)) > now() - interval '15 minutes'
      from app.worker_jobs where worker_jobs.name not like 'engine%'), false)
$$;

create function app.platform_providers() returns table
  (provider text, requests bigint, failed bigint, latency_ms integer, last_success_at timestamptz, last_failure_at timestamptz, last_problem text)
language plpgsql stable security definer set search_path = ''
as $$
begin
  perform app.require_staff();
  -- Only problems at the provider count. A refused answer or a wrong request is no outage.
  return query
    select r.provider, count(*), count(*) filter (where r.bad),
      (percentile_cont(0.5) within group (order by r.latency_ms) filter (where r.status = 'succeeded'))::integer,
      max(r.created_at) filter (where r.status = 'succeeded'), max(r.created_at) filter (where r.bad),
      (array_agg(r.error_code order by r.created_at desc) filter (where r.bad))[1]
    from (select a.*, a.status = 'failed' and a.error_code in ('busy', 'unavailable', 'timeout', 'credentials') as bad
          from app.ai_requests a where a.created_at > now() - interval '1 hour' and a.status <> 'started' and not a.simulated) r
    group by r.provider order by r.provider;
end $$;

create function app.platform_database() returns table
  (size_bytes bigint, connections integer, connections_max integer, cache_hits real, longest_seconds integer, blocked integer)
language plpgsql stable security definer set search_path = ''
as $$
begin
  perform app.require_staff();
  return query
    select pg_catalog.pg_database_size(current_database()),
      (select count(*)::integer from pg_catalog.pg_stat_activity a where a.backend_type = 'client backend'),
      current_setting('max_connections')::integer,
      (select (d.blks_hit::float8 / nullif(d.blks_hit + d.blks_read, 0))::real
        from pg_catalog.pg_stat_database d where d.datname = current_database()),
      (select coalesce(max(extract(epoch from now() - a.xact_start)), 0)::integer from pg_catalog.pg_stat_activity a
        where a.usename in ('imboni_api', 'imboni_platform', 'imboni_worker') and a.pid <> pg_backend_pid() and a.state <> 'idle'),
      (select count(*)::integer from pg_catalog.pg_stat_activity a
        where a.usename in ('imboni_api', 'imboni_platform', 'imboni_worker') and a.wait_event_type = 'Lock');
end $$;

-- Two more lines, and since when files wait.
create or replace function app.platform_queues() returns table (name text, waiting bigint, oldest timestamptz)
language plpgsql stable security definer set search_path = ''
as $$
begin
  perform app.require_staff();
  -- Paused work waits on purpose, so it isn't late.
  return query
    select 'ai_work', count(*), min(e.available_at) from app.executions e join app.tenants t on t.id = e.tenant_id and t.status = 'active'
      join app.ai_policies p on p.tenant_id = e.tenant_id and not p.paused
      where e.status = 'queued' and e.available_at <= now() and not (select s.ai_paused from app.platform_settings s)
    union all
    select 'files', count(*), null::timestamptz from app.documents d where d.text_status = 'pending'
    union all
    select 'workflows', count(*), min(r.check_at) from app.workflow_runs r join app.tenants t on t.id = r.tenant_id and t.status = 'active'
      where r.check_at <= now()
    union all
    select 'starts', count(*), min(s.check_at) from app.workflow_starts s join app.tenants t on t.id = s.tenant_id and t.status = 'active'
      where s.check_at <= now()
    union all
    select 'removals', count(*), min(f.created_at) from app.file_removals f;
end $$;

-- Files that no record points to ------------------------------------------------------------------

-- If the database fails while a file is being saved, the file stays behind without a record.
alter table app.file_removals add column bucket text not null default 'documents' check (bucket in ('documents', 'portraits'));

drop function app.engine_claim_file_removal();
create function app.engine_claim_file_removal() returns table (id uuid, storage_key text, bucket text)
language sql security definer set search_path = ''
as $$
  update app.file_removals f set try_at = now() + interval '10 minutes'
  where f.id = (select x.id from app.file_removals x where x.try_at <= now() order by x.try_at limit 1 for update skip locked)
  returning f.id, f.storage_key, f.bucket
$$;

create function app.worker_find_lost_files() returns integer
language plpgsql security definer set search_path = ''
as $$
declare v_found integer;
begin
  -- Looks at every file, so once a day is enough. Null means that it isn't time yet.
  if exists (select from app.worker_jobs where name = 'lost_files' and last_success_at > now() - interval '20 hours') then
    return null;
  end if;
  insert into app.file_removals (tenant_id, storage_key, bucket)
    select t.id, o.name, o.bucket_id from storage.objects o join app.tenants t on t.id::text = split_part(o.name, '/', 1)
    where o.bucket_id in ('documents', 'portraits') and o.created_at < now() - interval '1 day'
      and not exists (select from app.document_versions v where o.bucket_id = 'documents' and v.storage_key = o.name)
      and not exists (select from app.agent_portraits p where o.bucket_id = 'portraits' and p.tenant_id = t.id
        and p.id::text = split_part(o.name, '/', 2))
      and not exists (select from app.file_removals f where f.storage_key = o.name and f.bucket = o.bucket_id)
    limit 500;
  get diagnostics v_found = row_count;
  return v_found;
end $$;

-- Rights -----------------------------------------------------------------------------------------

do $$
declare t text;
begin
  foreach t in array array['service_instances', 'service_minutes', 'service_errors'] loop
    execute format('alter table app.%I enable row level security', t);
    execute format('alter table app.%I force row level security', t);
    execute format('grant select on app.%I to imboni_platform', t);
    execute format('create policy %I on app.%I for select to imboni_platform using ((select app.is_platform_staff()))', t || '_platform', t);
  end loop;
end $$;
revoke all on function app.session_is_open(uuid), app.report_service(text, uuid, jsonb, jsonb, jsonb), app.worker_tidy_measurements(),
  app.services_alive(), app.platform_providers(), app.platform_database(), app.engine_claim_file_removal(),
  app.worker_find_lost_files() from public;
grant execute on function app.session_is_open(uuid) to imboni_api, imboni_platform;
grant execute on function app.report_service(text, uuid, jsonb, jsonb, jsonb) to imboni_api, imboni_platform, imboni_worker;
grant execute on function app.services_alive(), app.platform_providers(), app.platform_database() to imboni_platform;
grant execute on function app.worker_tidy_measurements(), app.worker_find_lost_files(), app.engine_claim_file_removal() to imboni_worker;

-- Found with the load test: work of the last weeks, whatever its status.
create index tasks_created_idx on app.tasks (tenant_id, created_at desc);
