-- Prompt 5: projects, richer tasks, workflows, their runs and outgoing connections.

-- Permissions and plan limits ----------------------------------------------------------

insert into app.permissions (position, code, area, description, company_wide) values
  (44, 'workflows.read', 'Work', 'See workflows and all their runs', false),
  (45, 'workflows.run', 'Work', 'Start active workflows', false),
  (46, 'workflows.manage', 'Work', 'Build, activate and stop workflows', false);

create or replace function app.seed_roles(p_tenant uuid) returns void
language sql set search_path = ''
as $$
  insert into app.roles (tenant_id, key, name, description, department_scoped) values
    (p_tenant, 'owner', 'Company Owner/CEO', 'Full control of the company. This role cannot be changed.', false),
    (p_tenant, 'administrator', 'Company Administrator', 'Manages people, roles, departments and settings.', false),
    (p_tenant, 'department_manager', 'Department Manager', 'Runs one department: its tasks, documents and approvals.', true),
    (p_tenant, 'supervisor', 'Supervisor', 'Oversees tasks and approvals in one department.', true),
    (p_tenant, 'employee', 'Employee', 'Works on tasks, shares documents and asks for approval.', false),
    (p_tenant, 'read_only', 'Read-only user', 'Can look, but not change anything.', false);
  insert into app.role_permissions (tenant_id, role_id, permission_code)
  select p_tenant, r.id, p.code
  from app.roles r cross join app.permissions p
  where r.tenant_id = p_tenant and case r.key
    when 'owner' then true
    when 'administrator' then p.code <> 'workspace.deactivate'
    when 'department_manager' then not p.company_wide
    when 'supervisor' then not p.company_wide and p.code not in ('documents.manage', 'reports.create', 'workflows.manage')
    when 'employee' then p.code in ('members.read', 'agents.read', 'executions.start', 'tasks.read', 'tasks.create',
      'messages.read', 'messages.send', 'documents.read', 'documents.upload', 'approvals.read', 'approvals.request',
      'reports.read', 'workflows.run')
    when 'read_only' then p.code in ('members.read', 'agents.read', 'tasks.read', 'messages.read',
      'documents.read', 'approvals.read', 'reports.read')
  end;
$$;
insert into app.role_permissions (tenant_id, role_id, permission_code)
select r.tenant_id, r.id, p.code from app.roles r cross join app.permissions p
where p.code in ('workflows.read', 'workflows.run', 'workflows.manage') and case r.key
  when 'owner' then true
  when 'administrator' then true
  when 'department_manager' then true
  when 'supervisor' then p.code <> 'workflows.manage'
  when 'employee' then p.code = 'workflows.run'
  else false end;

alter table app.plans
  add column max_workflows integer not null default 10 check (max_workflows >= 0),
  add column max_workflow_runs_per_day integer not null default 100 check (max_workflow_runs_per_day >= 0);
alter table app.company_settings
  add column escalate_after_days smallint not null default 2 check (escalate_after_days between 0 and 60);
comment on column app.company_settings.escalate_after_days is 'Days after the due date until a manager is told. 0: never.';

-- Workflows ------------------------------------------------------------------------------

create table app.workflows (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  name text not null check (char_length(btrim(name)) between 2 and 120),
  description text not null default '' check (char_length(description) <= 1000),
  department_id uuid,
  status text not null default 'draft' check (status in ('draft', 'active', 'inactive', 'archived')),
  -- May have mistakes in it. Nothing runs from here, only from a version.
  draft jsonb not null,
  revision integer not null default 1,
  active_version_id uuid,
  -- Runs that a schedule or an event starts work for this person.
  activated_by uuid references app.users (id),
  activated_at timestamptz,
  trigger text check (trigger in ('start', 'schedule', 'event')),
  event_kind text check (event_kind in ('task.created', 'task.completed', 'task.overdue', 'document.ready', 'approval.decided')),
  run_hours smallint not null default 168 check (run_hours between 1 and 2160),
  budget_micros bigint not null default 5000000 check (budget_micros between 1000 and 1000000000),
  created_by uuid not null references app.users (id),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (tenant_id, id),
  check (status <> 'active' or num_nonnulls(active_version_id, activated_by, trigger) = 3),
  check (event_kind is null or trigger = 'event'),
  foreign key (tenant_id, department_id) references app.departments (tenant_id, id)
);
create index workflows_list_idx on app.workflows (tenant_id, status, updated_at desc);
create index workflows_department_idx on app.workflows (tenant_id, department_id);
create index workflows_event_idx on app.workflows (tenant_id, event_kind) where status = 'active' and event_kind is not null;

