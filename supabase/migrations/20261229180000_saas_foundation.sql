-- Prompt 1: configurable roles, company settings, the operational workspace,
-- usage records, and roles for platform administration and background work.

do $$
declare r text;
begin
  foreach r in array array['imboni_platform', 'imboni_worker'] loop
    if not exists (select from pg_roles where rolname = r) then
      execute format('create role %I login noinherit nobypassrls nocreatedb nocreaterole', r);
    end if;
  end loop;
end $$;
grant usage on schema app to imboni_platform, imboni_worker;

-- Accounts and plans --------------------------------------------------------

alter table app.users add column status text not null default 'active'
  check (status in ('active', 'suspended', 'deactivated'));

alter table app.plans
  add column max_agents integer not null default 20 check (max_agents >= 0),
  add column max_storage_mb integer not null default 500 check (max_storage_mb >= 0),
  add column is_active boolean not null default true,
  add constraint plans_code_format check (code ~ '^[a-z][a-z0-9_]{1,39}$');

-- Company profile and settings ----------------------------------------------

alter table app.tenants
  add column legal_name text not null default '' check (char_length(legal_name) <= 200),
  add column registration_number text not null default '' check (char_length(registration_number) <= 60),
  add column industry text not null default '' check (char_length(industry) <= 100),
  add column website text not null default '' check (website = '' or (website ~ '^https?://' and char_length(website) <= 200)),
  add column about text not null default '' check (char_length(about) <= 2000);

create table app.company_settings (
  tenant_id uuid primary key references app.tenants (id),
  currency char(3) not null check (currency ~ '^[A-Z]{3}$'),
  timezone text not null,
  working_days smallint[] not null default '{1,2,3,4,5}'
    check (cardinality(working_days) between 1 and 7 and working_days <@ '{1,2,3,4,5,6,7}'::smallint[]),
  work_start time not null default '09:00',
  work_end time not null default '17:00',
  updated_at timestamptz not null default now(),
  check (work_start <> work_end)
);
comment on column app.company_settings.working_days is 'ISO weekdays: 1 is Monday, 7 is Sunday.';
insert into app.company_settings (tenant_id, currency, timezone, working_days, work_start, work_end)
select id, currency, timezone, working_days, work_start, work_end from app.tenants;
alter table app.tenants
  drop column currency, drop column timezone, drop column working_days,
  drop column work_start, drop column work_end;

-- Roles and permissions -----------------------------------------------------

create table app.permissions (
  code text primary key,
  area text not null,
  description text not null,
  -- Cannot be limited to one department, so a department-limited role cannot hold it.
  company_wide boolean not null default false,
  position smallint not null
);
insert into app.permissions (position, code, area, description, company_wide) values
  (10, 'workspace.update', 'Company', 'Change the company profile and settings', true),
  (11, 'workspace.deactivate', 'Company', 'Deactivate the company', true),
  (12, 'audit.read', 'Company', 'See the audit log', true),
  (13, 'integrations.manage', 'Company', 'Manage integrations', true),
  (20, 'members.read', 'People', 'See who belongs to the company', false),
  (21, 'members.manage', 'People', 'Invite, change and remove people', true),
  (22, 'roles.manage', 'People', 'Create and change roles', true),
  (30, 'departments.manage', 'Workforce', 'Create and change departments', true),
  (31, 'agents.read', 'Workforce', 'See AI employees', false),
  (32, 'agents.manage', 'Workforce', 'Create and change AI employees', true),
  (40, 'tasks.read', 'Work', 'See tasks', false),
  (41, 'tasks.create', 'Work', 'Create tasks', false),
  (42, 'tasks.manage', 'Work', 'Change any task', false),
  (50, 'messages.read', 'Communication', 'Read channels', false),
  (51, 'messages.send', 'Communication', 'Send messages', false),
  (52, 'channels.manage', 'Communication', 'Create and archive channels', true),
  (60, 'documents.read', 'Knowledge', 'See and download documents', false),
  (61, 'documents.upload', 'Knowledge', 'Upload documents', false),
  (62, 'documents.manage', 'Knowledge', 'Delete any document', false),
  (70, 'approvals.read', 'Governance', 'See approval requests', false),
  (71, 'approvals.request', 'Governance', 'Ask for approval', false),
  (72, 'approvals.decide', 'Governance', 'Approve or reject requests from others', false),
  (80, 'reports.read', 'Reports', 'See reports', false),
  (81, 'reports.create', 'Reports', 'Generate reports', false);

