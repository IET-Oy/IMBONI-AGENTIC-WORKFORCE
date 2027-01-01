-- Prompt 12: every department's manager reports to the CEO, Monday to Friday.
-- Saturday has no report, and Sunday belongs to the weekly one. The database keeps both free.

create table app.daily_report_settings (
  tenant_id uuid primary key references app.tenants (id),
  enabled boolean not null default true,
  -- When the managers write, in the company's own time.
  report_time time not null default '17:00',
  days smallint[] not null default '{1,2,3,4,5}'
    check (cardinality(days) between 1 and 5 and days <@ '{1,2,3,4,5}'::smallint[]),
  -- A report that isn't there after this long counts as missing.
  grace_minutes smallint not null default 60 check (grace_minutes between 15 and 360),
  -- Who the reports are for. Empty: the company's first owner.
  recipient_member_id uuid,
  -- Days before this are never asked for afterwards.
  counts_from timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  foreign key (tenant_id, recipient_member_id) references app.memberships (tenant_id, id)
    on delete set null (recipient_member_id)
);
create index daily_report_settings_recipient_idx on app.daily_report_settings (tenant_id, recipient_member_id);
insert into app.daily_report_settings (tenant_id) select id from app.tenants;
create function app.add_daily_report_settings() returns trigger
language plpgsql security definer set search_path = ''
as $$ begin insert into app.daily_report_settings (tenant_id) values (new.id); return null; end $$;
create trigger tenants_daily_report_settings after insert on app.tenants
  for each row execute function app.add_daily_report_settings();
create trigger daily_report_settings_touch before update on app.daily_report_settings
  for each row execute function app.touch_updated_at();

-- One day of reports. It holds a line for every department, so a report that is missing shows.
create table app.report_rounds (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  report_date date not null check (extract(isodow from report_date) <= 5),
  timezone text not null,
  requested_for uuid not null references app.users (id),
  -- Set when a person asked before the time.
  opened_by uuid references app.users (id),
  opens_at timestamptz not null,
  closes_at timestamptz not null check (closes_at > opens_at),
  closed_at timestamptz,
  check_at timestamptz default now(),
  created_at timestamptz not null default now(),
  unique (tenant_id, id),
  unique (tenant_id, report_date)
);
create index report_rounds_queue_idx on app.report_rounds (check_at) where check_at is not null;
create index report_rounds_for_idx on app.report_rounds (requested_for);
create index report_rounds_opened_by_idx on app.report_rounds (opened_by);

create table app.daily_reports (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  round_id uuid not null,
  -- internal: CYRA's, for the manager of its department. briefing: the Chief of Staff's.
  kind text not null check (kind in ('department', 'internal', 'briefing')),
  department_id uuid,
  -- As they were on that day.
  department_name text not null default '',
  agent_id uuid,
  agent_name text not null default '',
  status text not null default 'waiting' check (status in ('waiting', 'writing', 'submitted', 'missing')),
  -- Why it is missing.
  problem text not null default '' check (char_length(problem) <= 1000),
  execution_id uuid,
  task_id uuid,
  -- Collected by Imboni from the records before any model is asked.
  facts jsonb,
  -- Written by a model and checked against the facts.
  body jsonb,
  -- Passages of documents that it cites.
  sources jsonb not null default '[]' check (jsonb_typeof(sources) = 'array'),
  submitted_at timestamptz,
  reviewed_by uuid references app.users (id),
  reviewed_at timestamptz,
  created_at timestamptz not null default now(),
  unique (tenant_id, id),
  unique nulls not distinct (round_id, kind, department_id),
  check ((status = 'submitted') = (num_nonnulls(body, submitted_at) = 2)),
  check (status not in ('writing', 'submitted') or num_nonnulls(agent_id, execution_id, task_id, facts) = 4),
  check ((kind = 'briefing') = (department_id is null)),
  check ((reviewed_by is null) = (reviewed_at is null)),
  foreign key (tenant_id, round_id) references app.report_rounds (tenant_id, id),
  foreign key (tenant_id, department_id) references app.departments (tenant_id, id),
  foreign key (tenant_id, agent_id) references app.agents (tenant_id, id),
  foreign key (tenant_id, execution_id) references app.executions (tenant_id, id),
  foreign key (tenant_id, task_id) references app.tasks (tenant_id, id)
);
create index daily_reports_round_idx on app.daily_reports (tenant_id, round_id);
create index daily_reports_department_idx on app.daily_reports (tenant_id, department_id, created_at desc);
create index daily_reports_agent_idx on app.daily_reports (tenant_id, agent_id);
create index daily_reports_execution_idx on app.daily_reports (tenant_id, execution_id);
create index daily_reports_task_idx on app.daily_reports (tenant_id, task_id);
create index daily_reports_reviewed_by_idx on app.daily_reports (reviewed_by);

