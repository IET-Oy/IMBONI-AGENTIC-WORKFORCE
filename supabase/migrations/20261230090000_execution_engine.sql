-- Prompt 3: AI providers, budgets, the execution engine, tools, memory and notifications.

-- Permissions ----------------------------------------------------------------

insert into app.permissions (position, code, area, description, company_wide) values
  (14, 'ai.manage', 'Company', 'Manage AI providers, budgets and limits', true),
  (33, 'executions.start', 'Workforce', 'Ask AI employees to do work', false),
  (34, 'executions.read', 'Workforce', 'See all AI work and what it cost', false);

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
    when 'supervisor' then not p.company_wide and p.code not in ('documents.manage', 'reports.create')
    when 'employee' then p.code in ('members.read', 'agents.read', 'executions.start', 'tasks.read', 'tasks.create',
      'messages.read', 'messages.send', 'documents.read', 'documents.upload', 'approvals.read', 'approvals.request',
      'reports.read')
    when 'read_only' then p.code in ('members.read', 'agents.read', 'tasks.read', 'messages.read',
      'documents.read', 'approvals.read', 'reports.read')
  end;
$$;
insert into app.role_permissions (tenant_id, role_id, permission_code)
select r.tenant_id, r.id, p.code from app.roles r cross join app.permissions p
where p.code in ('ai.manage', 'executions.start', 'executions.read') and case r.key
  when 'owner' then true
  when 'administrator' then true
  when 'department_manager' then not p.company_wide
  when 'supervisor' then not p.company_wide
  when 'employee' then p.code = 'executions.start'
  else false end;

-- Plan limits and the platform-wide stop --------------------------------------

alter table app.plans
  add column max_ai_runs_per_day integer not null default 50 check (max_ai_runs_per_day >= 0),
  -- What a company may spend each month on the platform's own provider keys.
  add column monthly_ai_credit_usd integer not null default 20 check (monthly_ai_credit_usd >= 0),
  add column max_model_tier text not null default 'advanced' check (max_model_tier in ('economy', 'standard', 'advanced'));
alter table app.platform_settings add column ai_paused boolean not null default false;

-- Providers, policy and budgets ------------------------------------------------

create table app.ai_connections (
  tenant_id uuid not null references app.tenants (id),
  provider text not null check (provider ~ '^[a-z][a-z0-9_]{1,29}$'),
  enabled boolean not null default false,
  key_ciphertext bytea,
  key_hint text check (char_length(key_hint) <= 8),
  key_set_at timestamptz,
  last_checked_at timestamptz,
  last_check_error text,
  updated_at timestamptz not null default now(),
  primary key (tenant_id, provider),
  check ((key_ciphertext is null) = (key_hint is null))
);
comment on column app.ai_connections.key_ciphertext is 'AES-256-GCM, bound to the company and provider. The key that opens it is never in the database.';

create table app.ai_policies (
  tenant_id uuid primary key references app.tenants (id),
  paused boolean not null default false,
  fallback text not null default 'same_provider' check (fallback in ('none', 'same_provider', 'any_provider')),
  monthly_budget_micros bigint not null default 50000000 check (monthly_budget_micros >= 0),
  run_budget_micros bigint not null default 2000000 check (run_budget_micros > 0),
  max_steps smallint not null default 20 check (max_steps between 2 and 60),
  max_minutes smallint not null default 15 check (max_minutes between 1 and 60),
  updated_at timestamptz not null default now()
);
comment on column app.ai_policies.monthly_budget_micros is 'Millionths of a US dollar, the currency providers charge in.';
insert into app.ai_policies (tenant_id) select id from app.tenants;
create function app.add_ai_policy() returns trigger
language plpgsql security definer set search_path = ''
as $$ begin insert into app.ai_policies (tenant_id) values (new.id); return null; end $$;
create trigger tenants_ai_policy after insert on app.tenants for each row execute function app.add_ai_policy();

