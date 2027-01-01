-- What each AI employee has to have for its job, and everything it asks people for. Imboni looks for
-- gaps itself, asks the person who is responsible, reminds, passes overdue requests on and has what
-- comes in checked. The files that running work waits for become requests of the same kind.

-- What is needed ---------------------------------------------------------------------------

create table app.information_settings (
  tenant_id uuid primary key references app.tenants (id) on delete cascade,
  enabled boolean not null default true,
  -- How many new requests one person gets in a day, so that a new company isn't flooded.
  most_per_day integer not null default 5 check (most_per_day between 1 and 100),
  -- For what an AI employee asks for during its work.
  due_days integer not null default 3 check (due_days between 1 and 90),
  remind_every_days integer default 1 check (remind_every_days between 1 and 30),
  escalate_after_days integer default 2 check (escalate_after_days between 1 and 90),
  escalate_to text not null default 'supervisor' check (escalate_to in ('supervisor', 'ceo')),
  last_number integer not null default 0,
  -- Every working morning the engine goes through everything that is needed. A new company starts
  -- with its next working day, so that nobody is flooded in the first minute.
  looked_on date not null default current_date,
  -- Somebody asked for it now.
  look_now boolean not null default false,
  -- When the engine looks at this company next. Changes that matter bring it forward.
  check_at timestamptz default now(),
  updated_at timestamptz not null default now()
);
comment on table app.information_settings is 'How a company is asked for missing information, and when it is looked at next.';
create index information_settings_check_idx on app.information_settings (check_at);
create trigger information_settings_touch before update on app.information_settings
  for each row execute function app.touch_updated_at();
insert into app.information_settings (tenant_id) select id from app.tenants;
create function app.add_information_settings() returns trigger
language plpgsql security definer set search_path = ''
as $$
begin
  insert into app.information_settings (tenant_id) values (new.id);
  return null;
end $$;
create trigger tenants_information_settings after insert on app.tenants
  for each row execute function app.add_information_settings();

create table app.information_requirements (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  department_id uuid not null,
  -- Who asks. Empty: the AI employee that leads the department.
  agent_id uuid,
  -- The same for a default: the one made from this template, if it works in the department.
  agent_template text,
  template_code text,
  title text not null check (char_length(btrim(title)) between 2 and 120),
  reason text not null default '' check (char_length(reason) <= 1000),
  -- record: a file for each entry of a list. standing: something that has to be there, and that
  -- has to be new again after the time in frequency.
  -- period: something for every day, week, month and so on that has ended.
  kind text not null check (kind in ('record', 'standing', 'period')),
  register_id uuid,
  -- entries: entries in the list are what is needed. activity: ask only if the list had entries.
  register_use text check (register_use in ('entries', 'activity')),
  -- Only entries where this field has this value.
  only_field text,
  only_value text,
  frequency text not null check (frequency in ('event', 'daily', 'weekly', 'monthly', 'quarterly', 'yearly', 'custom')),
  every_days integer check (every_days between 1 and 1000),
  responsible_member_id uuid,
  due_days integer not null default 3 check (due_days between 1 and 90),
  remind_every_days integer default 1 check (remind_every_days between 1 and 30),
  escalate_after_days integer default 2 check (escalate_after_days between 1 and 90),
  escalate_to text not null default 'supervisor' check (escalate_to in ('supervisor', 'ceo')),
  -- What a file has to pass: words, fields of the entry, age, and whether a person decides.
  rules jsonb not null default '{}' check (jsonb_typeof(rules) = 'object'),
  -- What to write into the entry once its file is verified.
  update_field text,
  update_value text,
  enabled boolean not null default true,
  counts_from timestamptz not null default now(),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (tenant_id, id),
  unique (tenant_id, template_code),
  check ((kind = 'record') = (frequency = 'event')),
  check ((frequency = 'custom') = (every_days is not null)),
  check (kind <> 'record' or (register_id is not null and register_use is null)),
  check (register_use is null or register_id is not null),
  check ((only_field is null) = (only_value is null)),
  check ((update_field is null) = (update_value is null)),
  foreign key (tenant_id, department_id) references app.departments (tenant_id, id),
  foreign key (tenant_id, agent_id) references app.agents (tenant_id, id),
  foreign key (tenant_id, register_id) references app.registers (tenant_id, id) on delete cascade,
  foreign key (tenant_id, responsible_member_id) references app.memberships (tenant_id, id)
    on delete set null (responsible_member_id)
);
comment on table app.information_requirements is 'Information that a department''s AI employee has to have. The company decides what, how often and from whom.';
create index information_requirements_department_idx on app.information_requirements (tenant_id, department_id);
create index information_requirements_agent_idx on app.information_requirements (tenant_id, agent_id);
create index information_requirements_register_idx on app.information_requirements (tenant_id, register_id);
create index information_requirements_responsible_idx on app.information_requirements (tenant_id, responsible_member_id);
create trigger information_requirements_touch before update on app.information_requirements
  for each row execute function app.touch_updated_at();

