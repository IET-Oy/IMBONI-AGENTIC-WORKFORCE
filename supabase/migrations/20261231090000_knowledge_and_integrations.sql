-- Knowledge, memory and integrations (Prompt 6).

create extension if not exists vector with schema extensions;

-- How a company keeps and searches its knowledge ---------------------------------------------------

create table app.knowledge_settings (
  tenant_id uuid primary key references app.tenants (id),
  -- Search by meaning sends the text of files to this AI provider, so a company switches it on itself.
  meaning_provider text check (meaning_provider in ('openai', 'google')),
  -- Languages to expect in scans and pictures.
  ocr_languages text[] not null default '{eng}' check (cardinality(ocr_languages) between 1 and 3),
  -- Days until something is deleted. Empty: kept until a person deletes it.
  conversation_file_days integer default 365 check (conversation_file_days between 1 and 3650),
  task_file_days integer check (task_file_days between 1 and 3650),
  task_note_days integer default 180 check (task_note_days between 1 and 3650),
  agent_note_days integer check (agent_note_days between 1 and 3650),
  updated_at timestamptz not null default now()
);
insert into app.knowledge_settings (tenant_id) select id from app.tenants;
create function app.add_knowledge_settings() returns trigger
language plpgsql security definer set search_path = ''
as $$ begin insert into app.knowledge_settings (tenant_id) values (new.id); return null; end $$;
create trigger tenants_knowledge_settings after insert on app.tenants for each row execute function app.add_knowledge_settings();
create trigger knowledge_settings_touch before update on app.knowledge_settings for each row execute function app.touch_updated_at();

-- Documents ------------------------------------------------------------------------------------------

alter table app.documents
  add column version integer not null default 1 check (version >= 1),
  -- Only the library is knowledge. A file of a task or a conversation belongs to that alone.
  add column origin text not null default 'library' check (origin in ('library', 'task', 'conversation')),
  add column description text not null default '' check (char_length(description) <= 500),
  add column visibility text not null default 'company' check (visibility in ('company', 'department', 'restricted')),
  add column category text not null default 'other' check (category in ('policy', 'procedure', 'contract', 'finance',
    'report', 'personnel', 'technical', 'marketing', 'correspondence', 'other')),
  add column category_source text not null default 'suggested' check (category_source in ('suggested', 'person')),
  add column confidential boolean not null default false,
  add column delete_on date,
  add column text_method text check (text_method in ('text', 'ocr')),
  add column text_error text check (char_length(text_error) <= 300),
  -- The model that every passage of this version was indexed with.
  add column meaning_model text,
  add column meaning_error text check (char_length(meaning_error) <= 300),
  add column meaning_lease_until timestamptz,
  add column meaning_attempts smallint not null default 0,
  add constraint documents_department_needed check (visibility <> 'department' or department_id is not null),
  add constraint documents_not_for_everyone check (not ai_shared or (origin = 'library' and not confidential and visibility = 'company'));
comment on column app.documents.visibility is 'company: everyone who may see documents. department: that department. restricted: the uploader and people who manage all documents.';
create index documents_expiry_idx on app.documents (delete_on) where delete_on is not null;

create table app.document_versions (
  tenant_id uuid not null references app.tenants (id),
  document_id uuid not null,
  number integer not null check (number >= 1),
  name text not null check (char_length(name) between 1 and 200),
  size_bytes bigint not null check (size_bytes > 0),
  sha256 bytea not null,
  storage_key text not null unique,
  note text not null default '' check (char_length(note) <= 300),
  uploaded_by uuid not null references app.users (id),
  created_at timestamptz not null default now(),
  primary key (document_id, number),
  foreign key (tenant_id, document_id) references app.documents (tenant_id, id) on delete cascade
);
create index document_versions_tenant_idx on app.document_versions (tenant_id, document_id);
insert into app.document_versions (tenant_id, document_id, number, name, size_bytes, sha256, storage_key, uploaded_by, created_at)
select tenant_id, id, 1, name, size_bytes, sha256, tenant_id || '/' || id, uploaded_by, created_at from app.documents;

-- Passages of the current version only. "place" says where in the file, such as "Page 3".
alter table app.document_chunks
  add column place text not null default '' check (char_length(place) <= 120),
  add column embedding extensions.vector(1536);
comment on column app.document_chunks.embedding is 'Compared one by one within the files a person and an AI employee may read. An approximate index would search first and check access later, and miss results.';

-- Files to delete from storage. Filled in the same transaction, so a file is never forgotten.
create table app.file_removals (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  storage_key text not null,
  try_at timestamptz not null default now(),
  created_at timestamptz not null default now()
);
create index file_removals_due_idx on app.file_removals (try_at);
create index file_removals_tenant_idx on app.file_removals (tenant_id);
create function app.note_file_removal() returns trigger
language plpgsql security definer set search_path = ''
as $$ begin insert into app.file_removals (tenant_id, storage_key) values (old.tenant_id, old.storage_key); return null; end $$;
create trigger document_versions_removed after delete on app.document_versions
  for each row execute function app.note_file_removal();

