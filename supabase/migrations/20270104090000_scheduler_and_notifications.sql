-- The shared calendar, the shared ledger of everything that runs on a schedule, and notifications
-- with choices and email.
--
-- Schedules are rows here and the engine claims what is due, like all its other work. Supabase Cron
-- isn't used: it only knows one time zone, and a company's local time moves with its clock changes.

-- The working calendar ------------------------------------------------------------------------------

create table app.company_holidays (
  tenant_id uuid not null references app.tenants (id),
  day date not null,
  name text not null check (char_length(btrim(name)) between 1 and 120),
  created_by uuid references app.users (id),
  created_at timestamptz not null default now(),
  primary key (tenant_id, day)
);
create index company_holidays_by_idx on app.company_holidays (created_by);

create function app.is_working_day(p_tenant uuid, p_day date) returns boolean
language sql stable set search_path = ''
as $$
  select extract(isodow from p_day)::smallint = any (c.working_days)
    and not exists (select from app.company_holidays h where h.tenant_id = p_tenant and h.day = p_day)
  from app.company_settings c where c.tenant_id = p_tenant
$$;

-- Schedules -----------------------------------------------------------------------------------------

create table app.schedules (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  -- Only custom ones are edited here. The others follow the settings of their own pages.
  kind text not null check (kind in ('daily_reports', 'weekly_reports', 'information', 'workflow', 'custom')),
  name text not null check (char_length(btrim(name)) between 1 and 200),
  status text not null default 'active' check (status in ('active', 'paused', 'inactive')),
  version integer not null default 1,
  definition jsonb not null,
  workflow_id uuid,
  -- Who a custom schedule works for, with the rights that person has at that moment.
  owner_id uuid references app.users (id),
  agent_id uuid,
  event_kind text,
  next_at timestamptz,
  -- When the engine looks at it. Also set when the calendar changed and the next time has to be worked out again.
  check_at timestamptz,
  replan boolean not null default false,
  pause_reason text not null default '' check (char_length(pause_reason) <= 500),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (tenant_id, id),
  check ((kind = 'workflow') = (workflow_id is not null)),
  check ((kind = 'custom') = (owner_id is not null)),
  foreign key (tenant_id, workflow_id) references app.workflows (tenant_id, id),
  foreign key (tenant_id, agent_id) references app.agents (tenant_id, id)
);
create unique index schedules_built_in_idx on app.schedules (tenant_id, kind) where kind not in ('workflow', 'custom');
create unique index schedules_workflow_idx on app.schedules (tenant_id, workflow_id) where workflow_id is not null;
create index schedules_queue_idx on app.schedules (check_at) where check_at is not null;
create index schedules_event_idx on app.schedules (tenant_id, event_kind) where event_kind is not null;
create index schedules_agent_idx on app.schedules (tenant_id, agent_id) where agent_id is not null;
create index schedules_owner_idx on app.schedules (owner_id) where owner_id is not null;
create trigger schedules_touch before update on app.schedules for each row execute function app.touch_updated_at();

create table app.schedule_versions (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  schedule_id uuid not null,
  number integer not null,
  name text not null,
  definition jsonb not null,
  created_by uuid references app.users (id),
  created_at timestamptz not null default now(),
  unique (schedule_id, number),
  foreign key (tenant_id, schedule_id) references app.schedules (tenant_id, id)
);
create index schedule_versions_schedule_idx on app.schedule_versions (tenant_id, schedule_id);
create index schedule_versions_by_idx on app.schedule_versions (created_by);

create table app.schedule_runs (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  schedule_id uuid not null,
  version integer not null,
  started_by text not null check (started_by in ('schedule', 'event', 'person')),
  agent_id uuid,
  timezone text not null,
  due_at timestamptz not null,
  started_at timestamptz,
  finished_at timestamptz,
  status text not null check (status in
    ('waiting', 'running', 'retrying', 'succeeded', 'failed', 'skipped', 'missed', 'cancelled')),
  retries smallint not null default 0,
  error text not null default '' check (char_length(error) <= 500),
  result text not null default '' check (char_length(result) <= 500),
  -- What an event was about.
  subject_id uuid,
  report_round_id uuid,
  workflow_start_id uuid,
  workflow_run_id uuid,
  task_id uuid,
  execution_id uuid,
  report_id uuid,
  check_at timestamptz,
  created_at timestamptz not null default now(),
  unique (tenant_id, id),
  check ((status in ('succeeded', 'failed', 'skipped', 'missed', 'cancelled')) = (finished_at is not null)),
  check (finished_at is null or check_at is null),
  foreign key (tenant_id, schedule_id) references app.schedules (tenant_id, id),
  foreign key (tenant_id, agent_id) references app.agents (tenant_id, id),
  foreign key (tenant_id, report_round_id) references app.report_rounds (tenant_id, id),
  foreign key (tenant_id, workflow_run_id) references app.workflow_runs (tenant_id, id),
  foreign key (tenant_id, task_id) references app.tasks (tenant_id, id),
  foreign key (tenant_id, execution_id) references app.executions (tenant_id, id),
  foreign key (workflow_start_id) references app.workflow_starts (id) on delete set null
);
-- One moment of a schedule can have one execution, whatever happens to the engine.
create unique index schedule_runs_once_idx on app.schedule_runs (schedule_id, due_at) where started_by = 'schedule';
create unique index schedule_runs_round_idx on app.schedule_runs (tenant_id, report_round_id) where report_round_id is not null;
create unique index schedule_runs_start_idx on app.schedule_runs (workflow_start_id) where workflow_start_id is not null;
create index schedule_runs_list_idx on app.schedule_runs (tenant_id, due_at desc);
create index schedule_runs_schedule_idx on app.schedule_runs (tenant_id, schedule_id, due_at desc);
create index schedule_runs_queue_idx on app.schedule_runs (check_at) where check_at is not null;
create index schedule_runs_workflow_run_idx on app.schedule_runs (tenant_id, workflow_run_id) where workflow_run_id is not null;
create index schedule_runs_task_idx on app.schedule_runs (tenant_id, task_id) where task_id is not null;
create index schedule_runs_execution_idx on app.schedule_runs (tenant_id, execution_id) where execution_id is not null;
create index schedule_runs_agent_idx on app.schedule_runs (tenant_id, agent_id) where agent_id is not null;