create table app.workflow_versions (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  workflow_id uuid not null,
  number integer not null,
  graph jsonb not null,
  note text not null default '' check (char_length(note) <= 300),
  created_by uuid not null references app.users (id),
  created_at timestamptz not null default now(),
  unique (tenant_id, id),
  unique (tenant_id, workflow_id, number),
  foreign key (tenant_id, workflow_id) references app.workflows (tenant_id, id)
);
alter table app.workflows
  add foreign key (tenant_id, active_version_id) references app.workflow_versions (tenant_id, id);
create index workflows_version_idx on app.workflows (tenant_id, active_version_id);

create table app.workflow_runs (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  workflow_id uuid not null,
  version_id uuid not null,
  status text not null default 'running' check (status in ('running', 'paused', 'succeeded', 'failed', 'cancelled')),
  started_by text not null check (started_by in ('person', 'schedule', 'event', 'agent')),
  -- The person it works for. It never has more rights than they have at that moment.
  requested_by uuid not null references app.users (id),
  -- If an AI employee started it, no step has more freedom than that AI employee.
  started_by_agent_id uuid,
  source_run_id uuid,
  depth smallint not null default 0 check (depth between 0 and 3),
  input jsonb not null default '{}',
  message text not null default '' check (char_length(message) <= 2000),
  budget_micros bigint not null,
  deadline timestamptz not null,
  check_at timestamptz default now(),
  finished_at timestamptz,
  created_at timestamptz not null default now(),
  unique (tenant_id, id),
  check ((status in ('succeeded', 'failed', 'cancelled')) = (finished_at is not null)),
  check ((started_by = 'agent') = (started_by_agent_id is not null)),
  foreign key (tenant_id, started_by_agent_id) references app.agents (tenant_id, id),
  foreign key (tenant_id, workflow_id) references app.workflows (tenant_id, id),
  foreign key (tenant_id, version_id) references app.workflow_versions (tenant_id, id),
  foreign key (tenant_id, source_run_id) references app.workflow_runs (tenant_id, id)
);
create index workflow_runs_list_idx on app.workflow_runs (tenant_id, created_at desc);
create index workflow_runs_workflow_idx on app.workflow_runs (tenant_id, workflow_id, created_at desc);
create index workflow_runs_version_idx on app.workflow_runs (tenant_id, version_id);
create index workflow_runs_agent_idx on app.workflow_runs (tenant_id, started_by_agent_id) where started_by_agent_id is not null;
create index workflow_runs_source_idx on app.workflow_runs (tenant_id, source_run_id);
create index workflow_runs_queue_idx on app.workflow_runs (check_at) where check_at is not null;

-- Projects and tasks -----------------------------------------------------------------------

create table app.projects (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  name text not null check (char_length(btrim(name)) between 2 and 120),
  description text not null default '' check (char_length(description) <= 2000),
  department_id uuid,
  due_on date,
  status text not null default 'active' check (status in ('active', 'completed', 'archived')),
  created_by uuid not null references app.users (id),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (tenant_id, id),
  foreign key (tenant_id, department_id) references app.departments (tenant_id, id)
);
create unique index projects_name_idx on app.projects (tenant_id, lower(name));
create index projects_department_idx on app.projects (tenant_id, department_id);

alter table app.tasks
  drop constraint tasks_status_check,
  add constraint tasks_status_check check (status in ('open', 'in_progress', 'blocked', 'in_review', 'done', 'cancelled')),
  add column project_id uuid,
  add column parent_task_id uuid,
  add column progress smallint not null default 0 check (progress between 0 and 100),
  add column requires_approval boolean not null default false,
  add column overdue_at timestamptz,
  add column escalated_at timestamptz,
  -- The run it is a step of.
  add column workflow_run_id uuid,
  -- The run that led to it in any way. Stops workflows from starting each other for ever.
  add column source_run_id uuid,
  add check (parent_task_id <> id),
  add foreign key (tenant_id, project_id) references app.projects (tenant_id, id),
  add foreign key (tenant_id, parent_task_id) references app.tasks (tenant_id, id),
  add foreign key (tenant_id, workflow_run_id) references app.workflow_runs (tenant_id, id),
  add foreign key (tenant_id, source_run_id) references app.workflow_runs (tenant_id, id);
