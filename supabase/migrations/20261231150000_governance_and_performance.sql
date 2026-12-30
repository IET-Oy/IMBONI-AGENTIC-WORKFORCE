-- Prompt 7: autonomy rules, standing approvals, richer approvals, a sealed audit log and KPIs.

-- Permission ------------------------------------------------------------------------------

insert into app.permissions (position, code, area, description, company_wide) values
  (73, 'governance.manage', 'Governance', 'Set how freely AI employees may act and who approves what', true);
insert into app.role_permissions (tenant_id, role_id, permission_code)
select tenant_id, id, 'governance.manage' from app.roles where key in ('owner', 'administrator');

-- How freely AI employees may act -----------------------------------------------------------

create table app.autonomy_rules (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  -- Neither: the whole company.
  department_id uuid,
  agent_id uuid,
  -- Neither: every action.
  tool text check (char_length(tool) <= 60),
  action_type text check (char_length(action_type) <= 40),
  max_autonomy text not null check (max_autonomy in ('advisory', 'assisted', 'approved_autonomous', 'controlled_autonomous')),
  note text not null default '' check (char_length(note) <= 300),
  created_by uuid not null references app.users (id),
  created_at timestamptz not null default now(),
  unique (tenant_id, id),
  unique nulls not distinct (tenant_id, department_id, agent_id, tool, action_type),
  check (num_nonnulls(department_id, agent_id) <= 1),
  check (num_nonnulls(tool, action_type) <= 1),
  foreign key (tenant_id, department_id) references app.departments (tenant_id, id),
  foreign key (tenant_id, agent_id) references app.agents (tenant_id, id)
);
comment on table app.autonomy_rules is 'Ceilings. The strictest rule that fits an action wins, so a rule never gives more freedom.';
create index autonomy_rules_department_idx on app.autonomy_rules (tenant_id, department_id);
create index autonomy_rules_agent_idx on app.autonomy_rules (tenant_id, agent_id);

create table app.standing_approvals (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  agent_id uuid not null,
  tool text not null check (char_length(tool) <= 60),
  -- An approval for an older version of the tool no longer counts.
  tool_version integer not null,
  max_per_day smallint not null check (max_per_day between 1 and 500),
  note text not null check (char_length(btrim(note)) between 2 and 500),
  granted_by uuid not null references app.users (id),
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  ended_at timestamptz,
  ended_by uuid references app.users (id),
  unique (tenant_id, id),
  check (expires_at <= created_at + interval '91 days'),
  check ((ended_at is null) = (ended_by is null)),
  foreign key (tenant_id, agent_id) references app.agents (tenant_id, id)
);
create unique index standing_approvals_open_idx on app.standing_approvals (tenant_id, agent_id, tool) where ended_at is null;

alter table app.tool_calls
  add column standing_approval_id uuid,
  add foreign key (tenant_id, standing_approval_id) references app.standing_approvals (tenant_id, id);
create index tool_calls_standing_idx on app.tool_calls (tenant_id, standing_approval_id, created_at) where standing_approval_id is not null;

create table app.approval_policies (
  tenant_id uuid not null references app.tenants (id),
  action_type text not null check (char_length(action_type) <= 40),
  -- anyone: with the right, for that department. company: whose right covers the whole company.
  decider text not null check (decider in ('anyone', 'company', 'owner')),
  approvals_needed smallint not null check (approvals_needed between 1 and 2),
  expires_hours smallint not null check (expires_hours between 1 and 720),
  updated_at timestamptz not null default now(),
  primary key (tenant_id, action_type)
);

-- What an approval says --------------------------------------------------------------------------

