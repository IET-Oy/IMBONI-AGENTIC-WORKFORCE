-- What the default AI employees need to do their whole job: records of each department, a way to ask
-- a person for a missing document, answers in a task's conversation, and the systems that a company
-- has explicitly authorised for security checks.

-- Permissions ------------------------------------------------------------------------------

insert into app.permissions (position, code, area, description, company_wide) values
  (47, 'records.read', 'Work', 'See the records that departments keep', false),
  (48, 'records.write', 'Work', 'Add and change records', false),
  (49, 'records.manage', 'Work', 'Set up records, and delete them', false);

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
    when 'supervisor' then not p.company_wide and p.code not in ('documents.manage', 'reports.create', 'workflows.manage',
      'records.manage')
    when 'employee' then p.code in ('members.read', 'agents.read', 'executions.start', 'tasks.read', 'tasks.create',
      'messages.read', 'messages.send', 'documents.read', 'documents.upload', 'approvals.read', 'approvals.request',
      'reports.read', 'workflows.run', 'records.read', 'records.write')
    when 'read_only' then p.code in ('members.read', 'agents.read', 'tasks.read', 'messages.read',
      'documents.read', 'approvals.read', 'reports.read', 'records.read')
  end;
$$;
insert into app.role_permissions (tenant_id, role_id, permission_code)
select r.tenant_id, r.id, p.code from app.roles r cross join app.permissions p
where p.code in ('records.read', 'records.write', 'records.manage') and case r.key
  when 'owner' then true
  when 'administrator' then true
  when 'department_manager' then true
  when 'supervisor' then p.code <> 'records.manage'
  when 'employee' then p.code <> 'records.manage'
  when 'read_only' then p.code = 'records.read'
  else false end;

-- Records ----------------------------------------------------------------------------------

create table app.registers (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  department_id uuid not null,
  template_code text,
  name text not null check (char_length(btrim(name)) between 2 and 80),
  description text not null default '' check (char_length(description) <= 500),
  visibility text not null default 'department' check (visibility in ('department', 'company')),
  fields jsonb not null check (jsonb_typeof(fields) = 'array' and jsonb_array_length(fields) between 1 and 30),
  created_by uuid not null references app.users (id),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (tenant_id, id),
  foreign key (tenant_id, department_id) references app.departments (tenant_id, id)
);
comment on table app.registers is 'A list that a department keeps, such as its invoices or assets.';
comment on column app.registers.visibility is 'department: its members and people who manage all records. company: everyone who may see records.';
create unique index registers_name_idx on app.registers (tenant_id, department_id, lower(name));
create unique index registers_template_idx on app.registers (tenant_id, template_code);
create index registers_created_by_idx on app.registers (created_by);
create trigger registers_touch before update on app.registers for each row execute function app.touch_updated_at();

create table app.records (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  register_id uuid not null,
  title text not null check (char_length(btrim(title)) between 1 and 200),
  field_values jsonb not null default '{}' check (jsonb_typeof(field_values) = 'object'),
  created_by uuid not null references app.users (id),
  -- Set when an AI employee did it for that person.
  created_by_agent_id uuid,
  updated_by uuid not null references app.users (id),
  updated_by_agent_id uuid,
  version integer not null default 1 check (version > 0),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (tenant_id, id),
  foreign key (tenant_id, register_id) references app.registers (tenant_id, id) on delete cascade,
  foreign key (tenant_id, created_by_agent_id) references app.agents (tenant_id, id),
  foreign key (tenant_id, updated_by_agent_id) references app.agents (tenant_id, id)
);
create index records_register_idx on app.records (tenant_id, register_id, updated_at desc, id);
create index records_created_by_idx on app.records (created_by);
create index records_updated_by_idx on app.records (updated_by);
create index records_created_by_agent_idx on app.records (tenant_id, created_by_agent_id);
create index records_updated_by_agent_idx on app.records (tenant_id, updated_by_agent_id);
create trigger records_touch before update on app.records for each row execute function app.touch_updated_at();

create function app.manages_all_records() returns boolean
language sql stable security definer set search_path = ''
as $$
  select exists (
    select from app.memberships m join app.roles r on r.id = m.role_id
    where m.tenant_id = app.current_tenant_id() and m.user_id = app.current_user_id() and m.status = 'active'
      and (r.key = 'owner' or (not r.department_scoped and exists (
        select from app.role_permissions p where p.role_id = r.id and p.permission_code = 'records.manage'))))
$$;

-- Missing documents ------------------------------------------------------------------------