-- Requests ---------------------------------------------------------------------------------

drop trigger document_requests_wake on app.document_requests;
drop trigger documents_wake on app.documents;
drop function app.wake_for_document();

alter table app.document_requests rename to information_requests;
alter policy document_requests_tenant on app.information_requests rename to information_requests_tenant;
alter table app.information_requests
  drop constraint document_requests_status_check,
  drop constraint document_requests_check,
  alter column execution_id drop not null,
  alter column task_id drop not null,
  add column number integer,
  add column requirement_id uuid,
  add column department_id uuid,
  -- Running work waits for it.
  add column blocks boolean not null default false,
  add column register_id uuid,
  add column record_id uuid,
  add column record_label text not null default '' check (char_length(record_label) <= 300),
  add column frequency text not null default 'once'
    check (frequency in ('once', 'event', 'daily', 'weekly', 'monthly', 'quarterly', 'yearly', 'custom')),
  -- What it is for: an entry or a period. One requirement asks once for each.
  add column period_key text not null default '',
  add column due_on date,
  add column valid_until date,
  -- The last check: what was looked at, by whom, and what came of it.
  add column result jsonb check (jsonb_typeof(result) = 'object'),
  -- A model is to look at the file. Set aside while that goes on, so nobody does it twice.
  add column checking_since timestamptz,
  add column verified_by uuid references app.users (id),
  add column reminders integer not null default 0,
  add column last_asked_on date,
  add column escalations integer not null default 0,
  add column escalated_to uuid references app.users (id),
  add column escalated_on date,
  -- proposed: nobody has allowed the AI employee to change the entry, so a person does it.
  add column record_change text not null default 'none' check (record_change in ('none', 'proposed', 'done')),
  add column closed_at timestamptz,
  add column updated_at timestamptz not null default now();
update app.information_requests r set
  status = case r.status when 'pending' then 'requested' when 'received' then 'received'
    when 'not_available' then 'never_provided' else 'cancelled' end,
  blocks = true, due_on = (r.created_at + interval '3 days')::date, last_asked_on = r.created_at::date,
  closed_at = case when r.status <> 'pending' then r.answered_at end,
  department_id = (select a.department_id from app.agents a where a.id = r.agent_id),
  number = n.n
from (select id, row_number() over (partition by tenant_id order by created_at, id) as n from app.information_requests) n
where n.id = r.id;
-- Files that were given before there were checks. Nobody has looked at them.
update app.information_requests set status = 'requires_verification', closed_at = null where status = 'received';
update app.information_settings s set last_number = x.n
from (select tenant_id, max(number) as n from app.information_requests group by tenant_id) x where x.tenant_id = s.tenant_id;
alter table app.information_requests
  alter column number set not null,
  alter column due_on set not null,
  alter column last_asked_on set not null,
  alter column status set default 'requested',
  add constraint information_requests_status_check check (status in ('never_provided', 'requested', 'received', 'incomplete',
    'outdated', 'requires_verification', 'verified', 'overdue', 'rejected', 'cancelled')),
  add constraint information_requests_closed_check check ((closed_at is not null) = (status in ('verified', 'never_provided', 'cancelled'))),
  add constraint information_requests_blocks_check check (not blocks or execution_id is not null),
  add unique (tenant_id, number),
  add foreign key (tenant_id, requirement_id) references app.information_requirements (tenant_id, id),
  add foreign key (tenant_id, department_id) references app.departments (tenant_id, id),
  add foreign key (tenant_id, register_id) references app.registers (tenant_id, id) on delete set null (register_id),
  add foreign key (tenant_id, record_id) references app.records (tenant_id, id) on delete set null (record_id);