create table app.roles (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  key text check (key in ('owner', 'administrator', 'department_manager', 'supervisor', 'employee', 'read_only')),
  name text not null check (char_length(btrim(name)) between 2 and 60),
  description text not null default '' check (char_length(description) <= 300),
  department_scoped boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (tenant_id, id),
  unique (tenant_id, key),
  check (key is distinct from 'owner' or not department_scoped)
);
comment on column app.roles.key is 'Set for default roles, null for roles a company defines.';
create unique index roles_name_idx on app.roles (tenant_id, lower(name));

create table app.role_permissions (
  tenant_id uuid not null,
  role_id uuid not null,
  permission_code text not null references app.permissions (code),
  primary key (role_id, permission_code),
  foreign key (tenant_id, role_id) references app.roles (tenant_id, id) on delete cascade
);
create index role_permissions_tenant_idx on app.role_permissions (tenant_id, role_id);

create function app.seed_roles(p_tenant uuid) returns void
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
    when 'employee' then p.code in ('members.read', 'agents.read', 'tasks.read', 'tasks.create', 'messages.read',
      'messages.send', 'documents.read', 'documents.upload', 'approvals.read', 'approvals.request', 'reports.read')
    when 'read_only' then p.code in ('members.read', 'agents.read', 'tasks.read', 'messages.read',
      'documents.read', 'approvals.read', 'reports.read')
  end;
$$;
select app.seed_roles(id) from app.tenants;

-- Departments ---------------------------------------------------------------

create table app.departments (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  name text not null check (char_length(btrim(name)) between 2 and 80),
  description text not null default '' check (char_length(description) <= 500),
  manager_member_id uuid,
  is_archived boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (tenant_id, id),
  foreign key (tenant_id, manager_member_id) references app.memberships (tenant_id, id)
    on delete set null (manager_member_id)
);
create unique index departments_name_idx on app.departments (tenant_id, lower(name));
create index departments_manager_idx on app.departments (manager_member_id);

-- Move memberships and invitations from fixed role names to roles.
alter table app.memberships add column role_id uuid, add column department_id uuid;
alter table app.invitations add column role_id uuid, add column department_id uuid;
update app.memberships m set role_id = r.id from app.roles r
where r.tenant_id = m.tenant_id and r.key = case m.role when 'owner' then 'owner' when 'admin' then 'administrator'
  when 'manager' then 'department_manager' when 'member' then 'employee' else 'read_only' end;
update app.invitations i set role_id = r.id from app.roles r
where r.tenant_id = i.tenant_id and r.key = case i.role when 'admin' then 'administrator'
  when 'manager' then 'department_manager' when 'member' then 'employee' else 'read_only' end;
set constraints all immediate;
drop trigger memberships_keep_owner on app.memberships;
alter table app.memberships
  drop column role,
  alter column role_id set not null,
  add foreign key (tenant_id, role_id) references app.roles (tenant_id, id),
  add foreign key (tenant_id, department_id) references app.departments (tenant_id, id);
alter table app.invitations
  drop column role,
  alter column role_id set not null,
  add foreign key (tenant_id, role_id) references app.roles (tenant_id, id),
  add foreign key (tenant_id, department_id) references app.departments (tenant_id, id);
create index memberships_role_idx on app.memberships (tenant_id, role_id);
create index memberships_department_idx on app.memberships (tenant_id, department_id);
create index invitations_role_idx on app.invitations (tenant_id, role_id);
create index invitations_department_idx on app.invitations (tenant_id, department_id);

create or replace function app.require_active_owner() returns trigger
language plpgsql security definer set search_path = ''
as $$
declare v_owner_role uuid;
begin
  select id into v_owner_role from app.roles where tenant_id = old.tenant_id and key = 'owner';
  if old.role_id is distinct from v_owner_role then
    return null;
  end if;
  perform 1 from app.tenants where id = old.tenant_id for update;
  if found and not exists (
    select 1 from app.memberships
    where tenant_id = old.tenant_id and role_id = v_owner_role and status = 'active'
  ) then
    raise exception 'A workspace needs at least one active owner' using errcode = 'IM001';
  end if;
  return null;