create table app.ai_budgets (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  department_id uuid,
  agent_id uuid,
  monthly_micros bigint not null check (monthly_micros >= 0),
  unique (tenant_id, department_id),
  unique (tenant_id, agent_id),
  check (num_nonnulls(department_id, agent_id) = 1),
  foreign key (tenant_id, department_id) references app.departments (tenant_id, id),
  foreign key (tenant_id, agent_id) references app.agents (tenant_id, id)
);

-- Runs -------------------------------------------------------------------------

create table app.executions (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  task_id uuid not null,
  agent_id uuid not null,
  agent_version integer,
  department_id uuid,
  parent_id uuid,
  root_id uuid not null,
  depth smallint not null default 0 check (depth between 0 and 2),
  requested_by uuid not null references app.users (id),
  instruction text not null default '' check (char_length(instruction) <= 5000),
  category text not null default 'general' check (category in ('general', 'writing', 'summary', 'analysis', 'planning')),
  complexity text not null check (complexity in ('simple', 'standard', 'complex')),
  status text not null default 'queued' check (status in ('queued', 'running', 'waiting_approval', 'waiting_colleague', 'succeeded', 'failed', 'cancelled')),
  plan jsonb,
  result jsonb,
  error_code text,
  error_message text,
  attempt smallint not null default 0,
  max_attempts smallint not null default 4,
  available_at timestamptz not null default now(),
  lease_token uuid,
  lease_until timestamptz,
  cancel_requested_at timestamptz,
  started_at timestamptz,
  finished_at timestamptz,
  created_at timestamptz not null default now(),
  unique (tenant_id, id),
  check ((status in ('succeeded', 'failed', 'cancelled')) = (finished_at is not null)),
  check ((status = 'running') = (lease_token is not null)),
  check ((parent_id is null) = (depth = 0)),
  foreign key (tenant_id, task_id) references app.tasks (tenant_id, id),
  foreign key (tenant_id, agent_id) references app.agents (tenant_id, id),
  foreign key (tenant_id, department_id) references app.departments (tenant_id, id),
  foreign key (tenant_id, parent_id) references app.executions (tenant_id, id),
  foreign key (tenant_id, root_id) references app.executions (tenant_id, id)
);
create unique index executions_one_live_per_task_idx on app.executions (task_id)
  where parent_id is null and status not in ('succeeded', 'failed', 'cancelled');
create index executions_recent_idx on app.executions (tenant_id, created_at desc);
create index executions_task_idx on app.executions (tenant_id, task_id, created_at desc);
create index executions_agent_idx on app.executions (tenant_id, agent_id, created_at desc);
create index executions_department_idx on app.executions (tenant_id, department_id);
create index executions_parent_idx on app.executions (tenant_id, parent_id);
create index executions_root_idx on app.executions (tenant_id, root_id);
create index executions_queue_idx on app.executions (available_at) where status in ('queued', 'running');

create table app.execution_events (
  id bigint generated always as identity primary key,
  tenant_id uuid not null references app.tenants (id),
  execution_id uuid not null,
  kind text not null,
  -- 'model' marks text a model wrote. It is a suggestion, not something that happened.
  origin text not null check (origin in ('system', 'model', 'person')),
  message text not null check (char_length(message) <= 2000),
  details jsonb not null default '{}',
  created_at timestamptz not null default now(),
  foreign key (tenant_id, execution_id) references app.executions (tenant_id, id)
);
comment on table app.execution_events is 'Append-only trace of a run.';
create index execution_events_run_idx on app.execution_events (tenant_id, execution_id, id);

create table app.execution_checkpoints (
  tenant_id uuid not null references app.tenants (id),
  execution_id uuid not null,
  checkpoint_id text not null,
  parent_checkpoint_id text,
  type text not null,
  checkpoint bytea not null,
  metadata_type text not null,
  metadata bytea not null,
  primary key (execution_id, checkpoint_id),
  foreign key (tenant_id, execution_id) references app.executions (tenant_id, id)
);
create index execution_checkpoints_tenant_idx on app.execution_checkpoints (tenant_id, execution_id);
create table app.execution_checkpoint_writes (
  tenant_id uuid not null references app.tenants (id),
  execution_id uuid not null,
  checkpoint_id text not null,
  graph_task_id text not null,
  position integer not null,
  channel text not null,
  type text not null,
  value bytea not null,
  primary key (execution_id, checkpoint_id, graph_task_id, position),
  foreign key (tenant_id, execution_id) references app.executions (tenant_id, id)
);
create index execution_checkpoint_writes_tenant_idx on app.execution_checkpoint_writes (tenant_id, execution_id);