create index tasks_project_idx on app.tasks (tenant_id, project_id);
create index tasks_parent_idx on app.tasks (tenant_id, parent_task_id);
create index tasks_workflow_run_idx on app.tasks (tenant_id, workflow_run_id) where workflow_run_id is not null;
create index tasks_source_run_idx on app.tasks (tenant_id, source_run_id) where source_run_id is not null;
create index tasks_due_idx on app.tasks (due_on) where status in ('open', 'in_progress', 'blocked');

create table app.task_dependencies (
  tenant_id uuid not null references app.tenants (id),
  task_id uuid not null,
  depends_on_id uuid not null,
  primary key (tenant_id, task_id, depends_on_id),
  check (task_id <> depends_on_id),
  foreign key (tenant_id, task_id) references app.tasks (tenant_id, id),
  foreign key (tenant_id, depends_on_id) references app.tasks (tenant_id, id)
);
create index task_dependencies_on_idx on app.task_dependencies (tenant_id, depends_on_id);

create table app.task_documents (
  tenant_id uuid not null references app.tenants (id),
  task_id uuid not null,
  document_id uuid not null,
  -- attachment: given with the task, so the AI employee that does it may search it. deliverable: a result.
  kind text not null check (kind in ('attachment', 'deliverable')),
  added_by uuid not null references app.users (id),
  created_at timestamptz not null default now(),
  primary key (tenant_id, task_id, document_id),
  foreign key (tenant_id, task_id) references app.tasks (tenant_id, id),
  foreign key (tenant_id, document_id) references app.documents (tenant_id, id) on delete cascade
);
create index task_documents_document_idx on app.task_documents (tenant_id, document_id);

create table app.task_comments (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  task_id uuid not null,
  reply_to_id uuid,
  author_user_id uuid not null references app.users (id),
  author_agent_id uuid,
  -- As it was at the time, so a later change of name doesn't rewrite the conversation.
  author_label text not null,
  body text not null check (char_length(btrim(body)) between 1 and 5000),
  created_at timestamptz not null default clock_timestamp(),
  unique (tenant_id, id),
  foreign key (tenant_id, task_id) references app.tasks (tenant_id, id),
  foreign key (tenant_id, reply_to_id) references app.task_comments (tenant_id, id),
  foreign key (tenant_id, author_agent_id) references app.agents (tenant_id, id)
);
create index task_comments_task_idx on app.task_comments (tenant_id, task_id, created_at);
create index task_comments_reply_idx on app.task_comments (tenant_id, reply_to_id);
create index task_comments_agent_idx on app.task_comments (tenant_id, author_agent_id);

-- Steps, log and starts of workflows ---------------------------------------------------------

create table app.workflow_steps (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  run_id uuid not null,
  node_id text not null check (node_id ~ '^[a-z0-9_]{1,40}$'),
  kind text not null,
  name text not null check (char_length(name) <= 120),
  -- sending: handed to an outside system, and we don't know yet what became of it.
  status text not null default 'pending' check (status in ('pending', 'waiting', 'sending', 'succeeded', 'failed', 'skipped', 'cancelled')),
  -- The way it went on, for a step with more than one.
  port text,
  attempt smallint not null default 0,
  wake_at timestamptz,
  -- What it was asked to do, with the values filled in.
  input jsonb,
  output jsonb,
  error text check (char_length(error) <= 2000),
  task_id uuid,
  execution_id uuid,
  approval_id uuid,
  -- The AI employee that passed this work on. The work never has more freedom than it.
  delegated_by uuid,
  started_at timestamptz,
  finished_at timestamptz,
  unique (tenant_id, id),
  unique (tenant_id, run_id, node_id),
  check ((status in ('succeeded', 'failed', 'skipped', 'cancelled')) = (finished_at is not null)),
  foreign key (tenant_id, run_id) references app.workflow_runs (tenant_id, id),
  foreign key (tenant_id, task_id) references app.tasks (tenant_id, id),
  foreign key (tenant_id, execution_id) references app.executions (tenant_id, id),
  foreign key (tenant_id, approval_id) references app.approvals (tenant_id, id),
  foreign key (tenant_id, delegated_by) references app.agents (tenant_id, id)
);
create index workflow_steps_task_idx on app.workflow_steps (tenant_id, task_id);
create index workflow_steps_execution_idx on app.workflow_steps (tenant_id, execution_id);
create index workflow_steps_approval_idx on app.workflow_steps (tenant_id, approval_id);
create index workflow_steps_delegated_idx on app.workflow_steps (tenant_id, delegated_by);