create function app.keep_daily_report() returns trigger
language plpgsql set search_path = ''
as $$
begin
  if old.status = 'submitted' and (to_jsonb(new) - '{reviewed_by,reviewed_at}'::text[])
      is distinct from (to_jsonb(old) - '{reviewed_by,reviewed_at}'::text[]) then
    raise exception 'A submitted report never changes' using errcode = 'restrict_violation';
  end if;
  return new;
end $$;
create trigger daily_reports_keep before update on app.daily_reports
  for each row execute function app.keep_daily_report();

-- What a report asks the CEO to agree to. A yes is a decision on paper: it carries nothing out.
create table app.report_recommendations (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  report_id uuid not null,
  position smallint not null,
  body text not null check (char_length(btrim(body)) between 1 and 1000),
  reason text not null default '' check (char_length(reason) <= 1000),
  refs jsonb not null default '[]' check (jsonb_typeof(refs) = 'array'),
  status text not null default 'waiting' check (status in ('waiting', 'approved', 'rejected')),
  note text not null default '' check (char_length(note) <= 1000),
  decided_by uuid references app.users (id),
  decided_at timestamptz,
  -- The work that followed from it.
  task_id uuid,
  created_at timestamptz not null default now(),
  unique (tenant_id, id),
  unique (report_id, position),
  check ((status = 'waiting') = (num_nonnulls(decided_by, decided_at) = 0)),
  check (task_id is null or status = 'approved'),
  foreign key (tenant_id, report_id) references app.daily_reports (tenant_id, id),
  foreign key (tenant_id, task_id) references app.tasks (tenant_id, id)
);
create index report_recommendations_report_idx on app.report_recommendations (tenant_id, report_id);
create index report_recommendations_decided_by_idx on app.report_recommendations (decided_by);
create index report_recommendations_task_idx on app.report_recommendations (tenant_id, task_id);

-- Writing a report is work like any other, but it isn't one of the company's tasks: lists and
-- figures leave it out, and it starts no workflow.
alter table app.tasks add column daily_report_id uuid,
  add foreign key (tenant_id, daily_report_id) references app.daily_reports (tenant_id, id);
create index tasks_daily_report_idx on app.tasks (tenant_id, daily_report_id) where daily_report_id is not null;
drop trigger tasks_created_event on app.tasks;
create trigger tasks_created_event after insert on app.tasks
  for each row when (new.initiative_id is null and new.daily_report_id is null)
  execute function app.note_workflow_event();
drop trigger tasks_completed_event on app.tasks;
create trigger tasks_completed_event after update of status on app.tasks
  for each row when (new.initiative_id is null and new.daily_report_id is null
    and old.status <> 'done' and new.status = 'done')
  execute function app.note_workflow_event();

alter table app.notifications
  drop constraint notifications_kind_check,
  add constraint notifications_kind_check check (kind in ('run_succeeded', 'run_failed', 'run_waiting', 'run_needs_person',
    'plan_ready', 'chief_replied', 'chief_question', 'issue_raised', 'report_ready',
    'task_assigned', 'task_commented', 'task_review', 'task_reviewed', 'task_overdue', 'task_escalated',
    'workflow_waiting', 'workflow_failed', 'workflow_message', 'billing', 'support', 'harmful_file', 'daily_reports')),
  drop constraint notifications_check,
  add constraint notifications_check check (kind in ('billing', 'support', 'harmful_file', 'daily_reports')
    or num_nonnulls(execution_id, initiative_id, task_id, workflow_run_id) > 0);

-- When a day is due -------------------------------------------------------------------------------