create table app.tool_calls (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  execution_id uuid not null,
  -- The model's own reference. Unique in a run, so a repeated step finds the first attempt.
  call_ref text not null,
  tool text not null,
  arguments jsonb not null,
  risk text not null check (risk in ('low', 'medium', 'high')),
  status text not null check (status in ('waiting_approval', 'waiting_colleague', 'succeeded', 'failed', 'refused')),
  approval_id uuid,
  child_execution_id uuid,
  output jsonb,
  created_at timestamptz not null default now(),
  finished_at timestamptz,
  unique (tenant_id, id),
  unique (execution_id, call_ref),
  foreign key (tenant_id, execution_id) references app.executions (tenant_id, id),
  foreign key (tenant_id, approval_id) references app.approvals (tenant_id, id),
  foreign key (tenant_id, child_execution_id) references app.executions (tenant_id, id)
);
create index tool_calls_run_idx on app.tool_calls (tenant_id, execution_id, created_at);
create index tool_calls_approval_idx on app.tool_calls (tenant_id, approval_id);
create index tool_calls_child_idx on app.tool_calls (tenant_id, child_execution_id);

-- Approvals bound to one exact action ------------------------------------------

alter table app.approvals
  add column agent_id uuid,
  add column execution_id uuid,
  add column tool text,
  add column arguments jsonb,
  add column action_hash bytea,
  add column expires_at timestamptz,
  add column used_at timestamptz,
  add foreign key (tenant_id, agent_id) references app.agents (tenant_id, id),
  add foreign key (tenant_id, execution_id) references app.executions (tenant_id, id),
  add constraint approvals_agent_action check (num_nonnulls(agent_id, execution_id, tool, action_hash, expires_at) in (0, 5)),
  add constraint approvals_used_once check (used_at is null or status = 'approved'),
  drop constraint approvals_status_check,
  add constraint approvals_status_check check (status in ('pending', 'approved', 'rejected', 'withdrawn', 'expired')),
  -- An AI employee proposed it, so the person it works for may decide. People still can't approve their own requests.
  drop constraint approvals_not_self_decided,
  add constraint approvals_not_self_decided check (agent_id is not null or decided_by is null or decided_by <> requested_by);
create index approvals_agent_idx on app.approvals (tenant_id, agent_id);
create index approvals_execution_idx on app.approvals (tenant_id, execution_id);

create function app.wake_execution() returns trigger
language plpgsql set search_path = ''
as $$
begin
  -- Locks the run first: either the engine sees this decision, or we see that it is waiting.
  perform 1 from app.executions where id = new.execution_id for update;
  update app.executions set status = 'queued', available_at = now()
  where id = new.execution_id and status = 'waiting_approval';
  return null;
end $$;
create trigger approvals_wake after update of status on app.approvals
  for each row when (new.execution_id is not null and old.status = 'pending' and new.status <> 'pending')
  execute function app.wake_execution();

create function app.wake_parent() returns trigger
language plpgsql set search_path = ''
as $$
begin
  perform 1 from app.executions where id = new.parent_id for update;
  update app.executions set status = 'queued', available_at = now()
  where id = new.parent_id and status = 'waiting_colleague';
  return null;
end $$;
create trigger executions_wake_parent after update of status on app.executions
  for each row when (new.parent_id is not null and old.finished_at is null and new.finished_at is not null)
  execute function app.wake_parent();

-- Every request to a provider, with its cost ------------------------------------