end $$;
create constraint trigger memberships_keep_owner
after update or delete on app.memberships
deferrable initially deferred
for each row when (old.status = 'active')
execute function app.require_active_owner();

-- AI employees --------------------------------------------------------------

create table app.agents (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  department_id uuid,
  display_name text not null check (char_length(btrim(display_name)) between 1 and 80),
  hashtag text not null check (hashtag ~ '^[a-z][a-z0-9_]{1,29}$'),
  job_title text not null check (char_length(btrim(job_title)) between 2 and 120),
  biography text not null default '' check (char_length(biography) <= 2000),
  -- 'active' is added together with the engine that can run an agent.
  status text not null default 'inactive' check (status in ('inactive', 'archived')),
  created_by uuid not null references app.users (id),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (tenant_id, id),
  unique (tenant_id, hashtag),
  foreign key (tenant_id, department_id) references app.departments (tenant_id, id)
);
comment on column app.agents.hashtag is 'Without the # sign. Editable: always refer to an agent by id.';
create index agents_department_idx on app.agents (tenant_id, department_id);

-- Tasks ---------------------------------------------------------------------

create table app.tasks (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  department_id uuid,
  title text not null check (char_length(btrim(title)) between 2 and 200),
  description text not null default '' check (char_length(description) <= 5000),
  status text not null default 'open' check (status in ('open', 'in_progress', 'blocked', 'done', 'cancelled')),
  priority text not null default 'normal' check (priority in ('low', 'normal', 'high', 'urgent')),
  due_on date,
  assignee_member_id uuid,
  created_by uuid not null references app.users (id),
  completed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (tenant_id, id),
  check ((status = 'done') = (completed_at is not null)),
  foreign key (tenant_id, department_id) references app.departments (tenant_id, id),
  foreign key (tenant_id, assignee_member_id) references app.memberships (tenant_id, id)
    on delete set null (assignee_member_id)
);
create index tasks_list_idx on app.tasks (tenant_id, status, created_at desc);
create index tasks_department_idx on app.tasks (tenant_id, department_id);
create index tasks_assignee_idx on app.tasks (tenant_id, assignee_member_id);

-- Communication -------------------------------------------------------------

create table app.channels (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  name text not null check (name ~ '^[a-z0-9][a-z0-9-]{1,49}$'),
  description text not null default '' check (char_length(description) <= 300),
  is_archived boolean not null default false,
  created_by uuid not null references app.users (id),
  created_at timestamptz not null default now(),
  unique (tenant_id, id),
  unique (tenant_id, name)
);
create table app.messages (
  id bigint generated always as identity primary key,
  tenant_id uuid not null,
  channel_id uuid not null,
  author_user_id uuid not null references app.users (id),
  author_label text not null,
  body text not null check (char_length(btrim(body)) between 1 and 8000),
  created_at timestamptz not null default now(),
  foreign key (tenant_id, channel_id) references app.channels (tenant_id, id)
);
create index messages_channel_idx on app.messages (tenant_id, channel_id, id desc);

-- Documents -----------------------------------------------------------------

create table app.documents (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  department_id uuid,
  name text not null check (char_length(name) between 1 and 200),
  size_bytes bigint not null check (size_bytes > 0),
  sha256 bytea not null,
  uploaded_by uuid not null references app.users (id),
  created_at timestamptz not null default now(),
  unique (tenant_id, id),
  foreign key (tenant_id, department_id) references app.departments (tenant_id, id)
);
create index documents_recent_idx on app.documents (tenant_id, created_at desc);
create index documents_department_idx on app.documents (tenant_id, department_id);

-- No storage policies are added, so browsers cannot reach this bucket at all.
insert into storage.buckets (id, name, public, file_size_limit)
values ('documents', 'documents', false, 20971520) on conflict (id) do nothing;

-- Approvals, reports, integrations ------------------------------------------