alter table app.approvals
  add column action_type text not null default 'other' check (char_length(action_type) <= 40),
  add column risk text not null default 'low' check (risk in ('low', 'medium', 'high', 'critical')),
  add column reason text not null default '' check (char_length(reason) <= 2000),
  -- What Imboni itself saw the work read or make. Never a model's claim.
  add column evidence jsonb not null default '[]' check (jsonb_typeof(evidence) = 'array'),
  add column impact text not null default '' check (char_length(impact) <= 2000),
  add column amount numeric(18, 2) check (amount >= 0),
  add column currency text check (currency ~ '^[A-Z]{3}$'),
  -- The request that this one improves on, after a person asked for changes.
  add column revises_id uuid,
  -- For what only a person can do outside Imboni.
  add column needs_person boolean not null default false,
  add column carried_out_at timestamptz,
  add column carried_out_by uuid references app.users (id),
  add column carried_out_note text not null default '' check (char_length(carried_out_note) <= 1000),
  add foreign key (tenant_id, revises_id) references app.approvals (tenant_id, id),
  add constraint approvals_amount check ((amount is null) = (currency is null)),
  add constraint approvals_carried_out check ((carried_out_at is null) = (carried_out_by is null)
    and (carried_out_at is null or (needs_person and status = 'approved'))),
  drop constraint approvals_status_check,
  add constraint approvals_status_check check (status in ('pending', 'approved', 'rejected', 'changes_requested', 'withdrawn', 'expired')),
  drop constraint approvals_check,
  add constraint approvals_decided check ((status in ('approved', 'rejected', 'changes_requested')) = (decided_by is not null));
create index approvals_revises_idx on app.approvals (tenant_id, revises_id) where revises_id is not null;
create index approvals_decided_idx on app.approvals (tenant_id, decided_at) where decided_by is not null;
update app.approvals set risk = 'medium' where agent_id is not null and tool <> 'approvals.request';

-- Each person's answer. An approval may need two.
create table app.approval_decisions (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  approval_id uuid not null,
  user_id uuid not null references app.users (id),
  decision text not null check (decision in ('approved', 'rejected', 'changes_requested')),
  note text not null default '' check (char_length(note) <= 1000),
  created_at timestamptz not null default clock_timestamp(),
  unique (approval_id, user_id),
  foreign key (tenant_id, approval_id) references app.approvals (tenant_id, id)
);
create index approval_decisions_approval_idx on app.approval_decisions (tenant_id, approval_id);
insert into app.approval_decisions (tenant_id, approval_id, user_id, decision, note, created_at)
select tenant_id, id, decided_by, status, decision_note, decided_at from app.approvals where decided_by is not null;

-- What tasks need for honest figures ------------------------------------------------------------------

alter table app.tasks
  add column started_at timestamptz,
  add column rework_count smallint not null default 0;
comment on column app.tasks.started_at is 'When work first began. Empty if that was never recorded.';
comment on column app.tasks.rework_count is 'How often finished work was sent back or opened again.';
update app.tasks t set started_at = l.first
from (select tenant_id, target_id, min(created_at) as first from app.audit_log
  where action = 'task.status_changed' and target_type = 'task' and details ->> 'from' = 'open'
    and details ->> 'to' <> 'cancelled' group by 1, 2) l
where l.tenant_id = t.tenant_id and l.target_id = t.id::text;
update app.tasks t set rework_count = least(l.times, 1000)
from (select tenant_id, target_id, count(*) as times from app.audit_log
  where action = 'task.status_changed' and target_type = 'task' and details ->> 'from' = 'done'
  group by 1, 2) l
where l.tenant_id = t.tenant_id and l.target_id = t.id::text;
create index tasks_completed_idx on app.tasks (tenant_id, completed_at) where completed_at is not null;
create index executions_finished_idx on app.executions (tenant_id, finished_at) where finished_at is not null;

create function app.note_task_progress() returns trigger
language plpgsql set search_path = ''
as $$
begin
  if old.status = 'open' and new.status <> 'cancelled' and new.started_at is null then
    new.started_at := now();
  end if;
  if old.status = 'done' and new.status in ('open', 'in_progress', 'blocked') then
    new.rework_count := old.rework_count + 1;
  end if;
  return new;
end $$;
create trigger tasks_note_progress before update of status on app.tasks
  for each row when (old.status is distinct from new.status) execute function app.note_task_progress();