create table app.schedule_run_logs (
  id bigint generated always as identity primary key,
  tenant_id uuid not null references app.tenants (id),
  run_id uuid not null,
  status text not null,
  message text not null default '' check (char_length(message) <= 600),
  created_at timestamptz not null default clock_timestamp(),
  foreign key (tenant_id, run_id) references app.schedule_runs (tenant_id, id)
);
create index schedule_run_logs_run_idx on app.schedule_run_logs (tenant_id, run_id, id);

-- A task that a schedule made never sets off another schedule.
alter table app.tasks add column schedule_run_id uuid,
  add foreign key (tenant_id, schedule_run_id) references app.schedule_runs (tenant_id, id);
create index tasks_schedule_run_idx on app.tasks (tenant_id, schedule_run_id) where schedule_run_id is not null;

create function app.log_schedule_run() returns trigger
language plpgsql set search_path = ''
as $$
begin
  if tg_op = 'UPDATE' and new.status = old.status and new.retries = old.retries then return null; end if;
  insert into app.schedule_run_logs (tenant_id, run_id, status, message)
  values (new.tenant_id, new.id, new.status, case when new.status = 'retrying'
    then left('Try ' || new.retries || ' failed: ' || new.error, 600) else coalesce(nullif(new.error, ''), new.result) end);
  return null;
end $$;
create trigger schedule_runs_log after insert or update on app.schedule_runs for each row execute function app.log_schedule_run();

-- The built-in schedules follow their settings ---------------------------------------------------------

create function app.save_schedule(p_tenant uuid, p_kind text, p_workflow uuid, p_name text, p_active boolean,
  p_definition jsonb) returns void
language plpgsql security definer set search_path = ''
as $$
declare v app.schedules;
begin
  select * into v from app.schedules s where s.tenant_id = p_tenant and s.kind = p_kind
    and s.workflow_id is not distinct from p_workflow for update;
  if v.id is null then
    insert into app.schedules (tenant_id, kind, workflow_id, name, status, definition)
    values (p_tenant, p_kind, p_workflow, p_name, case when p_active then 'active' else 'inactive' end, p_definition)
    returning * into v;
  elsif v.definition is distinct from p_definition then
    update app.schedules set definition = p_definition, name = p_name, version = version + 1,
      status = case when p_active then 'active' else 'inactive' end where id = v.id returning * into v;
  else
    update app.schedules set name = p_name, status = case when p_active then 'active' else 'inactive' end where id = v.id;
    return;
  end if;
  insert into app.schedule_versions (tenant_id, schedule_id, number, name, definition, created_by)
  values (p_tenant, v.id, v.version, p_name, p_definition, app.current_user_id());
end $$;

create function app.follow_settings() returns trigger
language plpgsql security definer set search_path = ''
as $$
begin
  if tg_table_name = 'daily_report_settings' then
    perform app.save_schedule(new.tenant_id, 'daily_reports', null, 'Daily department reports', new.enabled,
      jsonb_build_object('at', to_char(new.report_time, 'HH24:MI'), 'days', new.days, 'grace_minutes', new.grace_minutes));
  elsif tg_table_name = 'weekly_report_settings' then
    perform app.save_schedule(new.tenant_id, 'weekly_reports', null, 'Weekly Executive Report', new.enabled,
      jsonb_build_object('at', to_char(new.report_time, 'HH24:MI'), 'days', array[new.weekday],
        'consolidate_at', to_char(new.consolidate_time, 'HH24:MI'), 'deliver_at', to_char(new.deliver_time, 'HH24:MI')));
  elsif tg_table_name = 'information_settings' then
    perform app.save_schedule(new.tenant_id, 'information', null, 'Information requests and reminders', new.enabled,
      jsonb_build_object('most_per_day', new.most_per_day, 'due_days', new.due_days, 'remind_every_days', new.remind_every_days,
        'escalate_after_days', new.escalate_after_days, 'escalate_to', new.escalate_to));
  elsif new.trigger in ('schedule', 'event') or exists (select from app.schedules s
      where s.tenant_id = new.tenant_id and s.workflow_id = new.id) then
    perform app.save_schedule(new.tenant_id, 'workflow', new.id, new.name,
      new.status = 'active' and new.trigger in ('schedule', 'event'),
      jsonb_build_object('workflow_version', (select v.number from app.workflow_versions v where v.id = new.active_version_id),
        'event', new.event_kind, 'schedule', (select n.node from app.workflow_versions v
          cross join lateral jsonb_array_elements(v.graph -> 'nodes') n (node)
          where v.id = new.active_version_id and n.node ->> 'type' = 'schedule' limit 1)));
  end if;
  return null;