comment on table app.information_requests is 'Something an AI employee asked a person for, and everything that came of it.';
-- Nothing is asked for twice: not for the same entry or period, and not while the same question is open.
create unique index information_requests_once_idx on app.information_requests (tenant_id, requirement_id, period_key)
  where requirement_id is not null;
create unique index information_requests_open_once_idx on app.information_requests (tenant_id, agent_id, lower(title), coalesce(record_id, '00000000-0000-0000-0000-000000000000'))
  where requirement_id is null and closed_at is null;
create index information_requests_record_idx on app.information_requests (tenant_id, record_id);
create index information_requests_register_idx on app.information_requests (tenant_id, register_id);
create index information_requests_department_idx on app.information_requests (tenant_id, department_id);
create index information_requests_verified_by_idx on app.information_requests (verified_by);
create index information_requests_escalated_to_idx on app.information_requests (escalated_to);
create trigger information_requests_touch before update on app.information_requests
  for each row execute function app.touch_updated_at();

create table app.information_events (
  id bigint generated always as identity primary key,
  tenant_id uuid not null references app.tenants (id),
  request_id uuid not null,
  kind text not null check (kind in ('requested', 'found', 'reminded', 'overdue', 'escalated', 'given', 'not_available', 'checked',
    'verified', 'outdated', 'record_updated', 'record_proposed', 'cancelled', 'reopened', 'reassigned')),
  text text not null default '' check (char_length(text) <= 2000),
  -- Who did it, or whom it went to.
  user_id uuid references app.users (id),
  agent_id uuid,
  document_id uuid,
  created_at timestamptz not null default now(),
  foreign key (tenant_id, request_id) references app.information_requests (tenant_id, id),
  foreign key (tenant_id, agent_id) references app.agents (tenant_id, id),
  foreign key (tenant_id, document_id) references app.documents (tenant_id, id) on delete set null (document_id)
);
comment on table app.information_events is 'The history of a request: reminders, files, checks. Lines are only added.';
create index information_events_request_idx on app.information_events (tenant_id, request_id, id);
create index information_events_user_idx on app.information_events (user_id);
create index information_events_agent_idx on app.information_events (tenant_id, agent_id);
create index information_events_document_idx on app.information_events (tenant_id, document_id);

alter table app.notifications
  add column information_request_id uuid,
  add foreign key (tenant_id, information_request_id) references app.information_requests (tenant_id, id),
  drop constraint notifications_kind_check,
  add constraint notifications_kind_check check (kind in ('run_succeeded', 'run_failed', 'run_waiting', 'run_needs_person',
    'plan_ready', 'chief_replied', 'chief_question', 'issue_raised', 'report_ready',
    'task_assigned', 'task_commented', 'task_review', 'task_reviewed', 'task_overdue', 'task_escalated',
    'workflow_waiting', 'workflow_failed', 'workflow_message', 'billing', 'support', 'harmful_file', 'daily_reports',
    'information_needed', 'information_reminder', 'information_escalated', 'information_to_check', 'information_back')),
  drop constraint notifications_check,
  add constraint notifications_check check (kind in ('billing', 'support', 'harmful_file', 'daily_reports')
    or num_nonnulls(execution_id, initiative_id, task_id, workflow_run_id, information_request_id) > 0);
create index notifications_information_request_idx on app.notifications (tenant_id, information_request_id)
  where information_request_id is not null;

alter table app.ai_requests
  drop constraint ai_requests_purpose_check,
  add constraint ai_requests_purpose_check
    check (purpose in ('profile_draft', 'profile_test', 'plan', 'work', 'index', 'search', 'portrait', 'check'));