create table app.approvals (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  department_id uuid,
  title text not null check (char_length(btrim(title)) between 2 and 200),
  details text not null default '' check (char_length(details) <= 5000),
  status text not null default 'pending' check (status in ('pending', 'approved', 'rejected', 'withdrawn')),
  requested_by uuid not null references app.users (id),
  decided_by uuid references app.users (id),
  decision_note text not null default '' check (char_length(decision_note) <= 1000),
  decided_at timestamptz,
  created_at timestamptz not null default now(),
  unique (tenant_id, id),
  constraint approvals_not_self_decided check (decided_by is null or decided_by <> requested_by),
  check ((status in ('approved', 'rejected')) = (decided_by is not null)),
  check ((status = 'pending') = (decided_at is null)),
  foreign key (tenant_id, department_id) references app.departments (tenant_id, id)
);
create index approvals_list_idx on app.approvals (tenant_id, status, created_at desc);
create index approvals_department_idx on app.approvals (tenant_id, department_id);

create table app.reports (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  kind text not null check (kind in ('company_activity')),
  period_start date not null,
  period_end date not null,
  timezone text not null,
  data jsonb not null,
  created_by uuid not null references app.users (id),
  created_at timestamptz not null default now(),
  unique (tenant_id, id),
  check (period_end >= period_start)
);
create index reports_recent_idx on app.reports (tenant_id, created_at desc);

create table app.integrations (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  provider text not null,
  status text not null check (status in ('connected', 'disconnected', 'error')),
  connected_by uuid not null references app.users (id),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (tenant_id, provider)
);
comment on table app.integrations is 'Stays empty until the first integration is built. Credentials will never be stored here.';

create table app.usage_records (
  tenant_id uuid not null references app.tenants (id),
  metric text not null check (metric in ('active_users', 'ai_employees', 'storage_bytes')),
  day date not null,
  quantity bigint not null check (quantity >= 0),
  recorded_at timestamptz not null default now(),
  primary key (tenant_id, metric, day)
);

-- Platform administration ---------------------------------------------------

create table app.platform_staff (
  user_id uuid primary key references app.users (id),
  role text not null default 'super_administrator' check (role in ('super_administrator')),
  is_active boolean not null default true,
  created_at timestamptz not null default now()
);
create table app.platform_settings (
  singleton boolean primary key default true check (singleton),
  registrations_open boolean not null default true,
  updated_at timestamptz not null default now()
);
insert into app.platform_settings default values;
create table app.platform_audit_log (
  id bigint generated always as identity primary key,
  actor_id uuid not null references app.users (id),
  actor_label text not null,
  action text not null,
  target_type text not null,
  target_id text not null,
  target_label text not null,
  details jsonb not null default '{}',
  created_at timestamptz not null default now()
);
create index platform_audit_recent_idx on app.platform_audit_log (created_at desc, id desc);
create table app.worker_jobs (
  name text primary key,
  last_success_at timestamptz,
  last_failure_at timestamptz,
  last_error text
);

-- Runs only for the database owner: this is how the first administrator is made.
create function app.grant_platform_administrator(p_email text) returns uuid
language plpgsql set search_path = ''
as $$
declare v_user uuid;
begin
  select id into v_user from app.users where email = lower(btrim(p_email));
  if v_user is null then
    raise exception 'No account uses %', p_email;
  end if;
  insert into app.platform_staff (user_id) values (v_user) on conflict (user_id) do update set is_active = true;
  return v_user;
end $$;

create function app.is_platform_staff() returns boolean
language sql stable security definer set search_path = ''
as $$
  select exists (
    select 1 from app.platform_staff s join app.users u on u.id = s.user_id
    where s.user_id = app.current_user_id() and s.is_active and u.status = 'active')
$$;

-- Functions that run before a workspace context exists ----------------------

create or replace function app.create_workspace(p_name text, p_country text, p_currency text, p_timezone text)
returns uuid
language plpgsql security definer set search_path = ''
as $$
declare
  v_user app.users;
  v_tenant uuid;