end $$;
create trigger daily_report_settings_schedule after insert or update on app.daily_report_settings
  for each row execute function app.follow_settings();
create trigger weekly_report_settings_schedule after insert or update on app.weekly_report_settings
  for each row execute function app.follow_settings();
create trigger information_settings_schedule after insert or update of enabled, most_per_day, due_days, remind_every_days,
  escalate_after_days, escalate_to on app.information_settings for each row execute function app.follow_settings();
create trigger workflows_schedule after update of status, active_version_id, name on app.workflows
  for each row execute function app.follow_settings();
-- For companies that are here already.
update app.daily_report_settings set enabled = enabled;
update app.weekly_report_settings set enabled = enabled;
update app.information_settings set enabled = enabled;
update app.workflows set status = status where trigger in ('schedule', 'event');

-- Another calendar means other next times.
create function app.calendar_changed() returns trigger
language plpgsql security definer set search_path = ''
as $$
begin
  update app.schedules set replan = true, check_at = now()
  where tenant_id = coalesce(new.tenant_id, old.tenant_id) and status = 'active' and kind in ('workflow', 'custom')
    and event_kind is null;
  return null;
end $$;
create trigger company_settings_calendar after update on app.company_settings for each row
  when (old.timezone <> new.timezone or old.working_days <> new.working_days) execute function app.calendar_changed();
create trigger company_holidays_calendar after insert or delete on app.company_holidays
  for each row execute function app.calendar_changed();

-- What the built-in schedules did ------------------------------------------------------------------------

create function app.note_report_round() returns trigger
language plpgsql security definer set search_path = ''
as $$
declare v_said text; v_done boolean;
begin
  if tg_op = 'INSERT' then
    insert into app.schedule_runs (tenant_id, schedule_id, version, started_by, timezone, due_at, started_at, status, report_round_id)
    select new.tenant_id, s.id, s.version, 'schedule', new.timezone, new.opens_at, now(), 'running', new.id
    from app.schedules s where s.tenant_id = new.tenant_id
      and s.kind = case new.period when 'day' then 'daily_reports' else 'weekly_reports' end
    on conflict do nothing;
    return null;
  end if;
  if new.closed_at is null then
    -- It was claimed again after a failure.
    update app.schedule_runs set status = 'running' where tenant_id = new.tenant_id and report_round_id = new.id and status = 'retrying';
    return null;
  end if;
  v_done := new.period = 'day' or new.delivered_at is not null;
  select count(*) filter (where d.status = 'submitted') || ' of ' || count(*) || ' departments reported' into v_said
  from app.daily_reports d where d.tenant_id = new.tenant_id and d.round_id = new.id and d.kind = 'department';
  update app.schedule_runs set status = case when v_done then 'succeeded' else 'failed' end, result = v_said,
    error = case when v_done then '' else 'The Chief of Staff''s report is missing.' end, finished_at = now()
  where tenant_id = new.tenant_id and report_round_id = new.id and status not in ('succeeded', 'cancelled')
    and (v_done or status <> 'failed');
  return null;
end $$;
create trigger report_rounds_opened after insert on app.report_rounds for each row when (new.opened_by is null)
  execute function app.note_report_round();
create trigger report_rounds_moved after update on app.report_rounds for each row when (new.opened_by is null)
  execute function app.note_report_round();

create function app.note_workflow_start() returns trigger
language plpgsql security definer set search_path = ''
as $$
begin
  if tg_op = 'DELETE' then
    update app.schedule_runs set status = 'skipped', finished_at = now(), error = 'The workflow was switched off or changed.'
    where workflow_start_id = old.id and finished_at is null;
    return old;
  end if;
  insert into app.schedule_runs (tenant_id, schedule_id, version, started_by, timezone, due_at, started_at, status,
    workflow_start_id, workflow_run_id, subject_id, finished_at, error)
  select new.tenant_id, s.id, s.version, new.kind, c.timezone, new.due_at, now(),
    case new.status when 'started' then 'running' else 'skipped' end, new.id, new.run_id, new.subject_id,
    case new.status when 'skipped' then now() end, new.reason
  from app.schedules s join app.company_settings c on c.tenant_id = s.tenant_id
  where s.tenant_id = new.tenant_id and s.workflow_id = new.workflow_id
  on conflict (workflow_start_id) where workflow_start_id is not null do update set status = excluded.status,
    workflow_run_id = excluded.workflow_run_id, finished_at = excluded.finished_at, error = excluded.error;
  return null;
end $$;
create trigger workflow_starts_used after update of status on app.workflow_starts for each row
  when (old.status = 'waiting' and new.status <> 'waiting') execute function app.note_workflow_start();
create trigger workflow_starts_dropped before delete on app.workflow_starts for each row execute function app.note_workflow_start();

create function app.note_workflow_run() returns trigger
language plpgsql security definer set search_path = ''
as $$
begin
  update app.schedule_runs set status = case when new.status in ('running', 'paused') then 'running' else new.status end,
    finished_at = new.finished_at, error = case new.status when 'succeeded' then '' else left(new.message, 500) end,
    result = case new.status when 'succeeded' then left(new.message, 500) else '' end
  where tenant_id = new.tenant_id and workflow_run_id = new.id;
  return null;