alter table app.ai_requests
  drop constraint ai_requests_purpose_check,
  add constraint ai_requests_purpose_check check (purpose in ('profile_draft', 'profile_test', 'plan', 'work')),
  add column execution_id uuid,
  add column agent_id uuid,
  add column department_id uuid,
  add column task_id uuid,
  add column key_source text not null default 'platform' check (key_source in ('platform', 'company')),
  add column simulated boolean not null default false,
  add column served_model text,
  add column cached_tokens integer,
  add column cost_micros bigint,
  add column reserved_micros bigint not null default 0,
  add column latency_ms integer,
  add column error_code text,
  add foreign key (tenant_id, execution_id) references app.executions (tenant_id, id),
  add foreign key (tenant_id, agent_id) references app.agents (tenant_id, id),
  add foreign key (tenant_id, department_id) references app.departments (tenant_id, id),
  add foreign key (tenant_id, task_id) references app.tasks (tenant_id, id);
comment on column app.ai_requests.reserved_micros is 'The most the call could cost. Counted until the real cost is known, and kept if it never is.';
create index ai_requests_execution_idx on app.ai_requests (tenant_id, execution_id);
create index ai_requests_agent_idx on app.ai_requests (tenant_id, agent_id, created_at desc);
create index ai_requests_department_idx on app.ai_requests (tenant_id, department_id, created_at desc);
create index ai_requests_task_idx on app.ai_requests (tenant_id, task_id);

-- Memory and drafts --------------------------------------------------------------

create table app.agent_memories (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  agent_id uuid not null,
  -- With a task: only for that task. Without one: for all of this AI employee's work.
  task_id uuid,
  content text not null check (char_length(btrim(content)) between 1 and 1000),
  status text not null check (status in ('suggested', 'active')),
  execution_id uuid,
  written_by text not null,
  created_at timestamptz not null default now(),
  unique (tenant_id, id),
  foreign key (tenant_id, agent_id) references app.agents (tenant_id, id),
  foreign key (tenant_id, task_id) references app.tasks (tenant_id, id),
  foreign key (tenant_id, execution_id) references app.executions (tenant_id, id)
);
create index agent_memories_agent_idx on app.agent_memories (tenant_id, agent_id, created_at desc);
create index agent_memories_task_idx on app.agent_memories (tenant_id, task_id);
create index agent_memories_execution_idx on app.agent_memories (tenant_id, execution_id);

create table app.drafts (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  execution_id uuid not null,
  agent_id uuid not null,
  kind text not null check (kind in ('report', 'email')),
  title text not null check (char_length(title) <= 200),
  recipient text not null default '' check (char_length(recipient) <= 300),
  body text not null check (char_length(body) <= 50000),
  created_at timestamptz not null default now(),
  unique (tenant_id, id),
  foreign key (tenant_id, execution_id) references app.executions (tenant_id, id),
  foreign key (tenant_id, agent_id) references app.agents (tenant_id, id)
);
comment on table app.drafts is 'Written by an AI employee for a person to check. Nothing here has been sent.';
create index drafts_execution_idx on app.drafts (tenant_id, execution_id);
create index drafts_agent_idx on app.drafts (tenant_id, agent_id);

-- Documents AI employees can search -----------------------------------------------

alter table app.documents
  add column ai_shared boolean not null default false,
  add column text_status text not null default 'pending' check (text_status in ('pending', 'ready', 'unsupported', 'failed')),
  add column text_lease_until timestamptz,
  add column text_attempts smallint not null default 0;
comment on column app.documents.ai_shared is 'Every AI employee may search it. Otherwise only those it is linked to, directly or through their department.';
create index documents_unread_idx on app.documents (created_at) where text_status = 'pending';
create table app.document_chunks (
  tenant_id uuid not null references app.tenants (id),
  document_id uuid not null,
  position integer not null,
  content text not null check (char_length(content) <= 4000),
  -- 'simple' treats every language alike.
  words tsvector generated always as (to_tsvector('simple', content)) stored,
  primary key (document_id, position),
  foreign key (tenant_id, document_id) references app.documents (tenant_id, id) on delete cascade
);
create index document_chunks_tenant_idx on app.document_chunks (tenant_id, document_id);
create index document_chunks_words_idx on app.document_chunks using gin (words);