create or replace function app.close_task_review() returns trigger
language plpgsql set search_path = ''
as $$
declare v app.tasks;
begin
  update app.tasks set
    status = case new.status when 'approved' then 'done' else 'in_progress' end,
    completed_at = case new.status when 'approved' then now() end,
    progress = case new.status when 'approved' then 100 else progress end,
    -- Taking the question back is not rework.
    rework_count = rework_count + case when new.status in ('rejected', 'changes_requested') then 1 else 0 end
  where id = new.task_id and tenant_id = new.tenant_id and status = 'in_review' returning * into v;
  if v.id is not null and new.decided_by is not null and new.decided_by <> new.requested_by then
    insert into app.notifications (tenant_id, user_id, kind, title, task_id)
    values (new.tenant_id, new.requested_by, 'task_reviewed',
      left(case new.status when 'approved' then 'Approved: ' else 'Changes needed: ' end || v.title, 300), v.id);
  end if;
  return null;
end $$;

-- Results that only people know, for the KPIs in the profiles ---------------------------------------------

create table app.kpi_results (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  department_id uuid,
  agent_id uuid,
  kpi_id uuid not null,
  -- As it was called then.
  kpi_name text not null check (char_length(kpi_name) <= 120),
  value numeric(18, 4) not null,
  measured_on date not null,
  source text not null check (char_length(btrim(source)) between 2 and 500),
  recorded_by uuid not null references app.users (id),
  created_at timestamptz not null default clock_timestamp(),
  check (num_nonnulls(department_id, agent_id) = 1),
  foreign key (tenant_id, department_id) references app.departments (tenant_id, id),
  foreign key (tenant_id, agent_id) references app.agents (tenant_id, id)
);
comment on table app.kpi_results is 'Append-only. The latest entry for a day corrects earlier ones.';
create index kpi_results_department_idx on app.kpi_results (tenant_id, department_id, kpi_id, measured_on desc);
create index kpi_results_agent_idx on app.kpi_results (tenant_id, agent_id, kpi_id, measured_on desc);

-- The audit log: nobody changes it, and a change would show ---------------------------------------------------

create table app.audit_seals (
  tenant_id uuid not null references app.tenants (id),
  position bigint not null check (position > 0),
  entry_id bigint not null unique,
  hash bytea not null check (octet_length(hash) = 32),
  primary key (tenant_id, position)
);
comment on table app.audit_seals is 'A chain for each company: every hash covers its entry and the hash before it.';

create function app.audit_hash(p_before bytea, e app.audit_log) returns bytea
language sql immutable set search_path = ''
as $$
  select sha256(coalesce(p_before, ''::bytea) || convert_to(jsonb_build_array(
    e.id, e.tenant_id, e.actor_type, e.actor_id, e.actor_label, e.action, e.target_type, e.target_id,
    e.target_label, e.details, extract(epoch from e.created_at))::text, 'UTF8'))
$$;

-- Runs when the transaction commits, so companies' writes don't wait for each other while they work.
create function app.seal_audit_entry() returns trigger
language plpgsql security definer set search_path = ''
as $$
declare v_last app.audit_seals;
begin
  perform pg_advisory_xact_lock(hashtextextended('audit:' || new.tenant_id::text, 0));
  select * into v_last from app.audit_seals where tenant_id = new.tenant_id order by position desc limit 1;
  insert into app.audit_seals (tenant_id, position, entry_id, hash)
  values (new.tenant_id, coalesce(v_last.position, 0) + 1, new.id, app.audit_hash(v_last.hash, new));
  return null;
end $$;

do $$
declare e app.audit_log; v_tenant uuid; v_position bigint; v_hash bytea;
begin
  for e in select * from app.audit_log order by tenant_id, id loop
    if v_tenant is distinct from e.tenant_id then
      v_tenant := e.tenant_id; v_position := 0; v_hash := null;
    end if;
    v_position := v_position + 1;
    v_hash := app.audit_hash(v_hash, e);
    insert into app.audit_seals values (v_tenant, v_position, e.id, v_hash);
  end loop;