end $$;
create trigger workflow_runs_schedule after update of status on app.workflow_runs for each row
  when (old.status <> new.status and new.started_by in ('schedule', 'event')) execute function app.note_workflow_run();

-- A custom schedule waits for the work it started.
create function app.wake_schedule_run() returns trigger
language plpgsql security definer set search_path = ''
as $$
begin
  update app.schedule_runs set check_at = now() where tenant_id = new.tenant_id and execution_id = new.id and finished_at is null;
  return null;
end $$;
create trigger executions_schedule after update of status on app.executions for each row
  when (old.finished_at is null and new.finished_at is not null) execute function app.wake_schedule_run();

-- Events also set off custom schedules. At most 60 an hour for each, so that nothing can run wild.
create or replace function app.queue_workflow_starts(p_tenant uuid, p_event text, p_subject uuid, p_source uuid) returns void
language sql set search_path = ''
as $$
  insert into app.workflow_starts (tenant_id, workflow_id, kind, subject_id, source_run_id, check_at)
  select p_tenant, w.id, 'event', p_subject, p_source, now()
  from app.workflows w where w.tenant_id = p_tenant and w.status = 'active' and w.event_kind = p_event;
  insert into app.schedule_runs (tenant_id, schedule_id, version, started_by, agent_id, timezone, due_at, status, subject_id,
    check_at, finished_at, error)
  select p_tenant, s.id, s.version, 'event', s.agent_id, c.timezone, now(), case when l.n < 60 then 'waiting' else 'skipped' end,
    p_subject, case when l.n < 60 then now() end, case when l.n >= 60 then now() end,
    case when l.n >= 60 then 'This happened more than 60 times in an hour. The rest is left out.' else '' end
  from app.schedules s join app.company_settings c on c.tenant_id = s.tenant_id
    cross join lateral (select count(*) as n from app.schedule_runs r where r.tenant_id = p_tenant and r.schedule_id = s.id
      and r.started_by = 'event' and r.created_at > now() - interval '1 hour') l
  where s.tenant_id = p_tenant and s.kind = 'custom' and s.status = 'active' and s.event_kind = p_event and l.n <= 60
    and p_source is null
    and not exists (select from app.tasks t where t.tenant_id = p_tenant and t.id = p_subject and t.schedule_run_id is not null);
$$;

-- Days off have no daily reports. The next report goes back to the last one, so nothing is lost.
create or replace function app.engine_open_report_rounds() returns integer
language plpgsql security definer set search_path = ''
as $$
declare v_count integer;
begin
  -- What is due comes first: this looks at every company, and hardly any has something due.
  with due as materialized (
    select s.tenant_id, d.day, c.timezone, d.opens_at, d.opens_at + make_interval(mins => s.grace_minutes) as closes_at
    from app.daily_report_settings s join app.company_settings c on c.tenant_id = s.tenant_id
      cross join lateral app.report_days_due(c.timezone, s.report_time, s.days, s.counts_from, now()) d
    where s.enabled
      and not exists (select from app.company_holidays h where h.tenant_id = s.tenant_id and h.day = d.day)
      and not exists (select from app.report_rounds r
        where r.tenant_id = s.tenant_id and r.period = 'day' and r.report_date = d.day)
  )
  insert into app.report_rounds (tenant_id, report_date, timezone, requested_for, opens_at, closes_at)
  select d.tenant_id, d.day, d.timezone, w.who, d.opens_at, d.closes_at
  from due d join app.tenants t on t.id = d.tenant_id and t.status = 'active'
    cross join lateral (select app.report_recipient(t.id) as who) w
  -- A company without a working AI employee in a department has nobody to ask.
  where exists (select from app.agents a join app.departments p on p.id = a.department_id and p.status = 'active'
      where a.tenant_id = t.id and a.status = 'active' and a.created_at < d.opens_at)
    and w.who is not null
  limit 200
  on conflict do nothing;
  get diagnostics v_count = row_count;
  return v_count;
end $$;

-- Reports that are too old to be made afterwards, because the engine stood still for days. Once an hour.
create function app.engine_note_missed(p_now boolean default false) returns integer
language plpgsql security definer set search_path = ''
as $$
declare v_count integer;
begin
  if not p_now and extract(minute from now()) >= 2 then return 0; end if;
  insert into app.schedule_runs (tenant_id, schedule_id, version, started_by, timezone, due_at, status, finished_at, error)
  select s.tenant_id, s.id, s.version, 'schedule', c.timezone, x.at, 'missed', now(),
    'Imboni''s engine stood still at this time, and for too long afterwards to make up for it.'
  from app.schedules s join app.company_settings c on c.tenant_id = s.tenant_id
    join app.tenants t on t.id = s.tenant_id and t.status = 'active'
    left join app.daily_report_settings d on d.tenant_id = s.tenant_id and s.kind = 'daily_reports'
    left join app.weekly_report_settings w on w.tenant_id = s.tenant_id and s.kind = 'weekly_reports'
    cross join lateral (
      select g::date as day, (g::date + coalesce(d.report_time, w.report_time)) at time zone c.timezone as at
      from generate_series((now() at time zone c.timezone)::date - 21,
        (now() at time zone c.timezone)::date - case s.kind when 'daily_reports' then 4 else 7 end, interval '1 day') g) x
  where s.kind in ('daily_reports', 'weekly_reports') and s.status = 'active'
    and extract(isodow from x.day)::smallint = any (coalesce(d.days, array[w.weekday]))
    and x.at >= coalesce(d.counts_from, w.counts_from)
    and (s.kind = 'weekly_reports' or not exists (select from app.company_holidays h where h.tenant_id = s.tenant_id and h.day = x.day))
    and not exists (select from app.report_rounds r where r.tenant_id = s.tenant_id
      and r.period = case s.kind when 'daily_reports' then 'day' else 'week' end and not r.early
      and r.report_date = case when s.kind = 'weekly_reports' and w.weekday = 1 then x.day - 1 else x.day end)
    and exists (select from app.agents a join app.departments p on p.id = a.department_id and p.status = 'active'
      where a.tenant_id = s.tenant_id and a.status = 'active' and a.created_at < x.at)
  limit 500 on conflict do nothing;
  get diagnostics v_count = row_count;
  return v_count;