create table app.workflow_logs (
  id bigint generated always as identity primary key,
  tenant_id uuid not null references app.tenants (id),
  run_id uuid not null,
  step_id uuid,
  origin text not null default 'system' check (origin in ('system', 'person')),
  level text not null default 'info' check (level in ('info', 'warning', 'error')),
  message text not null check (char_length(message) <= 2000),
  created_at timestamptz not null default clock_timestamp(),
  foreign key (tenant_id, run_id) references app.workflow_runs (tenant_id, id),
  foreign key (tenant_id, step_id) references app.workflow_steps (tenant_id, id)
);
create index workflow_logs_run_idx on app.workflow_logs (tenant_id, run_id, id);
create index workflow_logs_step_idx on app.workflow_logs (tenant_id, step_id);

-- One row for each time a schedule is due or an event happened. It starts at most one run.
create table app.workflow_starts (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  workflow_id uuid not null,
  kind text not null check (kind in ('schedule', 'event')),
  subject_id uuid,
  source_run_id uuid,
  due_at timestamptz not null default now(),
  status text not null default 'waiting' check (status in ('waiting', 'started', 'skipped')),
  reason text not null default '' check (char_length(reason) <= 500),
  run_id uuid,
  check_at timestamptz,
  created_at timestamptz not null default clock_timestamp(),
  check ((status = 'waiting') = (check_at is not null)),
  foreign key (tenant_id, workflow_id) references app.workflows (tenant_id, id),
  foreign key (tenant_id, source_run_id) references app.workflow_runs (tenant_id, id),
  foreign key (tenant_id, run_id) references app.workflow_runs (tenant_id, id)
);
create unique index workflow_starts_schedule_idx on app.workflow_starts (tenant_id, workflow_id) where kind = 'schedule' and status = 'waiting';
create index workflow_starts_list_idx on app.workflow_starts (tenant_id, workflow_id, created_at desc);
create index workflow_starts_queue_idx on app.workflow_starts (check_at) where check_at is not null;
create index workflow_starts_source_idx on app.workflow_starts (tenant_id, source_run_id);
create index workflow_starts_run_idx on app.workflow_starts (tenant_id, run_id);

-- Outgoing connections -------------------------------------------------------------------------

create table app.webhook_connections (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  name text not null check (char_length(btrim(name)) between 2 and 80),
  -- The host is shown. The full address and the signing key are secrets.
  host text not null,
  secret_ciphertext bytea not null,
  enabled boolean not null default true,
  requires_approval boolean not null default true,
  -- An approval given to an older version no longer counts.
  version integer not null default 1,
  last_used_at timestamptz,
  last_error text check (char_length(last_error) <= 500),
  created_by uuid not null references app.users (id),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (tenant_id, id)
);
create unique index webhook_connections_name_idx on app.webhook_connections (tenant_id, lower(name));

-- Approvals for tasks and workflows ----------------------------------------------------------------

alter table app.approvals
  add column task_id uuid,
  add column workflow_run_id uuid,
  -- Software did the work or asks the question, so the person it works for may decide.
  add column requester_may_decide boolean not null default false,
  add foreign key (tenant_id, task_id) references app.tasks (tenant_id, id),
  add foreign key (tenant_id, workflow_run_id) references app.workflow_runs (tenant_id, id),
  drop constraint approvals_agent_action,
  add constraint approvals_agent_action check (num_nonnulls(agent_id, execution_id, tool) in (0, 3)
    and (agent_id is null or num_nonnulls(action_hash, expires_at) = 2)),
  add constraint approvals_one_subject check (num_nonnulls(execution_id, task_id, workflow_run_id) <= 1),
  drop constraint approvals_not_self_decided,
  add constraint approvals_not_self_decided check (agent_id is not null or requester_may_decide
    or decided_by is null or decided_by <> requested_by);
