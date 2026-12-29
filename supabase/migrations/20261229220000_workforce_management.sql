-- Prompt 2: departments, AI employee profiles, templates, history and portraits.

-- Departments ---------------------------------------------------------------

alter table app.departments
  add column status text not null default 'active' check (status in ('active', 'inactive', 'archived')),
  add column parent_id uuid,
  add column template_code text,
  -- Objectives, KPIs, procedures, notes and limits. The API validates the shape.
  add column config jsonb not null default '{}' check (jsonb_typeof(config) = 'object'),
  add foreign key (tenant_id, parent_id) references app.departments (tenant_id, id),
  add check (parent_id <> id);
update app.departments set status = 'archived' where is_archived;
alter table app.departments drop column is_archived;
create index departments_parent_idx on app.departments (tenant_id, parent_id);
create unique index departments_template_idx on app.departments (tenant_id, template_code);
comment on column app.departments.template_code is 'Which default department this started as. Never changes.';

-- AI employees --------------------------------------------------------------

create table app.agent_portraits (
  id uuid primary key,
  tenant_id uuid not null references app.tenants (id),
  size_bytes integer not null check (size_bytes > 0),
  created_by uuid not null references app.users (id),
  created_at timestamptz not null default now(),
  unique (tenant_id, id)
);
comment on table app.agent_portraits is 'The image is in the private portraits bucket under {tenant_id}/{id}. Never changed, only replaced.';

alter table app.agents
  drop constraint agents_status_check,
  add constraint agents_status_check check (status in ('draft', 'active', 'inactive', 'archived')),
  alter column status set default 'draft',
  add column autonomy text not null default 'advisory'
    check (autonomy in ('advisory', 'assisted', 'approved_autonomous', 'controlled_autonomous')),
  add column manager_agent_id uuid,
  add column manager_member_id uuid,
  add column portrait_id uuid,
  add column template_code text,
  add column version integer not null default 1 check (version > 0),
  -- Everything else in the profile. The API validates the shape.
  add column config jsonb not null default '{}' check (jsonb_typeof(config) = 'object'),
  add foreign key (tenant_id, manager_agent_id) references app.agents (tenant_id, id),
  add foreign key (tenant_id, manager_member_id) references app.memberships (tenant_id, id)
    on delete set null (manager_member_id),
  add foreign key (tenant_id, portrait_id) references app.agent_portraits (tenant_id, id),
  add check (manager_agent_id <> id),
  add check (manager_agent_id is null or manager_member_id is null);