end $$;

-- What the engine may do before it has a company context -----------------------------------------------------

create function app.engine_claim_schedule() returns table (schedule_id uuid, tenant_id uuid, user_id uuid)
language sql security definer set search_path = ''
as $$
  update app.schedules x set check_at = now() + interval '2 minutes'
  where x.id = (
    select s.id from app.schedules s join app.tenants t on t.id = s.tenant_id and t.status = 'active'
    where s.check_at <= now() and s.status = 'active' order by s.check_at limit 1 for update of s skip locked)
  returning x.id, x.tenant_id, coalesce(x.owner_id, (select w.activated_by from app.workflows w where w.id = x.workflow_id))
$$;

create function app.engine_claim_schedule_run() returns table (run_id uuid, tenant_id uuid, user_id uuid)
language sql security definer set search_path = ''
as $$
  update app.schedule_runs x set check_at = now() + interval '2 minutes' from app.schedules o
  where o.id = x.schedule_id and x.id = (
    select r.id from app.schedule_runs r join app.tenants t on t.id = r.tenant_id and t.status = 'active'
    where r.check_at <= now() order by r.check_at limit 1 for update of r skip locked)
  returning x.id, x.tenant_id, o.owner_id
$$;

-- Notifications ------------------------------------------------------------------------------------------------

-- The same list for everyone: what each kind of news is about.
create table app.notification_kinds (
  kind text primary key,
  category text not null check (category in
    ('messages', 'decisions', 'tasks', 'documents', 'reports', 'failures', 'escalations', 'account'))
);
insert into app.notification_kinds values
  ('chief_replied', 'messages'), ('chief_question', 'messages'), ('agent_message', 'messages'), ('task_commented', 'messages'),
  ('workflow_message', 'messages'),
  ('plan_ready', 'decisions'), ('run_waiting', 'decisions'), ('workflow_waiting', 'decisions'), ('task_review', 'decisions'),
  ('task_reviewed', 'decisions'), ('approval_needed', 'decisions'), ('approval_decided', 'decisions'),
  ('task_assigned', 'tasks'), ('run_succeeded', 'tasks'),
  ('information_needed', 'documents'), ('information_reminder', 'documents'), ('information_to_check', 'documents'),
  ('information_back', 'documents'),
  ('report_ready', 'reports'), ('daily_reports', 'reports'), ('weekly_report', 'reports'), ('custom_report', 'reports'),
  ('run_failed', 'failures'), ('run_needs_person', 'failures'), ('workflow_failed', 'failures'), ('issue_raised', 'failures'),
  ('harmful_file', 'failures'), ('schedule_failed', 'failures'), ('agents_attention', 'failures'),
  ('task_overdue', 'escalations'), ('task_escalated', 'escalations'), ('information_escalated', 'escalations'),
  ('billing', 'account'), ('support', 'account');

alter table app.notifications
  drop constraint notifications_kind_check,
  add foreign key (kind) references app.notification_kinds (kind),
  add column channel_id uuid, add column approval_id uuid, add column schedule_run_id uuid, add column report_id uuid,
  -- What the person chose. Without "in the app" it is only in the emails.
  add column in_app boolean not null default true,
  add column email text check (email in ('now', 'daily')),
  add column email_id uuid,
  add foreign key (tenant_id, channel_id) references app.channels (tenant_id, id),
  add foreign key (tenant_id, approval_id) references app.approvals (tenant_id, id),
  add foreign key (tenant_id, schedule_run_id) references app.schedule_runs (tenant_id, id),
  drop constraint notifications_check,
  add constraint notifications_check check (kind in ('billing', 'support', 'harmful_file', 'daily_reports', 'weekly_report')
    or num_nonnulls(execution_id, initiative_id, task_id, workflow_run_id, information_request_id, channel_id, approval_id,
      schedule_run_id) > 0);
create index notifications_channel_idx on app.notifications (tenant_id, channel_id) where channel_id is not null;
create index notifications_approval_idx on app.notifications (tenant_id, approval_id) where approval_id is not null;
create index notifications_schedule_run_idx on app.notifications (tenant_id, schedule_run_id) where schedule_run_id is not null;
create index notifications_kind_idx on app.notifications (kind);