end $$;
create constraint trigger audit_log_seal after insert on app.audit_log
  deferrable initially deferred for each row execute function app.seal_audit_entry();

create function app.refuse_change() returns trigger
language plpgsql set search_path = ''
as $$
begin
  raise exception 'The audit log can only be added to' using errcode = 'insufficient_privilege';
end $$;
create trigger audit_log_fixed before update or delete or truncate on app.audit_log
  for each statement execute function app.refuse_change();
create trigger audit_seals_fixed before update or delete or truncate on app.audit_seals
  for each statement execute function app.refuse_change();
create trigger platform_audit_log_fixed before update or delete or truncate on app.platform_audit_log
  for each statement execute function app.refuse_change();

-- Recomputes the whole chain of the current company.
create function app.check_audit_log(p_position bigint, p_hash bytea)
returns table (entries bigint, last_seal bigint, last_hash bytea, first_problem bigint, code_matches boolean)
language sql stable security definer set search_path = ''
as $$
  with chain as (
    select s.position, s.entry_id, s.hash, lag(s.hash) over w as before, lag(s.position, 1, 0::bigint) over w as before_position
    from app.audit_seals s where s.tenant_id = app.current_tenant_id() window w as (order by s.position)),
  checked as (
    select c.position, l.id is null or c.position <> c.before_position + 1
      or c.hash is distinct from app.audit_hash(c.before, l) as broken
    from chain c left join app.audit_log l on l.id = c.entry_id and l.tenant_id = app.current_tenant_id()),
  head as (select c.position, c.hash from chain c order by c.position desc limit 1),
  loose as (
    select count(*) as n from app.audit_log l where l.tenant_id = app.current_tenant_id()
      and not exists (select from app.audit_seals s where s.entry_id = l.id))
  select (select count(*) from app.audit_log l where l.tenant_id = app.current_tenant_id()),
    coalesce((select h.position from head h), 0), (select h.hash from head h),
    coalesce((select min(k.position) from checked k where k.broken),
      case when (select n from loose) > 0 then coalesce((select h.position from head h), 0) + 1 end),
    case when p_position is not null then coalesce((select c.hash = p_hash from chain c where c.position = p_position), false) end
$$;
create index audit_log_target_idx on app.audit_log (tenant_id, target_type, target_id);

-- Row level security and grants --------------------------------------------------------------------------------

do $$
declare t text;
begin
  foreach t in array array['autonomy_rules', 'standing_approvals', 'approval_policies', 'approval_decisions', 'kpi_results'] loop
    execute format('alter table app.%I enable row level security', t);
    execute format('alter table app.%I force row level security', t);
    execute format('create policy %I on app.%I for all to imboni_api using (tenant_id = app.current_tenant_id())'
      ' with check (tenant_id = app.current_tenant_id())', t || '_tenant', t);
  end loop;
end $$;
alter table app.audit_seals enable row level security;
alter table app.audit_seals force row level security;
create policy audit_seals_read on app.audit_seals for select to imboni_api using (tenant_id = app.current_tenant_id());

grant select, insert, update (max_autonomy, note), delete on app.autonomy_rules to imboni_api;
grant select, insert, update (ended_at, ended_by) on app.standing_approvals to imboni_api;
grant select, insert, update (decider, approvals_needed, expires_hours, updated_at) on app.approval_policies to imboni_api;
grant select, insert on app.approval_decisions, app.kpi_results to imboni_api;
grant select on app.audit_seals to imboni_api;
grant update (carried_out_at, carried_out_by, carried_out_note) on app.approvals to imboni_api;
grant update (rework_count) on app.tasks to imboni_api;

revoke all on function app.audit_hash(bytea, app.audit_log), app.seal_audit_entry(), app.refuse_change(),
  app.note_task_progress(), app.check_audit_log(bigint, bytea) from public;
grant execute on function app.check_audit_log(bigint, bytea) to imboni_api;