create index approvals_task_idx on app.approvals (tenant_id, task_id) where task_id is not null;
create unique index approvals_task_open_idx on app.approvals (tenant_id, task_id) where task_id is not null and status = 'pending';
create index approvals_workflow_run_idx on app.approvals (tenant_id, workflow_run_id) where workflow_run_id is not null;

alter table app.notifications
  add column task_id uuid,
  add column workflow_run_id uuid,
  add foreign key (tenant_id, task_id) references app.tasks (tenant_id, id),
  add foreign key (tenant_id, workflow_run_id) references app.workflow_runs (tenant_id, id),
  drop constraint notifications_check,
  add constraint notifications_check check (num_nonnulls(execution_id, initiative_id, task_id, workflow_run_id) > 0),
  drop constraint notifications_kind_check,
  add constraint notifications_kind_check check (kind in ('run_succeeded', 'run_failed', 'run_waiting', 'run_needs_person',
    'plan_ready', 'chief_replied', 'chief_question', 'issue_raised', 'report_ready',
    'task_assigned', 'task_commented', 'task_review', 'task_reviewed', 'task_overdue', 'task_escalated',
    'workflow_waiting', 'workflow_failed', 'workflow_message'));
create index notifications_task_idx on app.notifications (tenant_id, task_id);
create index notifications_workflow_run_idx on app.notifications (tenant_id, workflow_run_id);

-- What a decision does to its task -------------------------------------------------------------------

create function app.close_task_review() returns trigger
language plpgsql set search_path = ''
as $$
declare v app.tasks;
begin
  update app.tasks set
    status = case new.status when 'approved' then 'done' else 'in_progress' end,
    completed_at = case new.status when 'approved' then now() end,
    progress = case new.status when 'approved' then 100 else progress end
  where id = new.task_id and tenant_id = new.tenant_id and status = 'in_review' returning * into v;
  if v.id is not null and new.decided_by is not null and new.decided_by <> new.requested_by then
    insert into app.notifications (tenant_id, user_id, kind, title, task_id)
    values (new.tenant_id, new.requested_by, 'task_reviewed',
      left(case new.status when 'approved' then 'Approved: ' else 'Changes needed: ' end || v.title, 300), v.id);
  end if;
  return null;
end $$;
create trigger approvals_close_review after update of status on app.approvals
  for each row when (new.task_id is not null and old.status = 'pending' and new.status <> 'pending')
  execute function app.close_task_review();

-- Waking a run ----------------------------------------------------------------------------------------

create function app.wake_workflow_run() returns trigger
language plpgsql set search_path = ''
as $$
begin
  if tg_table_name = 'executions' then
    update app.workflow_runs r set check_at = now() from app.tasks t
    where t.id = new.task_id and t.tenant_id = new.tenant_id
      and r.id = t.workflow_run_id and r.tenant_id = t.tenant_id and r.finished_at is null;
  else
    update app.workflow_runs set check_at = now()
    where id = new.workflow_run_id and tenant_id = new.tenant_id and finished_at is null;
  end if;
  return null;
end $$;
create trigger executions_wake_workflow after insert on app.executions
  for each row when (new.parent_id is null) execute function app.wake_workflow_run();
create trigger executions_end_wakes_workflow after update of status on app.executions
  for each row when (new.parent_id is null and old.finished_at is distinct from new.finished_at)
  execute function app.wake_workflow_run();
create trigger tasks_wake_workflow after update of status on app.tasks
  for each row when (new.workflow_run_id is not null) execute function app.wake_workflow_run();
create trigger approvals_wake_workflow after update of status on app.approvals
  for each row when (new.workflow_run_id is not null and old.status = 'pending' and new.status <> 'pending')
  execute function app.wake_workflow_run();

-- Events that start workflows -----------------------------------------------------------------------------

create function app.queue_workflow_starts(p_tenant uuid, p_event text, p_subject uuid, p_source uuid) returns void
language sql set search_path = ''
as $$
  insert into app.workflow_starts (tenant_id, workflow_id, kind, subject_id, source_run_id, check_at)
  select p_tenant, w.id, 'event', p_subject, p_source, now()
  from app.workflows w where w.tenant_id = p_tenant and w.status = 'active' and w.event_kind = p_event