create table app.notification_settings (
  tenant_id uuid primary key references app.tenants (id),
  email_enabled boolean not null default false,
  connection_id uuid,
  -- When the daily summary goes out, in the company's own time.
  daily_at time not null default '08:00',
  updated_at timestamptz not null default now(),
  check (not email_enabled or connection_id is not null),
  foreign key (tenant_id, connection_id) references app.integration_connections (tenant_id, id)
);
create index notification_settings_connection_idx on app.notification_settings (tenant_id, connection_id);
insert into app.notification_settings (tenant_id) select id from app.tenants;
create function app.add_notification_settings() returns trigger
language plpgsql security definer set search_path = ''
as $$ begin insert into app.notification_settings (tenant_id) values (new.id); return null; end $$;
create trigger tenants_notification_settings after insert on app.tenants for each row execute function app.add_notification_settings();
create trigger notification_settings_touch before update on app.notification_settings for each row execute function app.touch_updated_at();

-- The company's rule for a kind of news. Without one: in the app, no email, and everyone may choose.
create table app.notification_policies (
  tenant_id uuid not null references app.tenants (id),
  category text not null,
  email text not null check (email in ('off', 'now', 'daily')),
  required boolean not null default false,
  primary key (tenant_id, category)
);

create table app.notification_preferences (
  tenant_id uuid not null references app.tenants (id),
  user_id uuid not null references app.users (id),
  category text not null,
  in_app boolean not null,
  email text not null check (email in ('off', 'now', 'daily')),
  primary key (tenant_id, user_id, category)
);
create index notification_preferences_user_idx on app.notification_preferences (user_id);

-- One row for each email. A summary has a day, any other email one notification.
create table app.notification_emails (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  user_id uuid not null references app.users (id),
  notification_id uuid unique references app.notifications (id) on delete cascade,
  summary_of date,
  -- unknown: the service didn't say whether it went out, and asking again could send it twice.
  status text not null default 'waiting' check (status in ('waiting', 'sending', 'sent', 'failed', 'skipped', 'unknown')),
  attempts smallint not null default 0,
  check_at timestamptz,
  error text not null default '' check (char_length(error) <= 500),
  simulated boolean not null default false,
  sent_at timestamptz,
  created_at timestamptz not null default now(),
  unique (tenant_id, id),
  unique (tenant_id, user_id, summary_of),
  check (num_nonnulls(notification_id, summary_of) = 1),
  check ((status in ('waiting', 'sending')) = (check_at is not null)),
  check ((status = 'sent') = (sent_at is not null))
);
create index notification_emails_list_idx on app.notification_emails (tenant_id, created_at desc);
create index notification_emails_queue_idx on app.notification_emails (check_at) where check_at is not null;
create index notification_emails_user_idx on app.notification_emails (user_id);
alter table app.notifications add foreign key (email_id) references app.notification_emails (id);
create index notifications_email_idx on app.notifications (email_id) where email_id is not null;

-- Every notification comes through here, whoever writes it: the API, the engine or the database itself.
create function app.choose_delivery() returns trigger
language plpgsql security definer set search_path = ''
as $$
declare v_email text; v_in_app boolean;
begin
  new.schedule_run_id := coalesce(new.schedule_run_id, nullif(current_setting('app.schedule_run_id', true), '')::uuid);
  if new.schedule_run_id is null and num_nonnulls(new.execution_id, new.workflow_run_id) > 0 then
    select r.id into new.schedule_run_id from app.schedule_runs r where r.tenant_id = new.tenant_id
      and (r.execution_id = new.execution_id or r.workflow_run_id = new.workflow_run_id) limit 1;
  end if;
  select case when o.required then o.email else coalesce(p.email, o.email, 'off') end,
    coalesce(o.required, false) or coalesce(p.in_app, true)
  into v_email, v_in_app
  from app.notification_kinds k
    left join app.notification_policies o on o.tenant_id = new.tenant_id and o.category = k.category
    left join app.notification_preferences p on p.tenant_id = new.tenant_id and p.user_id = new.user_id and p.category = k.category
  where k.kind = new.kind;
  if v_email = 'off' or not exists (select from app.notification_settings s where s.tenant_id = new.tenant_id and s.email_enabled) then
    v_email := null;
  end if;
  new.email := v_email;
  new.in_app := coalesce(v_in_app, true);
  return new;
end $$;
create trigger notifications_choose before insert on app.notifications for each row execute function app.choose_delivery();

create function app.queue_notification_email() returns trigger
language plpgsql security definer set search_path = ''
as $$
begin
  if new.email = 'now' then
    insert into app.notification_emails (tenant_id, user_id, notification_id, check_at) values (new.tenant_id, new.user_id, new.id, now());
  else
    insert into app.notification_emails (tenant_id, user_id, summary_of, check_at)
    select new.tenant_id, new.user_id, x.day, (x.day + s.daily_at) at time zone c.timezone
    from app.notification_settings s join app.company_settings c on c.tenant_id = s.tenant_id
      cross join lateral (select (now() at time zone c.timezone)::date
        + case when ((now() at time zone c.timezone)::date + s.daily_at) at time zone c.timezone > now()
          -- The hour can have been changed after today's went out.
          and not exists (select from app.notification_emails e where e.tenant_id = new.tenant_id and e.user_id = new.user_id
            and e.summary_of = (now() at time zone c.timezone)::date and e.status <> 'waiting') then 0 else 1 end as day) x
    where s.tenant_id = new.tenant_id on conflict do nothing;
  end if;
  return null;