begin
  select u.* into v_user from app.users u join auth.users a on a.id = u.id
  where u.id = app.current_user_id() and u.status = 'active' and a.email_confirmed_at is not null;
  if v_user.id is null then
    raise exception 'A confirmed account is required' using errcode = 'IM002';
  end if;
  if not (select registrations_open from app.platform_settings) then
    raise exception 'Registrations are closed' using errcode = 'IM006';
  end if;

  insert into app.tenants (name, country, created_by)
  values (btrim(p_name), p_country, v_user.id) returning id into v_tenant;
  insert into app.company_settings (tenant_id, currency, timezone) values (v_tenant, p_currency, p_timezone);
  perform app.seed_roles(v_tenant);
  insert into app.memberships (tenant_id, user_id, role_id)
  select v_tenant, v_user.id, id from app.roles where tenant_id = v_tenant and key = 'owner';
  insert into app.subscriptions (tenant_id, plan_code, status, trial_ends_at)
  select v_tenant, code, 'trialing', now() + make_interval(days => trial_days) from app.plans where code = 'trial';
  insert into app.channels (tenant_id, name, description, created_by)
  values (v_tenant, 'general', 'For everyone in the company', v_user.id);
  insert into app.audit_log (tenant_id, actor_type, actor_id, actor_label, action, target_type, target_id, target_label)
  values (v_tenant, 'user', v_user.id, coalesce(nullif(v_user.full_name, ''), v_user.email),
          'workspace.created', 'workspace', v_tenant::text, btrim(p_name));
  return v_tenant;
end $$;

drop function app.preview_invitation(bytea);
create function app.preview_invitation(p_token_hash bytea)
returns table (workspace_name text, role_name text, role_description text, expires_at timestamptz)
language sql stable security definer set search_path = ''
as $$
  select t.name, r.name, r.description, i.expires_at
  from app.invitations i
  join app.tenants t on t.id = i.tenant_id and t.status = 'active'
  join app.roles r on r.id = i.role_id
  join app.users u on u.id = app.current_user_id() and u.email = i.email
  where i.token_hash = p_token_hash and i.status = 'pending' and i.expires_at > now()
$$;

create or replace function app.accept_invitation(p_token_hash bytea) returns uuid
language plpgsql security definer set search_path = ''
as $$
declare
  v_user app.users;
  v_inv app.invitations;
  v_tenant uuid;
  v_membership uuid;
begin
  select u.* into v_user from app.users u join auth.users a on a.id = u.id
  where u.id = app.current_user_id() and u.status = 'active' and a.email_confirmed_at is not null;
  if v_user.id is null then
    raise exception 'A confirmed account is required' using errcode = 'IM002';
  end if;

  -- Lock the tenant first, as every other membership change does.
  select tenant_id into v_tenant from app.invitations where token_hash = p_token_hash;
  perform 1 from app.tenants where id = v_tenant and status = 'active' for update;
  if not found then
    raise exception 'Invitation is not valid' using errcode = 'IM003';
  end if;

  select * into v_inv from app.invitations
  where token_hash = p_token_hash and status = 'pending' and expires_at > now() and email = v_user.email
  for update;
  if v_inv.id is null then
    raise exception 'Invitation is not valid' using errcode = 'IM003';
  end if;
  if exists (select 1 from app.memberships where tenant_id = v_tenant and user_id = v_user.id) then
    raise exception 'Already a member' using errcode = 'IM004';
  end if;
  if (select count(*) from app.memberships where tenant_id = v_tenant and status = 'active')
     >= (select p.max_users from app.subscriptions s join app.plans p on p.code = s.plan_code where s.tenant_id = v_tenant) then
    raise exception 'User limit reached' using errcode = 'IM005';
  end if;

  insert into app.memberships (tenant_id, user_id, role_id, department_id)
  values (v_tenant, v_user.id, v_inv.role_id, v_inv.department_id) returning id into v_membership;
  update app.invitations set status = 'accepted', resolved_at = now() where id = v_inv.id;
  insert into app.audit_log (tenant_id, actor_type, actor_id, actor_label, action, target_type, target_id, target_label, details)
  select v_tenant, 'user', v_user.id, coalesce(nullif(v_user.full_name, ''), v_user.email),
    'member.joined', 'member', v_membership::text, v_user.email, jsonb_build_object('role', r.name)
  from app.roles r where r.id = v_inv.role_id;
  return v_tenant;
end $$;