-- Work goes on when what it waits for is settled, whoever asked first.
create function app.wake_for_information() returns trigger
language plpgsql security definer set search_path = ''
as $$
begin
  perform 1 from app.executions e where e.tenant_id = new.tenant_id and e.id in (
    select execution_id from app.tool_calls where tenant_id = new.tenant_id and document_request_id = new.id
      and status = 'waiting_approval') order by e.id for update;
  update app.executions e set status = 'queued', available_at = now()
  where e.tenant_id = new.tenant_id and e.status = 'waiting_approval' and e.id in (
    select execution_id from app.tool_calls where tenant_id = new.tenant_id and document_request_id = new.id
      and status = 'waiting_approval');
  return null;
end $$;
create trigger information_requests_wake after update of closed_at on app.information_requests
  for each row when (old.closed_at is null and new.closed_at is not null)
  execute function app.wake_for_information();

-- When to look ------------------------------------------------------------------------------

create function app.look_for_information() returns trigger
language plpgsql security definer set search_path = ''
as $$
begin
  -- Nested, because a column that only one of the tables has may only be read for that table.
  if tg_table_name = 'records' then
    if not exists (select from app.information_requirements q where q.tenant_id = new.tenant_id and q.enabled
        and q.register_id = new.register_id) then
      return null;
    end if;
  elsif tg_table_name = 'documents' then
    if not exists (select from app.information_requests q where q.tenant_id = new.tenant_id
        and q.document_id = new.id and q.status = 'received') then
      return null;
    end if;
  end if;
  update app.information_settings set check_at = now()
  where tenant_id = new.tenant_id and (check_at is null or check_at > now());
  return null;
end $$;
create trigger records_information after insert or update of field_values on app.records
  for each row execute function app.look_for_information();
create trigger documents_information after update of text_status on app.documents
  for each row when (old.text_status = 'pending' and new.text_status <> 'pending')
  execute function app.look_for_information();
create trigger information_requests_look after update of status on app.information_requests
  for each row when (new.status = 'received' and old.status <> 'received')
  execute function app.look_for_information();
create trigger information_requests_found after insert on app.information_requests
  for each row when (new.status = 'received')
  execute function app.look_for_information();

create function app.engine_claim_information()
returns table (tenant_id uuid, user_id uuid, lease timestamptz)
language sql security definer set search_path = ''
as $$
  update app.information_settings x set check_at = now() + interval '5 minutes'
  where x.tenant_id = (
    select s.tenant_id from app.information_settings s join app.tenants t on t.id = s.tenant_id and t.status = 'active'
    where s.check_at <= now() order by s.check_at limit 1 for update of s skip locked)
  -- The AI employees work for the person the reports are for.
  returning x.tenant_id, app.report_recipient(x.tenant_id), x.check_at
$$;

-- Isolation --------------------------------------------------------------------------------

do $$
declare t text;
begin
  foreach t in array array['information_settings', 'information_requirements', 'information_events'] loop
    execute format('alter table app.%I enable row level security', t);
    execute format('alter table app.%I force row level security', t);
    execute format('create policy %I on app.%I for all to imboni_api using (tenant_id = app.current_tenant_id())'
      ' with check (tenant_id = app.current_tenant_id())', t || '_tenant', t);
  end loop;
end $$;
grant select, update (enabled, most_per_day, due_days, remind_every_days, escalate_after_days, escalate_to, last_number,
  looked_on, look_now, check_at)
  on app.information_settings to imboni_api;
grant select, insert, update (department_id, agent_id, agent_template, title, reason, kind, register_id, register_use, only_field, only_value,
  frequency, every_days, responsible_member_id, due_days, remind_every_days, escalate_after_days, escalate_to, rules,
  update_field, update_value, enabled, counts_from) on app.information_requirements to imboni_api;
revoke update on app.information_requests from imboni_api;
grant select, insert, update (status, document_id, note, answered_by, answered_at, requested_from, due_on, valid_until, result,
  checking_since, verified_by, reminders, last_asked_on, escalations, escalated_to, escalated_on, record_change, closed_at)
  on app.information_requests to imboni_api;
grant select, insert on app.information_events to imboni_api;

revoke all on function app.add_information_settings(), app.wake_for_information(), app.look_for_information(),
  app.engine_claim_information() from public;
grant execute on function app.engine_claim_information() to imboni_worker;