create table app.message_documents (
  tenant_id uuid not null references app.tenants (id),
  message_id bigint not null,
  document_id uuid not null,
  primary key (message_id, document_id),
  foreign key (tenant_id, message_id) references app.messages (tenant_id, id),
  foreign key (tenant_id, document_id) references app.documents (tenant_id, id) on delete cascade
);
create index message_documents_document_idx on app.message_documents (tenant_id, document_id);

-- Every version of a file counts towards a company's storage.
create function app.storage_used() returns bigint
language sql stable security definer set search_path = ''
as $$
  select (select coalesce(sum(size_bytes), 0)::bigint from app.document_versions where tenant_id = app.current_tenant_id())
    + (select coalesce(sum(size_bytes), 0)::bigint from app.agent_portraits where tenant_id = app.current_tenant_id())
$$;
create or replace function app.worker_record_usage() returns integer
language sql security definer set search_path = ''
as $$
  with readings as (
    select t.id as tenant_id, x.metric, x.quantity
    from app.tenants t cross join lateral (values
      ('active_users', (select count(*) from app.memberships m where m.tenant_id = t.id and m.status = 'active')),
      ('ai_employees', (select count(*) from app.agents a where a.tenant_id = t.id and a.status <> 'archived')),
      ('storage_bytes', (select coalesce(sum(d.size_bytes), 0)::bigint from app.document_versions d where d.tenant_id = t.id)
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

-- Memory ---------------------------------------------------------------------------------------------------

alter table app.agent_memories add column expires_on date;
create index agent_memories_expiry_idx on app.agent_memories (expires_on) where expires_on is not null;
-- The files an AI employee had read when it wrote a note. Someone who may not see one of them doesn't get the note.
create table app.memory_documents (
  tenant_id uuid not null references app.tenants (id),
  memory_id uuid not null,
  document_id uuid not null,
  primary key (memory_id, document_id),
  foreign key (tenant_id, memory_id) references app.agent_memories (tenant_id, id) on delete cascade,
  foreign key (tenant_id, document_id) references app.documents (tenant_id, id) on delete cascade
);
create index memory_documents_document_idx on app.memory_documents (tenant_id, document_id);
-- Deleting a file also deletes what was noted from it.
create function app.forget_document() returns trigger
language plpgsql security definer set search_path = ''
as $$
begin
  delete from app.agent_memories m using app.memory_documents l
  where l.document_id = old.id and m.id = l.memory_id;
  return old;
end $$;
create trigger documents_forgotten before delete on app.documents for each row execute function app.forget_document();

alter table app.ai_requests
  drop constraint ai_requests_purpose_check,
  add constraint ai_requests_purpose_check check (purpose in ('profile_draft', 'profile_test', 'plan', 'work', 'index', 'search'));

-- Only knowledge starts workflows: not a file someone attached to a message.
drop trigger documents_ready_event on app.documents;
create trigger documents_ready_event after update of text_status on app.documents
  for each row when (old.text_status = 'pending' and new.text_status <> 'pending' and new.origin = 'library')
  execute function app.note_workflow_event();

-- Integrations ----------------------------------------------------------------------------------------------

-- Never used: it could hold no credentials.
drop table app.integrations;

create table app.integration_connections (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  connector text not null check (char_length(connector) between 1 and 40),
  name text not null check (char_length(btrim(name)) between 2 and 80),
  -- authenticated: the service accepted the sign-in. operational: a real request worked as well.
  status text not null check (status in ('authenticated', 'operational', 'error', 'disconnected')),
  enabled boolean not null default true,
  -- mine: only work asked for by the person who connected it. company: anyone's.
  audience text not null default 'mine' check (audience in ('mine', 'company')),
  -- What the service calls this account, and settings that are no secret.
  account text not null default '' check (char_length(account) <= 200),
  settings jsonb not null default '{}',
  scopes text[] not null default '{}',
  secret_ciphertext bytea,
  secret_expires_at timestamptz,
  simulated boolean not null default false,
  tested_at timestamptz,
  last_used_at timestamptz,
  last_error text check (char_length(last_error) <= 500),
  connected_by uuid not null references app.users (id),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (tenant_id, id),
  -- Disconnecting removes the credentials. The history stays.
  check ((status = 'disconnected') = (secret_ciphertext is null)),
  check (status <> 'operational' or tested_at is not null)
);
create unique index integration_connections_name_idx on app.integration_connections (tenant_id, lower(name)) where status <> 'disconnected';
create trigger integration_connections_touch before update on app.integration_connections for each row execute function app.touch_updated_at();

create table app.integration_agents (
  tenant_id uuid not null references app.tenants (id),
  connection_id uuid not null,
  agent_id uuid not null,
  primary key (connection_id, agent_id),
  foreign key (tenant_id, connection_id) references app.integration_connections (tenant_id, id) on delete cascade,
  foreign key (tenant_id, agent_id) references app.agents (tenant_id, id)
);
create index integration_agents_agent_idx on app.integration_agents (tenant_id, agent_id);

create table app.integration_events (
  id bigint generated always as identity primary key,
  tenant_id uuid not null references app.tenants (id),
  connection_id uuid not null,
  kind text not null check (kind in ('connected', 'tested', 'used', 'renewed', 'changed', 'disconnected')),
  succeeded boolean not null,
  -- What was asked for and how it went. Never what was found, and never a credential.
  message text not null check (char_length(message) <= 500),
  actor text not null check (char_length(actor) <= 200),
  execution_id uuid,
  created_at timestamptz not null default now(),
  foreign key (tenant_id, connection_id) references app.integration_connections (tenant_id, id) on delete cascade,
  foreign key (tenant_id, execution_id) references app.executions (tenant_id, id)
);
create index integration_events_recent_idx on app.integration_events (tenant_id, connection_id, id desc);
create index integration_events_execution_idx on app.integration_events (tenant_id, execution_id);

-- A sign-in at another service that is under way. Used once, by the same person, within ten minutes.
create table app.integration_sign_ins (
  state_hash bytea primary key,
  tenant_id uuid not null references app.tenants (id),
  user_id uuid not null references app.users (id),
  connector text not null,
  name text not null,
  connection_id uuid,
  secret_ciphertext bytea not null,
  expires_at timestamptz not null,
  foreign key (tenant_id, connection_id) references app.integration_connections (tenant_id, id) on delete cascade
);
create index integration_sign_ins_tenant_idx on app.integration_sign_ins (tenant_id);

-- What the engine may do before it has a company context ---------------------------------------------------

drop function app.engine_claim_document();
create function app.engine_claim_document()
returns table (document_id uuid, tenant_id uuid, name text, version integer, storage_key text, ocr_languages text[])
language sql security definer set search_path = ''
as $$
  -- Three tries, then a person can see that it didn't work.
  update app.documents set text_status = 'failed', text_error = 'Reading this file stopped three times.'
  where text_status = 'pending' and text_attempts >= 3 and text_lease_until < now();
  update app.documents d set text_lease_until = now() + interval '10 minutes', text_attempts = d.text_attempts + 1
  from app.document_versions v, app.knowledge_settings s
  where v.document_id = d.id and v.number = d.version and s.tenant_id = d.tenant_id and d.id = (
    select x.id from app.documents x
    where x.text_status = 'pending' and x.text_attempts < 3 and coalesce(x.text_lease_until, '-infinity') < now()
    order by x.created_at limit 1 for update skip locked)
  returning d.id, d.tenant_id, v.name, d.version, v.storage_key, s.ocr_languages
$$;

-- A document of a company that searches by meaning, and that isn't indexed with its current model.
create function app.engine_claim_indexing(p_models jsonb)
returns table (document_id uuid, tenant_id uuid, user_id uuid, version integer)
language sql security definer set search_path = ''
as $$
  update app.documents d set meaning_lease_until = now() + interval '10 minutes', meaning_attempts = d.meaning_attempts + 1
  where d.id = (
    select x.id from app.documents x
      join app.knowledge_settings s on s.tenant_id = x.tenant_id and s.meaning_provider is not null
      join app.tenants t on t.id = x.tenant_id and t.status = 'active'
    where x.text_status = 'ready' and x.meaning_model is distinct from p_models ->> s.meaning_provider
      and x.meaning_attempts < 3 and coalesce(x.meaning_lease_until, '-infinity') < now()
    order by x.created_at limit 1 for update of x skip locked)
  returning d.id, d.tenant_id, d.uploaded_by, d.version
$$;

create function app.engine_claim_file_removal() returns table (id uuid, storage_key text)
language sql security definer set search_path = ''
as $$
  update app.file_removals f set try_at = now() + interval '10 minutes'
  where f.id = (select x.id from app.file_removals x where x.try_at <= now() order by x.try_at limit 1 for update skip locked)
  returning f.id, f.storage_key
$$;
create function app.engine_file_removed(p_id uuid) returns void
language sql security definer set search_path = ''
as $$ delete from app.file_removals where id = p_id $$;

-- Deletes what a company decided not to keep. The day is the company's own.
create function app.engine_apply_retention() returns integer
language plpgsql security definer set search_path = ''
as $$
declare v_files integer; v_notes integer;
begin
  with gone as (
    delete from app.documents where id in (
      select d.id from app.documents d join app.company_settings s on s.tenant_id = d.tenant_id
      where d.delete_on <= (now() at time zone s.timezone)::date limit 200 for update of d skip locked)
    returning tenant_id, id, name, delete_on), noted as (
    insert into app.audit_log (tenant_id, actor_type, actor_label, action, target_type, target_id, target_label, details)
    select tenant_id, 'system', 'Imboni', 'document.expired', 'document', id::text, name, jsonb_build_object('delete_on', delete_on)
    from gone returning 1)
  select count(*) into v_files from noted;
  delete from app.agent_memories where id in (
    select m.id from app.agent_memories m join app.company_settings s on s.tenant_id = m.tenant_id
    where m.expires_on <= (now() at time zone s.timezone)::date limit 500 for update of m skip locked);
  get diagnostics v_notes = row_count;
  delete from app.integration_sign_ins where expires_at < now();
  return v_files + v_notes;
end $$;

-- Security --------------------------------------------------------------------------------------------------------

-- Who may see which document. The database decides, so a file nobody told a query about can't slip into a list.
create function app.my_department() returns uuid
language sql stable security definer set search_path = ''
as $$
  select department_id from app.memberships
  where tenant_id = app.current_tenant_id() and user_id = app.current_user_id() and status = 'active'
$$;
create function app.manages_all_documents() returns boolean
language sql stable security definer set search_path = ''
as $$
  -- The engine reads files as nobody, for no one's eyes.
  select app.current_user_id() = '00000000-0000-0000-0000-000000000000' or exists (
    select from app.memberships m join app.roles r on r.id = m.role_id
    where m.tenant_id = app.current_tenant_id() and m.user_id = app.current_user_id() and m.status = 'active'
      and (r.key = 'owner' or (not r.department_scoped and exists (
        select from app.role_permissions p where p.role_id = r.id and p.permission_code = 'documents.manage'))))
$$;

do $$
declare t text;
begin
  foreach t in array array['knowledge_settings', 'document_versions', 'file_removals', 'message_documents', 'memory_documents',
    'integration_connections', 'integration_agents', 'integration_events', 'integration_sign_ins'] loop
    execute format('alter table app.%I enable row level security', t);
    execute format('alter table app.%I force row level security', t);
    execute format('create policy %I on app.%I for all to imboni_api using (tenant_id = app.current_tenant_id())'
      ' with check (tenant_id = app.current_tenant_id())', t || '_tenant', t);
  end loop;
end $$;
create policy documents_visible on app.documents as restrictive for all to imboni_api
  using (visibility = 'company' or uploaded_by = (select app.current_user_id())
    or (visibility = 'department' and department_id = (select app.my_department()))
    or (select app.manages_all_documents()));
create policy document_versions_visible on app.document_versions as restrictive for all to imboni_api
  using (document_id in (select id from app.documents));
create policy document_chunks_visible on app.document_chunks as restrictive for all to imboni_api
  using (document_id in (select id from app.documents));
-- A sign-in is only for the person who started it.
create policy integration_sign_ins_mine on app.integration_sign_ins as restrictive for all to imboni_api
  using (user_id = app.current_user_id());

-- For the vector type and its operators.
grant usage on schema extensions to imboni_api;
grant select, update (meaning_provider, ocr_languages, conversation_file_days, task_file_days, task_note_days, agent_note_days)
  on app.knowledge_settings to imboni_api;
grant update (name, size_bytes, sha256, department_id, version, origin, description, visibility, category, category_source,
  confidential, delete_on, text_method, text_error, text_attempts, meaning_model, meaning_error, meaning_lease_until,
  meaning_attempts) on app.documents to imboni_api;
grant select, insert on app.document_versions, app.message_documents, app.memory_documents, app.integration_events to imboni_api;
grant delete, update (embedding) on app.document_chunks to imboni_api;
grant select on app.file_removals to imboni_api;
grant update (expires_on) on app.agent_memories to imboni_api;
grant select, insert, update (name, status, enabled, audience, account, settings, scopes, secret_ciphertext, secret_expires_at,
  simulated, tested_at, last_used_at, last_error, connected_by) on app.integration_connections to imboni_api;
grant select, insert, delete on app.integration_agents, app.integration_sign_ins to imboni_api;

revoke all on function app.add_knowledge_settings(), app.note_file_removal(), app.forget_document(), app.storage_used(),
  app.my_department(), app.manages_all_documents(), app.engine_claim_document(), app.engine_claim_indexing(jsonb),
  app.engine_claim_file_removal(), app.engine_file_removed(uuid), app.engine_apply_retention() from public;
grant execute on function app.storage_used(), app.my_department(), app.manages_all_documents() to imboni_api;
grant execute on function app.engine_claim_document(), app.engine_claim_indexing(jsonb), app.engine_claim_file_removal(),
  app.engine_file_removed(uuid), app.engine_apply_retention() to imboni_worker;