-- Closes the caller's own account. The owner check runs at commit and refuses
-- this if any company would be left without an owner.
create function app.deactivate_account() returns void
language plpgsql security definer set search_path = ''
as $$
declare v_user uuid := app.current_user_id();
begin
  perform 1 from app.tenants where id in (select tenant_id from app.memberships where user_id = v_user)
  order by id for update;
  insert into app.audit_log (tenant_id, actor_type, actor_id, actor_label, action, target_type, target_id, target_label)
  select m.tenant_id, 'user', u.id, coalesce(nullif(u.full_name, ''), u.email),
    'member.account_deactivated', 'member', m.id::text, u.email
  from app.memberships m join app.users u on u.id = m.user_id
  where m.user_id = v_user and m.status = 'active';
  update app.memberships set status = 'suspended' where user_id = v_user and status = 'active';
  update app.users set status = 'deactivated' where id = v_user;
end $$;

-- Background work: the only things the worker may do ------------------------

create function app.worker_expire_invitations() returns integer
language sql security definer set search_path = ''
as $$
  with expired as (
    update app.invitations set status = 'expired', resolved_at = now()
    where status = 'pending' and expires_at <= now() returning 1)
  select count(*)::integer from expired
$$;

-- One reading per company, metric and UTC day. Running it again refreshes today's.
create function app.worker_record_usage() returns integer
language sql security definer set search_path = ''
as $$
  with readings as (
    select t.id as tenant_id, x.metric, x.quantity
    from app.tenants t cross join lateral (values
      ('active_users', (select count(*) from app.memberships m where m.tenant_id = t.id and m.status = 'active')),
      ('ai_employees', (select count(*) from app.agents a where a.tenant_id = t.id and a.status <> 'archived')),
      ('storage_bytes', (select coalesce(sum(d.size_bytes), 0)::bigint from app.documents d where d.tenant_id = t.id))
    ) as x (metric, quantity)
    where t.status <> 'cancelled'
  ), saved as (
    insert into app.usage_records (tenant_id, metric, day, quantity)
    select tenant_id, metric, (now() at time zone 'UTC')::date, quantity from readings
    on conflict (tenant_id, metric, day) do update set quantity = excluded.quantity, recorded_at = now()
    returning 1)
  select count(*)::integer from saved
$$;

create function app.worker_report(p_job text, p_error text) returns void
language sql security definer set search_path = ''
as $$
  insert into app.worker_jobs (name, last_success_at, last_failure_at, last_error)
  values (p_job, case when p_error is null then now() end, case when p_error is not null then now() end, left(p_error, 500))
  on conflict (name) do update set
    last_success_at = coalesce(excluded.last_success_at, worker_jobs.last_success_at),
    last_failure_at = coalesce(excluded.last_failure_at, worker_jobs.last_failure_at),
    last_error = excluded.last_error
$$;

-- Row level security --------------------------------------------------------

do $$
declare t text;
begin
  foreach t in array array['company_settings', 'permissions', 'roles', 'role_permissions', 'departments', 'agents',
    'tasks', 'channels', 'messages', 'documents', 'approvals', 'reports', 'integrations', 'usage_records',
    'platform_staff', 'platform_settings', 'platform_audit_log', 'worker_jobs'] loop
    execute format('alter table app.%I enable row level security', t);
    execute format('alter table app.%I force row level security', t);
  end loop;
  foreach t in array array['company_settings', 'departments', 'agents', 'tasks', 'channels', 'messages',
    'documents', 'approvals', 'reports', 'integrations', 'usage_records'] loop
    execute format('create policy %I on app.%I for all to imboni_api using (tenant_id = app.current_tenant_id())'
      ' with check (tenant_id = app.current_tenant_id())', t || '_tenant', t);
  end loop;
  foreach t in array array['company_settings', 'roles', 'departments', 'agents', 'tasks', 'integrations', 'platform_settings'] loop
    execute format('create trigger %I before update on app.%I for each row execute function app.touch_updated_at()', t || '_touch', t);
  end loop;
end $$;

create policy permissions_read on app.permissions for select to imboni_api using (true);

-- Also readable for one's own memberships, to name the role in the company list.
create policy roles_read on app.roles for select to imboni_api
  using (tenant_id = app.current_tenant_id() or exists (
    select 1 from app.memberships m where m.role_id = roles.id and m.user_id = app.current_user_id()));