$$;
create function app.note_workflow_event() returns trigger
language plpgsql set search_path = ''
as $$
begin
  if tg_table_name = 'tasks' then
    perform app.queue_workflow_starts(new.tenant_id, case tg_op when 'INSERT' then 'task.created' else 'task.completed' end,
      new.id, new.source_run_id);
  elsif tg_table_name = 'documents' then
    perform app.queue_workflow_starts(new.tenant_id, 'document.ready', new.id, null);
  else
    perform app.queue_workflow_starts(new.tenant_id, 'approval.decided', new.id, null);
  end if;
  return null;
end $$;
create trigger tasks_created_event after insert on app.tasks
  for each row when (new.initiative_id is null) execute function app.note_workflow_event();
create trigger tasks_completed_event after update of status on app.tasks
  for each row when (new.initiative_id is null and old.status <> 'done' and new.status = 'done')
  execute function app.note_workflow_event();
create trigger documents_ready_event after update of text_status on app.documents
  for each row when (old.text_status = 'pending' and new.text_status <> 'pending')
  execute function app.note_workflow_event();
-- Only requests between people. Those of a task, a run or an AI employee belong to that work.
create trigger approvals_decided_event after update of status on app.approvals
  for each row when (old.status = 'pending' and new.status in ('approved', 'rejected')
    and num_nonnulls(new.agent_id, new.task_id, new.workflow_run_id) = 0)
  execute function app.note_workflow_event();

-- What the engine may do before it has a company context ---------------------------------------------------

create function app.engine_claim_workflow_run()
returns table (run_id uuid, tenant_id uuid, user_id uuid)
language sql security definer set search_path = ''
as $$
  update app.workflow_runs x set check_at = now() + interval '2 minutes'
  where x.id = (
    select r.id from app.workflow_runs r join app.tenants t on t.id = r.tenant_id and t.status = 'active'
    where r.check_at <= now() order by r.check_at limit 1 for update of r skip locked)
  returning x.id, x.tenant_id, x.requested_by
$$;

create function app.engine_claim_workflow_start()
returns table (start_id uuid, tenant_id uuid, user_id uuid)
language sql security definer set search_path = ''
as $$
  update app.workflow_starts x set check_at = now() + interval '2 minutes' from app.workflows w
  where w.id = x.workflow_id and x.id = (
    select s.id from app.workflow_starts s
      join app.tenants t on t.id = s.tenant_id and t.status = 'active'
      join app.workflows a on a.id = s.workflow_id and a.status = 'active'
    where s.check_at <= now() order by s.check_at limit 1 for update of s skip locked)
  returning x.id, x.tenant_id, w.activated_by
$$;

-- Tells people about late tasks: once when a task becomes late, and once a manager if it stays late.
-- Late work of an initiative is raised by the Chief of Staff instead.
create function app.engine_overdue_tasks() returns integer
language plpgsql security definer set search_path = ''
as $$
declare v record; v_count integer := 0; v_first boolean;
begin
  for v in
    select t.id, t.tenant_id, t.title, t.created_by, t.assignee_member_id, t.source_run_id, t.overdue_at, t.department_id
    from app.tasks t join app.company_settings s on s.tenant_id = t.tenant_id
      join app.tenants c on c.id = t.tenant_id and c.status = 'active'
    where t.status in ('open', 'in_progress', 'blocked') and t.initiative_id is null
      and t.due_on < (now() at time zone s.timezone)::date
      and (t.overdue_at is null or (t.escalated_at is null and s.escalate_after_days > 0
        and t.due_on + s.escalate_after_days < (now() at time zone s.timezone)::date))
    -- Companies that are busy right now are looked at next time, so nothing waits on a lock.
    order by t.due_on limit 200 for update of t skip locked for key share of c skip locked
  loop
    v_first := v.overdue_at is null;
    update app.tasks set overdue_at = coalesce(overdue_at, now()),
      escalated_at = case when v_first then escalated_at else now() end where id = v.id;
    if v_first then
      insert into app.notifications (tenant_id, user_id, kind, title, task_id)
      select v.tenant_id, m.user_id, 'task_overdue', left('Overdue: ' || v.title, 300), v.id
      from app.memberships m where m.tenant_id = v.tenant_id and m.status = 'active'
        and (m.id = v.assignee_member_id or m.user_id = v.created_by);
      perform app.queue_workflow_starts(v.tenant_id, 'task.overdue', v.id, v.source_run_id);
    else
      insert into app.notifications (tenant_id, user_id, kind, title, task_id)
      select v.tenant_id, l.user_id, 'task_escalated', left('Still overdue: ' || v.title, 300), v.id
      from app.task_leaders(v.tenant_id, v.department_id) l;
      insert into app.audit_log (tenant_id, actor_type, actor_label, action, target_type, target_id, target_label, details)
      values (v.tenant_id, 'system', 'Imboni', 'task.escalated', 'task', v.id::text, v.title, '{"reason": "Still overdue"}');
    end if;
    v_count := v_count + 1;
  end loop;
  return v_count;