-- The days of the last four whose time has come where the company is. After a stop of the engine they
-- are still opened, so that their reports show as missing instead of not at all.
create function app.report_days_due(p_timezone text, p_time time, p_days smallint[], p_since timestamptz, p_now timestamptz)
returns table (day date, opens_at timestamptz)
language sql stable set search_path = ''
as $$
  select x.day, x.at from (
    select d::date as day, (d::date + p_time) at time zone p_timezone as at
    from generate_series((p_now at time zone p_timezone)::date - 3, (p_now at time zone p_timezone)::date, interval '1 day') d) x
  where extract(isodow from x.day)::smallint = any (p_days) and extract(isodow from x.day) <= 5
    and x.at <= p_now and x.at >= p_since
$$;

-- The person the reports are for: the chosen one while they are active, or else the first owner.
create function app.report_recipient(p_tenant uuid) returns uuid
language sql stable set search_path = ''
as $$
  select m.user_id from app.memberships m join app.roles r on r.id = m.role_id
    join app.users u on u.id = m.user_id and u.status = 'active'
    left join app.daily_report_settings s on s.tenant_id = m.tenant_id and s.recipient_member_id = m.id
  where m.tenant_id = p_tenant and m.status = 'active' and (s.tenant_id is not null or r.key = 'owner')
  order by s.tenant_id is null, m.created_at, m.id limit 1
$$;

create function app.engine_open_report_rounds() returns integer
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
      and not exists (select from app.report_rounds r where r.tenant_id = s.tenant_id and r.report_date = d.day)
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
  on conflict (tenant_id, report_date) do nothing;
  get diagnostics v_count = row_count;
  return v_count;
end $$;

create function app.engine_claim_report_round()
returns table (round_id uuid, tenant_id uuid, user_id uuid)
language sql security definer set search_path = ''
as $$
  update app.report_rounds x set check_at = now() + interval '2 minutes'
  where x.id = (
    select r.id from app.report_rounds r join app.tenants t on t.id = r.tenant_id and t.status = 'active'
    where r.check_at <= now() order by r.check_at limit 1 for update of r skip locked)
  returning x.id, x.tenant_id, x.requested_for
$$;

create function app.wake_report_round() returns trigger
language plpgsql set search_path = ''
as $$
begin
  update app.report_rounds r set check_at = now() from app.daily_reports d
  where d.tenant_id = new.tenant_id and d.execution_id = new.id and r.tenant_id = d.tenant_id and r.id = d.round_id;
  return null;
end $$;
create trigger executions_wake_report_round after update of status on app.executions
  for each row when (new.parent_id is null and old.finished_at is null and new.finished_at is not null)
  execute function app.wake_report_round();

-- Isolation ---------------------------------------------------------------------------------------

do $$
declare t text;
begin
  foreach t in array array['daily_report_settings', 'report_rounds', 'daily_reports', 'report_recommendations'] loop
    execute format('alter table app.%I enable row level security', t);
    execute format('alter table app.%I force row level security', t);
    execute format('create policy %I on app.%I for all to imboni_api using (tenant_id = app.current_tenant_id())'
      ' with check (tenant_id = app.current_tenant_id())', t || '_tenant', t);
  end loop;
end $$;

grant select, update (enabled, report_time, days, grace_minutes, recipient_member_id, counts_from)
  on app.daily_report_settings to imboni_api;
grant select, insert, update (check_at, closed_at) on app.report_rounds to imboni_api;
grant select, insert, update (agent_id, agent_name, status, problem, execution_id, task_id, facts, body, sources,
  submitted_at, reviewed_by, reviewed_at) on app.daily_reports to imboni_api;
grant select, insert, update (status, note, decided_by, decided_at, task_id) on app.report_recommendations to imboni_api;
grant insert (daily_report_id) on app.tasks to imboni_api;

revoke all on function app.add_daily_report_settings(), app.keep_daily_report(), app.wake_report_round(),
  app.report_days_due(text, time, smallint[], timestamptz, timestamptz), app.report_recipient(uuid),
  app.engine_open_report_rounds(), app.engine_claim_report_round() from public;
grant execute on function app.report_recipient(uuid) to imboni_api;
grant execute on function app.engine_open_report_rounds(), app.engine_claim_report_round() to imboni_worker;