comment on column app.agents.status is '''active'' means it can be given tasks. Running them needs the AI engine.';
create index agents_manager_agent_idx on app.agents (tenant_id, manager_agent_id);
create index agents_manager_member_idx on app.agents (tenant_id, manager_member_id);
create index agents_portrait_idx on app.agents (tenant_id, portrait_id);

create table app.agent_hashtags (
  tenant_id uuid not null references app.tenants (id),
  hashtag text not null check (hashtag ~ '^[a-z][a-z0-9_]{1,29}$'),
  agent_id uuid not null,
  created_at timestamptz not null default now(),
  primary key (tenant_id, hashtag),
  foreign key (tenant_id, agent_id) references app.agents (tenant_id, id)
);
comment on table app.agent_hashtags is 'Every hashtag an agent has had. A retired one stays reserved, so old mentions still find it.';
create index agent_hashtags_agent_idx on app.agent_hashtags (tenant_id, agent_id);
insert into app.agent_hashtags (tenant_id, hashtag, agent_id) select tenant_id, hashtag, id from app.agents;

create function app.reserve_hashtag() returns trigger
language plpgsql set search_path = ''
as $$
begin
  insert into app.agent_hashtags (tenant_id, hashtag, agent_id)
  values (new.tenant_id, new.hashtag, new.id) on conflict (tenant_id, hashtag) do nothing;
  if not exists (select 1 from app.agent_hashtags h
      where h.tenant_id = new.tenant_id and h.hashtag = new.hashtag and h.agent_id = new.id) then
    raise exception 'Hashtag is reserved' using errcode = 'unique_violation';
  end if;
  return null;
end $$;
create trigger agents_reserve_hashtag after insert or update of hashtag on app.agents
  for each row execute function app.reserve_hashtag();

create table app.agent_collaborators (
  tenant_id uuid not null references app.tenants (id),
  agent_id uuid not null,
  collaborator_id uuid not null,
  primary key (agent_id, collaborator_id),
  check (agent_id <> collaborator_id),
  foreign key (tenant_id, agent_id) references app.agents (tenant_id, id),
  foreign key (tenant_id, collaborator_id) references app.agents (tenant_id, id)
);
create index agent_collaborators_reverse_idx on app.agent_collaborators (tenant_id, collaborator_id);

alter table app.documents add unique (tenant_id, id);
create table app.agent_documents (
  tenant_id uuid not null references app.tenants (id),
  agent_id uuid not null,
  document_id uuid not null,
  primary key (agent_id, document_id),
  foreign key (tenant_id, agent_id) references app.agents (tenant_id, id),
  foreign key (tenant_id, document_id) references app.documents (tenant_id, id) on delete cascade
);
create index agent_documents_document_idx on app.agent_documents (tenant_id, document_id);
create table app.department_documents (
  tenant_id uuid not null references app.tenants (id),
  department_id uuid not null,
  document_id uuid not null,
  primary key (department_id, document_id),
  foreign key (tenant_id, department_id) references app.departments (tenant_id, id),
  foreign key (tenant_id, document_id) references app.documents (tenant_id, id) on delete cascade
);
create index department_documents_document_idx on app.department_documents (tenant_id, document_id);

create table app.agent_versions (
  tenant_id uuid not null references app.tenants (id),
  agent_id uuid not null,
  version integer not null check (version > 0),
  reason text not null check (reason in ('created', 'edited', 'default_restored', 'version_restored')),
  profile jsonb not null,
  changes jsonb not null default '{}',
  changed_by uuid references app.users (id),
  changed_by_label text not null,
  created_at timestamptz not null default now(),
  primary key (agent_id, version),
  foreign key (tenant_id, agent_id) references app.agents (tenant_id, id)
);
comment on table app.agent_versions is 'Append-only. One full profile for every saved change.';
create index agent_versions_tenant_idx on app.agent_versions (tenant_id, created_at desc);

create table app.agent_templates (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  name text not null check (char_length(btrim(name)) between 2 and 80),
  description text not null default '' check (char_length(description) <= 500),
  template_code text,
  portrait_id uuid,
  profile jsonb not null check (jsonb_typeof(profile) = 'object'),
  created_by uuid not null references app.users (id),
  created_at timestamptz not null default now(),
  unique (tenant_id, id),
  foreign key (tenant_id, portrait_id) references app.agent_portraits (tenant_id, id)
);
create unique index agent_templates_name_idx on app.agent_templates (tenant_id, lower(name));
create index agent_templates_portrait_idx on app.agent_templates (tenant_id, portrait_id);

-- Tasks and messages refer to an agent by id ---------------------------------

alter table app.tasks
  add column assignee_agent_id uuid,
  add foreign key (tenant_id, assignee_agent_id) references app.agents (tenant_id, id),
  add check (assignee_agent_id is null or assignee_member_id is null);
create index tasks_assignee_agent_idx on app.tasks (tenant_id, assignee_agent_id);

alter table app.messages add unique (tenant_id, id);
create table app.message_mentions (
  tenant_id uuid not null references app.tenants (id),
  message_id bigint not null,
  agent_id uuid not null,
  hashtag text not null,
  primary key (message_id, agent_id, hashtag),
  foreign key (tenant_id, message_id) references app.messages (tenant_id, id),
  foreign key (tenant_id, agent_id) references app.agents (tenant_id, id)
);
create index message_mentions_agent_idx on app.message_mentions (tenant_id, agent_id, message_id desc);

-- Requests to AI providers ---------------------------------------------------

create table app.ai_requests (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  purpose text not null check (purpose in ('profile_draft', 'profile_test')),
  provider text not null,
  model text not null,
  status text not null default 'started' check (status in ('started', 'succeeded', 'failed')),
  input_tokens integer,
  output_tokens integer,
  requested_by uuid not null references app.users (id),
  created_at timestamptz not null default now(),
  finished_at timestamptz
);
comment on table app.ai_requests is 'Written before each call, so the daily limit counts calls in progress. Holds no prompts or answers.';
create index ai_requests_daily_idx on app.ai_requests (tenant_id, created_at desc);

-- Files ----------------------------------------------------------------------

-- No storage policies, so browsers cannot reach this bucket at all.
insert into storage.buckets (id, name, public, file_size_limit)
values ('portraits', 'portraits', false, 1048576) on conflict (id) do nothing;

-- Security -------------------------------------------------------------------

do $$
declare t text;
begin
  foreach t in array array['agent_portraits', 'agent_hashtags', 'agent_collaborators', 'agent_documents',
    'department_documents', 'agent_versions', 'agent_templates', 'message_mentions', 'ai_requests'] loop
    execute format('alter table app.%I enable row level security', t);
    execute format('alter table app.%I force row level security', t);
    execute format('create policy %I on app.%I for all to imboni_api using (tenant_id = app.current_tenant_id())'
      ' with check (tenant_id = app.current_tenant_id())', t || '_tenant', t);
  end loop;
end $$;

grant update (status, parent_id, config) on app.departments to imboni_api;
grant update (autonomy, manager_agent_id, manager_member_id, portrait_id, version, config)
  on app.agents to imboni_api;
grant update (assignee_agent_id) on app.tasks to imboni_api;
grant select, insert, delete on app.agent_portraits, app.agent_collaborators, app.agent_documents,
  app.department_documents, app.agent_templates to imboni_api;
grant select, insert on app.agent_hashtags, app.agent_versions, app.message_mentions to imboni_api;
grant select, insert, update (status, input_tokens, output_tokens, finished_at) on app.ai_requests to imboni_api;
revoke all on function app.reserve_hashtag() from public;

-- Portraits count towards a company's storage. Only the storage line differs from before.
create or replace function app.worker_record_usage() returns integer
language sql security definer set search_path = ''
as $$
  with readings as (
    select t.id as tenant_id, x.metric, x.quantity
    from app.tenants t cross join lateral (values
      ('active_users', (select count(*) from app.memberships m where m.tenant_id = t.id and m.status = 'active')),
      ('ai_employees', (select count(*) from app.agents a where a.tenant_id = t.id and a.status <> 'archived')),
      ('storage_bytes', (select coalesce(sum(d.size_bytes), 0)::bigint from app.documents d where d.tenant_id = t.id)
        + (select coalesce(sum(p.size_bytes), 0)::bigint from app.agent_portraits p where p.tenant_id = t.id))
    ) as x (metric, quantity)
    where t.status <> 'cancelled'
  ), saved as (
    insert into app.usage_records (tenant_id, metric, day, quantity)
    select tenant_id, metric, (now() at time zone 'UTC')::date, quantity from readings
    on conflict (tenant_id, metric, day) do update set quantity = excluded.quantity, recorded_at = now()
    returning 1)
  select count(*)::integer from saved
$$;