end $$;

-- Who hears about a problem with a task: the department's manager, or the owners if there is none.
create function app.task_leaders(p_tenant uuid, p_department uuid) returns table (user_id uuid)
language sql stable set search_path = ''
as $$
  with manager as (
    select m.user_id from app.departments d join app.memberships m on m.id = d.manager_member_id and m.status = 'active'
    where d.tenant_id = p_tenant and d.id = p_department)
  select user_id from manager
  union
  select m.user_id from app.memberships m join app.roles r on r.id = m.role_id
  where m.tenant_id = p_tenant and m.status = 'active' and r.key = 'owner' and not exists (select from manager)
$$;

-- Security ---------------------------------------------------------------------------------------------------

do $$
declare t text;
begin
  foreach t in array array['projects', 'task_dependencies', 'task_documents', 'task_comments', 'workflows',
    'workflow_versions', 'workflow_runs', 'workflow_steps', 'workflow_logs', 'workflow_starts', 'webhook_connections'] loop
    execute format('alter table app.%I enable row level security', t);
    execute format('alter table app.%I force row level security', t);
    execute format('create policy %I on app.%I for all to imboni_api using (tenant_id = app.current_tenant_id())'
      ' with check (tenant_id = app.current_tenant_id())', t || '_tenant', t);
  end loop;
end $$;
create trigger projects_touch before update on app.projects for each row execute function app.touch_updated_at();
create trigger workflows_touch before update on app.workflows for each row execute function app.touch_updated_at();
create trigger webhook_connections_touch before update on app.webhook_connections for each row execute function app.touch_updated_at();

grant select, insert, update (name, description, department_id, due_on, status) on app.projects to imboni_api;
grant insert (project_id, parent_task_id, requires_approval, workflow_run_id, source_run_id),
  update (project_id, parent_task_id, requires_approval, progress, overdue_at, escalated_at) on app.tasks to imboni_api;
grant select, insert, delete on app.task_dependencies, app.task_documents to imboni_api;
grant select, insert on app.task_comments, app.workflow_logs, app.workflow_versions to imboni_api;
grant update (escalate_after_days) on app.company_settings to imboni_api;
grant select, insert, update (name, description, department_id, status, draft, revision, active_version_id, activated_by,
  activated_at, trigger, event_kind, run_hours, budget_micros) on app.workflows to imboni_api;
grant select, insert, update (status, message, deadline, check_at, finished_at) on app.workflow_runs to imboni_api;
grant select, insert, update (status, port, attempt, wake_at, input, output, error, task_id, execution_id, approval_id,
  delegated_by, started_at, finished_at) on app.workflow_steps to imboni_api;
grant select, insert, update (status, reason, run_id, check_at), delete on app.workflow_starts to imboni_api;
grant select, insert, update (name, host, secret_ciphertext, enabled, requires_approval, version, last_used_at, last_error),
  delete on app.webhook_connections to imboni_api;
grant update (max_workflows, max_workflow_runs_per_day) on app.plans to imboni_platform;

revoke all on function app.close_task_review(), app.wake_workflow_run(), app.note_workflow_event(),
  app.queue_workflow_starts(uuid, text, uuid, uuid), app.task_leaders(uuid, uuid), app.engine_claim_workflow_run(),
  app.engine_claim_workflow_start(), app.engine_overdue_tasks() from public;
grant execute on function app.queue_workflow_starts(uuid, text, uuid, uuid), app.task_leaders(uuid, uuid) to imboni_api;
grant execute on function app.engine_claim_workflow_run(), app.engine_claim_workflow_start(), app.engine_overdue_tasks() to imboni_worker;
