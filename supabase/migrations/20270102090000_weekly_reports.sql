-- Prompt 14: every week the departments report, the Chief of Staff makes one executive report of it,
-- and what the CEO decides is followed until its outcome has been reported.
-- A week is a round like a day: the same lines, the same rules, the same engine.

create table app.weekly_report_settings (
  tenant_id uuid primary key references app.tenants (id),
  enabled boolean not null default true,
  -- Sunday, while the day is still going on, or the Monday after it.
  weekday smallint not null default 7 check (weekday in (7, 1)),
  -- All in the company's own time.
  report_time time not null default '06:00',
  consolidate_time time not null default '07:00',
  deliver_time time not null default '08:00',
  -- Weeks whose time came before this are never asked for afterwards.
  counts_from timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  check (consolidate_time - report_time >= interval '15 minutes'),
  check (deliver_time - consolidate_time >= interval '15 minutes')
);
insert into app.weekly_report_settings (tenant_id) select id from app.tenants;
create function app.add_weekly_report_settings() returns trigger
language plpgsql security definer set search_path = ''
as $$ begin insert into app.weekly_report_settings (tenant_id) values (new.id); return null; end $$;
create trigger tenants_weekly_report_settings after insert on app.tenants
  for each row execute function app.add_weekly_report_settings();
create trigger weekly_report_settings_touch before update on app.weekly_report_settings
  for each row execute function app.touch_updated_at();

alter table app.report_rounds
  add column period text not null default 'day' check (period in ('day', 'week')),
  -- A week that someone asked for before its end. The one of the schedule still follows.
  add column early boolean not null default false,
  -- What happened after this belongs to the next report. Empty for a day: when it opened.
  add column cutoff_at timestamptz,
  -- When the executive report goes to the CEO, and when it really did.
  add column deliver_at timestamptz,
  add column delivered_at timestamptz,
  drop constraint report_rounds_report_date_check,
  -- A week carries the date of its Sunday. Saturday stays free.
  add constraint report_rounds_report_date_check check (case period
    when 'day' then extract(isodow from report_date) <= 5 else extract(isodow from report_date) = 7 end),
  add constraint report_rounds_week_check check (period = 'day'
    or (num_nonnulls(cutoff_at, deliver_at) = 2 and deliver_at > closes_at)),
  add constraint report_rounds_early_check check (period = 'week' or not early),
  drop constraint report_rounds_tenant_id_report_date_key,
  add constraint report_rounds_once_key unique (tenant_id, period, report_date, early);

-- The executive report's recommendations know more, and can be followed.
alter table app.report_recommendations
  add column department_id uuid,
  add column department_name text not null default '',
  -- What the Chief of Staff wrote about it, and how Imboni ranked it. Empty: a daily report's.
  add column details jsonb check (jsonb_typeof(details) = 'object'),
  add column due_on date,
  add column project_id uuid,
  add column analysis_task_id uuid,
  -- For an approval without a task or project: a person says that it is done.
  add column finished_at timestamptz,
  add column finished_note text not null default '' check (char_length(finished_note) <= 1000),
  drop constraint report_recommendations_status_check,
  add constraint report_recommendations_status_check check (status in ('waiting', 'analysis', 'approved', 'rejected')),
  add check (num_nonnulls(project_id, finished_at) = 0 or status = 'approved'),
  add foreign key (tenant_id, department_id) references app.departments (tenant_id, id),
  add foreign key (tenant_id, project_id) references app.projects (tenant_id, id),
  add foreign key (tenant_id, analysis_task_id) references app.tasks (tenant_id, id);
create index report_recommendations_department_idx on app.report_recommendations (tenant_id, department_id);
create index report_recommendations_project_idx on app.report_recommendations (tenant_id, project_id);
create index report_recommendations_analysis_idx on app.report_recommendations (tenant_id, analysis_task_id);

-- What the responsible department reported about a decision, week by week.
create table app.recommendation_updates (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  recommendation_id uuid not null,
  report_id uuid not null,
  -- From the records on that day, not from what the AI employee says.
  state text not null check (state in ('rejected', 'analysis', 'agreed', 'working', 'overdue', 'done', 'stopped')),
  body text not null check (char_length(body) <= 3000),
  created_at timestamptz not null default now(),
  unique (tenant_id, id),
  unique (report_id, recommendation_id),
  foreign key (tenant_id, recommendation_id) references app.report_recommendations (tenant_id, id),
  foreign key (tenant_id, report_id) references app.daily_reports (tenant_id, id)
);
create index recommendation_updates_recommendation_idx on app.recommendation_updates (tenant_id, recommendation_id);
create index recommendation_updates_report_idx on app.recommendation_updates (tenant_id, report_id);