create table app.document_requests (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  execution_id uuid not null,
  task_id uuid not null,
  agent_id uuid not null,
  requested_from uuid not null references app.users (id),
  title text not null check (char_length(btrim(title)) between 1 and 200),
  reason text not null default '' check (char_length(reason) <= 2000),
  status text not null default 'pending' check (status in ('pending', 'received', 'not_available', 'withdrawn')),
  document_id uuid,
  note text not null default '' check (char_length(note) <= 1000),
  answered_by uuid references app.users (id),
  answered_at timestamptz,
  created_at timestamptz not null default now(),
  unique (tenant_id, id),
  foreign key (tenant_id, execution_id) references app.executions (tenant_id, id),
  foreign key (tenant_id, task_id) references app.tasks (tenant_id, id),
  foreign key (tenant_id, agent_id) references app.agents (tenant_id, id),
  foreign key (tenant_id, document_id) references app.documents (tenant_id, id) on delete set null (document_id),
  check ((status = 'pending') = (answered_at is null))
);
comment on table app.document_requests is 'A file that an AI employee needs from a person. Its work waits for the answer.';
create index document_requests_open_idx on app.document_requests (tenant_id, status, created_at desc);
create index document_requests_execution_idx on app.document_requests (tenant_id, execution_id);
create index document_requests_task_idx on app.document_requests (tenant_id, task_id);
create index document_requests_agent_idx on app.document_requests (tenant_id, agent_id);
create index document_requests_document_idx on app.document_requests (tenant_id, document_id);
create index document_requests_from_idx on app.document_requests (requested_from);
create index document_requests_answered_by_idx on app.document_requests (answered_by);
create trigger document_requests_wake after update of status on app.document_requests
  for each row when (old.status = 'pending' and new.status <> 'pending')
  execute function app.wake_execution();

alter table app.tool_calls
  add column document_request_id uuid,
  add foreign key (tenant_id, document_request_id) references app.document_requests (tenant_id, id);
create index tool_calls_document_request_idx on app.tool_calls (tenant_id, document_request_id);

-- The file is of no use before it has been checked and read, so the work also waits for that.
create function app.wake_for_document() returns trigger
language plpgsql security definer set search_path = ''
as $$
begin
  perform 1 from app.executions e where e.tenant_id = new.tenant_id and e.id in (
    select execution_id from app.document_requests where tenant_id = new.tenant_id and document_id = new.id)
    order by e.id for update;
  update app.executions e set status = 'queued', available_at = now()
  where e.tenant_id = new.tenant_id and e.status = 'waiting_approval' and e.id in (
    select execution_id from app.document_requests where tenant_id = new.tenant_id and document_id = new.id);
  return null;
end $$;
create trigger documents_wake after update of text_status on app.documents
  for each row when (old.text_status = 'pending' and new.text_status <> 'pending')
  execute function app.wake_for_document();

-- Conversations on a task ------------------------------------------------------------------

alter table app.executions
  add column comment_id uuid,
  add foreign key (tenant_id, comment_id) references app.task_comments (tenant_id, id);
comment on column app.executions.comment_id is 'The message it was asked with. Its answer goes below that.';
create index executions_comment_idx on app.executions (tenant_id, comment_id);

-- Systems that may be checked ---------------------------------------------------------------

create table app.authorised_systems (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  name text not null check (char_length(btrim(name)) between 2 and 120),
  kind text not null check (kind in ('website', 'application', 'server', 'network', 'cloud', 'devices', 'other')),
  -- Only a website can be looked at from here.
  address text not null default '' check (char_length(address) <= 500),
  scope text not null check (char_length(btrim(scope)) between 3 and 1000),
  valid_until date not null,
  authorised_by uuid not null references app.users (id),
  created_at timestamptz not null default now(),
  revoked_at timestamptz,
  revoked_by uuid references app.users (id),
  unique (tenant_id, id),
  check (kind <> 'website' or address <> ''),
  check ((revoked_at is null) = (revoked_by is null))
);
comment on table app.authorised_systems is 'A person confirmed that the company may have this system checked, what is allowed, and until when.';
create index authorised_systems_tenant_idx on app.authorised_systems (tenant_id, created_at desc);
create index authorised_systems_by_idx on app.authorised_systems (authorised_by);
create index authorised_systems_revoked_by_idx on app.authorised_systems (revoked_by);

-- Isolation --------------------------------------------------------------------------------

do $$
declare t text;
begin
  foreach t in array array['registers', 'records', 'document_requests', 'authorised_systems'] loop
    execute format('alter table app.%I enable row level security', t);
    execute format('alter table app.%I force row level security', t);
    execute format('create policy %I on app.%I for all to imboni_api using (tenant_id = app.current_tenant_id())'
      ' with check (tenant_id = app.current_tenant_id())', t || '_tenant', t);
  end loop;
end $$;
create policy registers_visible on app.registers as restrictive for all to imboni_api
  using (visibility = 'company' or department_id = (select app.my_department()) or (select app.manages_all_records()));
create policy records_visible on app.records as restrictive for all to imboni_api
  using (register_id in (select id from app.registers));

grant select, insert, delete, update (name, description, visibility, fields, department_id) on app.registers to imboni_api;
grant select, insert, delete, update (title, field_values, updated_by, updated_by_agent_id, version) on app.records to imboni_api;
grant select, insert, update (status, document_id, note, answered_by, answered_at) on app.document_requests to imboni_api;
grant select, insert, update (revoked_at, revoked_by) on app.authorised_systems to imboni_api;

revoke all on function app.manages_all_records(), app.wake_for_document() from public;
grant execute on function app.manages_all_records() to imboni_api;