create policy roles_insert on app.roles for insert to imboni_api
  with check (tenant_id = app.current_tenant_id() and key is null);
create policy roles_update on app.roles for update to imboni_api
  using (tenant_id = app.current_tenant_id() and key is distinct from 'owner')
  with check (tenant_id = app.current_tenant_id());
create policy roles_delete on app.roles for delete to imboni_api
  using (tenant_id = app.current_tenant_id() and key is null);

create policy role_permissions_read on app.role_permissions for select to imboni_api
  using (tenant_id = app.current_tenant_id());
create policy role_permissions_insert on app.role_permissions for insert to imboni_api
  with check (tenant_id = app.current_tenant_id() and not exists (
    select 1 from app.roles r where r.id = role_id and r.key = 'owner'));
create policy role_permissions_delete on app.role_permissions for delete to imboni_api
  using (tenant_id = app.current_tenant_id() and not exists (
    select 1 from app.roles r where r.id = role_id and r.key = 'owner'));

-- A company can close itself, but only the platform can reopen or unsuspend it.
drop policy tenants_update on app.tenants;
create policy tenants_update on app.tenants for update to imboni_api
  using (id = app.current_tenant_id() and status = 'active')
  with check (id = app.current_tenant_id() and status in ('active', 'cancelled'));

-- Grants to the company API -------------------------------------------------

grant update (legal_name, registration_number, industry, website, about, status) on app.tenants to imboni_api;
grant select, update (currency, timezone, working_days, work_start, work_end) on app.company_settings to imboni_api;
grant select on app.permissions, app.usage_records, app.integrations to imboni_api;
grant select, insert, update (name, description, department_scoped), delete on app.roles to imboni_api;
grant select, insert, delete on app.role_permissions to imboni_api;
grant update (role_id, department_id) on app.memberships to imboni_api;
grant select, insert, update (name, description, manager_member_id, is_archived) on app.departments to imboni_api;
grant select, insert, update (department_id, display_name, hashtag, job_title, biography, status) on app.agents to imboni_api;
grant select, insert, update (department_id, title, description, status, priority, due_on, assignee_member_id, completed_at)
  on app.tasks to imboni_api;
grant select, insert, update (description, is_archived) on app.channels to imboni_api;
grant select, insert on app.messages, app.reports to imboni_api;
grant select, insert, delete on app.documents to imboni_api;
grant select, insert, update (status, decided_by, decision_note, decided_at) on app.approvals to imboni_api;

-- Grants to platform administration: accounts and billing, never content ----

do $$
declare t text;
begin
  foreach t in array array['tenants', 'users', 'memberships', 'roles', 'subscriptions', 'plans', 'usage_records',
    'platform_staff', 'platform_settings', 'platform_audit_log', 'worker_jobs'] loop
    execute format('grant select on app.%I to imboni_platform', t);
    execute format('create policy %I on app.%I for all to imboni_platform using (app.is_platform_staff())'
      ' with check (app.is_platform_staff())', t || '_platform', t);
  end loop;
end $$;
grant update (status) on app.tenants, app.users to imboni_platform;
grant update (plan_code, status, trial_ends_at) on app.subscriptions to imboni_platform;
grant insert, update (name, max_users, max_agents, max_storage_mb, trial_days, is_active) on app.plans to imboni_platform;
grant insert, update (is_active) on app.platform_staff to imboni_platform;
grant update (registrations_open) on app.platform_settings to imboni_platform;
grant insert on app.platform_audit_log to imboni_platform;
-- Tells a company what the platform did to it. Writing only: staff cannot read the company's log.
grant insert on app.audit_log to imboni_platform;
create policy audit_append_platform on app.audit_log for insert to imboni_platform
  with check (app.is_platform_staff() and actor_type = 'system' and actor_id is null);

revoke all on all functions in schema app from public;
grant execute on function app.preview_invitation(bytea), app.deactivate_account() to imboni_api;
grant execute on function app.current_user_id(), app.is_platform_staff() to imboni_platform;
grant execute on function app.worker_expire_invitations(), app.worker_record_usage(), app.worker_report(text, text) to imboni_worker;