end $$;
create trigger notifications_email after insert on app.notifications for each row when (new.email is not null)
  execute function app.queue_notification_email();

-- Found while still "sending": the engine stopped in the middle, so it may have gone out.
create function app.engine_claim_email() returns table (email_id uuid, tenant_id uuid, user_id uuid, interrupted boolean)
language sql security definer set search_path = ''
as $$
  with next as (
    select e.id, e.status from app.notification_emails e join app.tenants t on t.id = e.tenant_id and t.status = 'active'
    where e.check_at <= now() order by e.check_at limit 1 for update of e skip locked)
  update app.notification_emails x set status = 'sending', attempts = x.attempts + 1, check_at = now() + interval '3 minutes'
  from next n where x.id = n.id returning x.id, x.tenant_id, x.user_id, n.status = 'sending'
$$;

-- After a failure ------------------------------------------------------------------------------------

alter table app.schedule_runs add foreign key (tenant_id, report_id) references app.reports (tenant_id, id);
alter table app.notifications add foreign key (tenant_id, report_id) references app.reports (tenant_id, id);
create index schedule_runs_report_idx on app.schedule_runs (tenant_id, report_id) where report_id is not null;
create index notifications_report_idx on app.notifications (tenant_id, report_id) where report_id is not null;

-- How long to wait before the next try.
create function app.schedule_wait(p_tries integer) returns interval
language sql immutable set search_path = ''
as $$ select make_interval(mins => (array[2, 10, 30, 60])[least(greatest(p_tries, 1), 4)]) $$;

-- The engine tells this after something broke and its own transaction was undone. Exactly one of a
-- day or week of reports, a company's look for missing information, or one custom execution.
create function app.engine_note_schedule_failure(p_round uuid, p_information uuid, p_run uuid, p_error text) returns void
language plpgsql security definer set search_path = ''
as $$
declare v app.schedule_runs; v_most integer; v_error text := left(p_error, 500);
begin
  if p_round is not null then
    update app.schedule_runs set status = 'retrying', retries = retries + 1, error = v_error
    where report_round_id = p_round and finished_at is null;
  elsif p_information is not null then
    insert into app.schedule_runs (tenant_id, schedule_id, version, started_by, timezone, due_at, started_at, status, retries, error)
    select s.tenant_id, s.id, s.version, 'schedule', c.timezone, x.at, now(), 'retrying', 1, v_error
    from app.schedules s join app.company_settings c on c.tenant_id = s.tenant_id
      cross join lateral (select ((now() at time zone c.timezone)::date + c.work_start) at time zone c.timezone as at) x
    where s.tenant_id = p_information and s.kind = 'information' and s.status = 'active' and x.at <= now()
      and app.is_working_day(s.tenant_id, (now() at time zone c.timezone)::date)
    on conflict (schedule_id, due_at) where started_by = 'schedule' do update
      set status = 'retrying', retries = app.schedule_runs.retries + 1, error = excluded.error
      where app.schedule_runs.finished_at is null;
  else
    select * into v from app.schedule_runs r where r.id = p_run and r.finished_at is null for update;
    if v.id is null then return; end if;
    select (x.definition ->> 'max_retries')::integer into v_most from app.schedule_versions x
    where x.schedule_id = v.schedule_id and x.number = v.version;
    if v.retries < coalesce(v_most, 0) then
      update app.schedule_runs set status = 'retrying', retries = retries + 1, error = v_error,
        check_at = now() + app.schedule_wait(v.retries + 1) where id = v.id;
    else
      update app.schedule_runs set status = 'failed', finished_at = now(), check_at = null, error = v_error where id = v.id;
      insert into app.notifications (tenant_id, user_id, kind, title, schedule_run_id)
      select v.tenant_id, s.owner_id, 'schedule_failed', left('Failed: ' || s.name, 300), v.id from app.schedules s where s.id = v.schedule_id;
    end if;
  end if;
end $$;
revoke all on function app.schedule_wait(integer), app.engine_note_schedule_failure(uuid, uuid, uuid, text) from public;
grant execute on function app.schedule_wait(integer) to imboni_api;
grant execute on function app.engine_note_schedule_failure(uuid, uuid, uuid, text) to imboni_worker;
grant update (version, timezone) on app.schedule_runs to imboni_api;

-- Who was told is between Imboni and that person. Others may see how many, and whether it arrived.
create function app.schedule_delivery(p_tenant uuid, p_run uuid) returns jsonb
language sql stable security definer set search_path = ''
as $$
  select jsonb_build_object('told', count(distinct n.id),
    'emails_waiting', count(distinct n.id) filter (where e.status in ('waiting', 'sending') or (n.email = 'daily' and e.id is null)),
    'emails_sent', count(distinct n.id) filter (where e.status = 'sent'),
    'emails_failed', count(distinct n.id) filter (where e.status in ('failed', 'unknown')))
  from app.notifications n left join app.notification_emails e on e.notification_id = n.id or e.id = n.email_id
  where n.tenant_id = p_tenant and n.tenant_id = app.current_tenant_id() and n.schedule_run_id = p_run