-- Work done by AI employees, on behalf of a person ----------------------------------

alter table app.messages add column author_agent_id uuid,
  add foreign key (tenant_id, author_agent_id) references app.agents (tenant_id, id);
alter table app.tasks add column created_by_agent_id uuid,
  add foreign key (tenant_id, created_by_agent_id) references app.agents (tenant_id, id);
create index messages_agent_idx on app.messages (tenant_id, author_agent_id);
create index tasks_created_by_agent_idx on app.tasks (tenant_id, created_by_agent_id);
comment on column app.messages.author_user_id is 'The person. If author_agent_id is set, the AI employee wrote it while working for them.';

create table app.notifications (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  user_id uuid not null references app.users (id),
  kind text not null check (kind in ('run_succeeded', 'run_failed', 'run_waiting', 'run_needs_person')),
  title text not null check (char_length(title) <= 300),
  execution_id uuid not null,
  read_at timestamptz,
  created_at timestamptz not null default now(),
  foreign key (tenant_id, execution_id) references app.executions (tenant_id, id)
);
create index notifications_mine_idx on app.notifications (tenant_id, user_id, created_at desc);
create index notifications_execution_idx on app.notifications (tenant_id, execution_id);

-- What the engine may do before it has a company context ------------------------------
-- It learns which run to do. All work on the run then happens as imboni_api, under RLS.

create function app.engine_claim(p_seconds integer)
returns table (execution_id uuid, tenant_id uuid, user_id uuid, lease_token uuid, recovered boolean)
language plpgsql security definer set search_path = ''
as $$
declare v app.executions;
begin
  if (select s.ai_paused from app.platform_settings s) then return; end if;
  select e.* into v from app.executions e
    join app.tenants t on t.id = e.tenant_id and t.status = 'active'
    join app.ai_policies p on p.tenant_id = e.tenant_id and not p.paused
  where ((e.status = 'queued' and e.available_at <= now()) or (e.status = 'running' and e.lease_until < now()))
    -- One busy company can't hold every worker.
    and (select count(*) from app.executions r
         where r.tenant_id = e.tenant_id and r.status = 'running' and r.lease_until >= now()) < 5
  order by e.available_at limit 1
  for update of e skip locked;
  if v.id is null then return; end if;
  return query
    update app.executions x set status = 'running', lease_token = gen_random_uuid(),
      lease_until = now() + make_interval(secs => p_seconds),
      attempt = x.attempt + case when v.status = 'running' then 1 else 0 end,
      started_at = coalesce(x.started_at, now())
    where x.id = v.id
    returning x.id, x.tenant_id, x.requested_by, x.lease_token, v.status = 'running';
end $$;

create function app.engine_renew(p_execution uuid, p_token uuid, p_seconds integer) returns text
language plpgsql security definer set search_path = ''
as $$
declare v_cancel timestamptz; v_stop boolean;
begin
  update app.executions set lease_until = now() + make_interval(secs => p_seconds)
  where id = p_execution and lease_token = p_token returning cancel_requested_at into v_cancel;
  if not found then return 'lost'; end if;
  if v_cancel is not null then return 'cancel'; end if;
  select s.ai_paused or p.paused into v_stop
  from app.executions e join app.ai_policies p on p.tenant_id = e.tenant_id, app.platform_settings s
  where e.id = p_execution;
  return case when v_stop then 'pause' else 'ok' end;
end $$;

create function app.engine_expire_approvals() returns integer
language sql security definer set search_path = ''
as $$
  with expired as (
    update app.approvals set status = 'expired', decided_at = now()
    where status = 'pending' and expires_at <= now() returning 1)
  select count(*)::integer from expired
$$;