alter table app.notifications
  drop constraint notifications_kind_check,
  add constraint notifications_kind_check check (kind in ('run_succeeded', 'run_failed', 'run_waiting', 'run_needs_person',
    'plan_ready', 'chief_replied', 'chief_question', 'issue_raised', 'report_ready',
    'task_assigned', 'task_commented', 'task_review', 'task_reviewed', 'task_overdue', 'task_escalated',
    'workflow_waiting', 'workflow_failed', 'workflow_message', 'billing', 'support', 'harmful_file', 'daily_reports',
    'weekly_report',
    'information_needed', 'information_reminder', 'information_escalated', 'information_to_check', 'information_back')),
  drop constraint notifications_check,
  add constraint notifications_check check (kind in ('billing', 'support', 'harmful_file', 'daily_reports', 'weekly_report')
    or num_nonnulls(execution_id, initiative_id, task_id, workflow_run_id, information_request_id) > 0);

-- When a week is due ------------------------------------------------------------------------------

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

-- The newest week whose time has come where the company is. If the engine stood still on Sunday, the
-- week is still made afterwards, with the same cut-off.
create function app.report_week_due(p_timezone text, p_weekday smallint, p_time time, p_since timestamptz, p_now timestamptz)
returns table (sunday date, opens_at timestamptz)
language sql stable set search_path = ''
as $$
  select case p_weekday when 7 then x.day else x.day - 1 end, x.at from (
    select d::date as day, (d::date + p_time) at time zone p_timezone as at
    from generate_series((p_now at time zone p_timezone)::date - 6, (p_now at time zone p_timezone)::date, interval '1 day') d) x
  where extract(isodow from x.day)::smallint = p_weekday and x.at <= p_now and x.at >= p_since
$$;

-- The last moment that a week's report can know about: when it is written, or the end of Sunday.
create function app.report_week_cutoff(p_sunday date, p_timezone text, p_opens timestamptz) returns timestamptz
language sql stable set search_path = ''
as $$ select least(p_opens, (p_sunday + 1)::timestamp at time zone p_timezone - interval '1 microsecond') $$;

create function app.engine_open_report_weeks() returns integer
language plpgsql security definer set search_path = ''
as $$
declare v_count integer;
begin
  with due as materialized (
    select s.tenant_id, c.timezone, d.sunday, d.opens_at, s.consolidate_time - s.report_time as writing,
      s.deliver_time - s.consolidate_time as summing_up,
      ((d.opens_at at time zone c.timezone)::date + s.consolidate_time) at time zone c.timezone as closes_at,
      ((d.opens_at at time zone c.timezone)::date + s.deliver_time) at time zone c.timezone as deliver_at
    from app.weekly_report_settings s join app.company_settings c on c.tenant_id = s.tenant_id
      cross join lateral app.report_week_due(c.timezone, s.weekday, s.report_time, s.counts_from, now()) d
    where s.enabled
      and not exists (select from app.report_rounds r where r.tenant_id = s.tenant_id and r.period = 'week'
        and r.report_date = d.sunday and not r.early)
  )
  insert into app.report_rounds (tenant_id, period, report_date, timezone, requested_for, opens_at, cutoff_at, closes_at, deliver_at)
  select d.tenant_id, 'week', d.sunday, d.timezone, w.who, d.opens_at,
    app.report_week_cutoff(d.sunday, d.timezone, d.opens_at), e.closes_at,
    case when e.closes_at = d.closes_at then d.deliver_at else e.closes_at + d.summing_up end
  from due d join app.tenants t on t.id = d.tenant_id and t.status = 'active'
    cross join lateral (select app.report_recipient(t.id) as who) w
    -- Opened too late to be written in time: everyone gets the usual time from now.
    cross join lateral (select case when now() > d.closes_at - interval '10 minutes' then now() + d.writing
      else d.closes_at end as closes_at) e
  where exists (select from app.agents a join app.departments p on p.id = a.department_id and p.status = 'active'
      where a.tenant_id = t.id and a.status = 'active' and a.created_at < d.opens_at)
    and w.who is not null
  limit 200
  on conflict do nothing;
  get diagnostics v_count = row_count;
  return v_count;
end $$;

-- Isolation ---------------------------------------------------------------------------------------

do $$
declare t text;
begin
  foreach t in array array['weekly_report_settings', 'recommendation_updates'] loop
    execute format('alter table app.%I enable row level security', t);
    execute format('alter table app.%I force row level security', t);
    execute format('create policy %I on app.%I for all to imboni_api using (tenant_id = app.current_tenant_id())'
      ' with check (tenant_id = app.current_tenant_id())', t || '_tenant', t);
  end loop;
end $$;

grant select, update (enabled, weekday, report_time, consolidate_time, deliver_time, counts_from)
  on app.weekly_report_settings to imboni_api;
grant select, insert on app.recommendation_updates to imboni_api;
grant update (delivered_at) on app.report_rounds to imboni_api;
grant update (department_id, department_name, due_on, project_id, analysis_task_id, finished_at, finished_note)
  on app.report_recommendations to imboni_api;

revoke all on function app.add_weekly_report_settings(), app.engine_open_report_weeks(),
  app.report_week_due(text, smallint, time, timestamptz, timestamptz),
  app.report_week_cutoff(date, text, timestamptz) from public;
grant execute on function app.report_week_cutoff(date, text, timestamptz) to imboni_api;
grant execute on function app.engine_open_report_weeks() to imboni_worker;