$$;
create function app.notification_category(p_tenant uuid, p_notification uuid) returns text
language sql stable security definer set search_path = ''
as $$
  select k.category from app.notifications n join app.notification_kinds k on k.kind = n.kind
  where n.tenant_id = p_tenant and n.tenant_id = app.current_tenant_id() and n.id = p_notification
$$;
revoke all on function app.schedule_delivery(uuid, uuid), app.notification_category(uuid, uuid) from public;
grant execute on function app.schedule_delivery(uuid, uuid), app.notification_category(uuid, uuid) to imboni_api;

create function app.has_unread(p_tenant uuid, p_user uuid, p_channel uuid) returns boolean
language sql stable security definer set search_path = ''
as $$
  select exists (select from app.notifications n where n.tenant_id = p_tenant and n.tenant_id = app.current_tenant_id()
    and n.user_id = p_user and n.channel_id = p_channel and n.read_at is null)
$$;
revoke all on function app.has_unread(uuid, uuid, uuid) from public;
grant execute on function app.has_unread(uuid, uuid, uuid) to imboni_api;

-- For platform administrators: numbers only ------------------------------------------------------------------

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
    select 'schedules', count(*), min(x.check_at) from (
      select s.tenant_id, s.check_at from app.schedules s where s.status = 'active' and s.check_at <= now()
      union all select r.tenant_id, r.check_at from app.schedule_runs r where r.check_at <= now()) x
      join app.tenants t on t.id = x.tenant_id and t.status = 'active'
    union all
    select 'emails', count(*), min(e.check_at) from app.notification_emails e join app.tenants t on t.id = e.tenant_id and t.status = 'active'
      where e.check_at <= now()
    union all
    select 'removals', count(*), min(f.created_at) from app.file_removals f;
end $$;

create function app.platform_schedules() returns table (succeeded bigint, retrying bigint, failed bigint, missed bigint, emails_failed bigint)
language plpgsql stable security definer set search_path = ''
as $$
begin
  perform app.require_staff();
  return query select count(*) filter (where r.status = 'succeeded'), count(*) filter (where r.status = 'retrying'),
      count(*) filter (where r.status = 'failed'), count(*) filter (where r.status = 'missed'),
      (select count(*) from app.notification_emails e where e.status in ('failed', 'unknown') and e.created_at > now() - interval '1 day')
    from app.schedule_runs r where r.created_at > now() - interval '1 day';
end $$;

-- Isolation ---------------------------------------------------------------------------------------------------

do $$
declare t text;
begin
  foreach t in array array['company_holidays', 'schedules', 'schedule_versions', 'schedule_runs', 'schedule_run_logs',
    'notification_settings', 'notification_policies', 'notification_emails'] loop
    execute format('alter table app.%I enable row level security', t);
    execute format('alter table app.%I force row level security', t);
    execute format('create policy %I on app.%I for all to imboni_api using (tenant_id = app.current_tenant_id())'
      ' with check (tenant_id = app.current_tenant_id())', t || '_tenant', t);
  end loop;
end $$;
alter table app.notification_preferences enable row level security;
alter table app.notification_preferences force row level security;
create policy notification_preferences_mine on app.notification_preferences for all to imboni_api
  using (tenant_id = app.current_tenant_id() and user_id = app.current_user_id())
  with check (tenant_id = app.current_tenant_id() and user_id = app.current_user_id());
alter table app.notification_kinds enable row level security;
alter table app.notification_kinds force row level security;
create policy notification_kinds_read on app.notification_kinds for select to imboni_api using (true);

grant select, insert, delete on app.company_holidays to imboni_api;
grant select, insert, update (name, status, version, definition, owner_id, agent_id, event_kind, next_at, check_at, replan, pause_reason)
  on app.schedules to imboni_api;
grant select, insert on app.schedule_versions, app.schedule_run_logs to imboni_api;
grant select, insert, update (status, started_at, finished_at, retries, error, result, task_id, execution_id, report_id, check_at)
  on app.schedule_runs to imboni_api;
grant insert (schedule_run_id) on app.tasks to imboni_api;
grant select, update (email_enabled, connection_id, daily_at) on app.notification_settings to imboni_api;
grant select, insert, update (email, required), delete on app.notification_policies to imboni_api;
grant select, insert, update (in_app, email), delete on app.notification_preferences to imboni_api;
grant select, update (status, check_at, error, simulated, sent_at) on app.notification_emails to imboni_api;
grant update (email_id) on app.notifications to imboni_api;
grant select on app.notification_kinds to imboni_api;

revoke all on function app.is_working_day(uuid, date), app.log_schedule_run(), app.save_schedule(uuid, text, uuid, text, boolean, jsonb),
  app.follow_settings(), app.calendar_changed(), app.note_report_round(), app.note_workflow_start(), app.note_workflow_run(),
  app.wake_schedule_run(), app.engine_note_missed(boolean), app.engine_claim_schedule(), app.engine_claim_schedule_run(),
  app.add_notification_settings(), app.choose_delivery(), app.queue_notification_email(), app.engine_claim_email(),
  app.platform_schedules() from public;
grant execute on function app.is_working_day(uuid, date) to imboni_api;
grant execute on function app.engine_note_missed(boolean), app.engine_claim_schedule(), app.engine_claim_schedule_run(),
  app.engine_claim_email() to imboni_worker;
grant execute on function app.platform_schedules() to imboni_platform;