create function app.engine_claim_document()
returns table (document_id uuid, tenant_id uuid, name text)
language sql security definer set search_path = ''
as $$
  -- Three tries, then a person can see that it didn't work.
  update app.documents set text_status = 'failed'
  where text_status = 'pending' and text_attempts >= 3 and text_lease_until < now();
  update app.documents d set text_lease_until = now() + interval '5 minutes', text_attempts = d.text_attempts + 1
  where d.id = (
    select x.id from app.documents x
    where x.text_status = 'pending' and x.text_attempts < 3 and coalesce(x.text_lease_until, '-infinity') < now()
    order by x.created_at limit 1 for update skip locked)
  returning d.id, d.tenant_id, d.name
$$;

-- Security ------------------------------------------------------------------------------

do $$
declare t text;
begin
  foreach t in array array['ai_connections', 'ai_policies', 'ai_budgets', 'executions', 'execution_events',
    'execution_checkpoints', 'execution_checkpoint_writes', 'tool_calls', 'agent_memories', 'drafts',
    'document_chunks', 'notifications'] loop
    execute format('alter table app.%I enable row level security', t);
    execute format('alter table app.%I force row level security', t);
    if t <> 'notifications' then
      execute format('create policy %I on app.%I for all to imboni_api using (tenant_id = app.current_tenant_id())'
        ' with check (tenant_id = app.current_tenant_id())', t || '_tenant', t);
    end if;
  end loop;
end $$;
-- Only one's own, but the engine may write one for a manager.
create policy notifications_mine on app.notifications for select to imboni_api
  using (tenant_id = app.current_tenant_id() and user_id = app.current_user_id());
create policy notifications_read on app.notifications for update to imboni_api
  using (tenant_id = app.current_tenant_id() and user_id = app.current_user_id())
  with check (tenant_id = app.current_tenant_id() and user_id = app.current_user_id());
create policy notifications_write on app.notifications for insert to imboni_api
  with check (tenant_id = app.current_tenant_id());

create trigger ai_connections_touch before update on app.ai_connections for each row execute function app.touch_updated_at();
create trigger ai_policies_touch before update on app.ai_policies for each row execute function app.touch_updated_at();

grant select, insert, update (enabled, key_ciphertext, key_hint, key_set_at, last_checked_at, last_check_error)
  on app.ai_connections to imboni_api;
grant select, update (paused, fallback, monthly_budget_micros, run_budget_micros, max_steps, max_minutes)
  on app.ai_policies to imboni_api;
grant select, insert, delete on app.ai_budgets to imboni_api;
grant select, insert, update (agent_version, department_id, status, plan, result, error_code, error_message, attempt,
  available_at, lease_token, lease_until, cancel_requested_at, finished_at) on app.executions to imboni_api;
grant select, insert on app.execution_events, app.drafts to imboni_api;
grant select, insert, update, delete on app.execution_checkpoints, app.execution_checkpoint_writes to imboni_api;
grant select, insert, update (status, approval_id, child_execution_id, output, finished_at) on app.tool_calls to imboni_api;
grant update (used_at) on app.approvals to imboni_api;
grant update (served_model, cached_tokens, cost_micros, latency_ms, error_code) on app.ai_requests to imboni_api;
grant select, insert, update (status), delete on app.agent_memories to imboni_api;
grant update (ai_shared, text_status, text_lease_until) on app.documents to imboni_api;
grant select, insert on app.document_chunks to imboni_api;
grant select, insert, update (read_at) on app.notifications to imboni_api;
-- The platform-wide stop is shown to companies. No other setting is.
grant select (ai_paused) on app.platform_settings to imboni_api;
create policy platform_settings_stop on app.platform_settings for select to imboni_api using (true);

grant update (max_ai_runs_per_day, monthly_ai_credit_usd, max_model_tier) on app.plans to imboni_platform;
grant update (ai_paused) on app.platform_settings to imboni_platform;

revoke all on function app.add_ai_policy(), app.wake_execution(), app.wake_parent(), app.engine_claim(integer),
  app.engine_renew(uuid, uuid, integer), app.engine_expire_approvals(), app.engine_claim_document() from public;
grant execute on function app.engine_claim(integer), app.engine_renew(uuid, uuid, integer),
  app.engine_expire_approvals(), app.engine_claim_document() to imboni_worker;
