-- Prompt 4: the Chief of Staff, initiatives and communication between AI employees.

create table app.coordination_settings (
  tenant_id uuid primary key references app.tenants (id),
  -- Empty: the AI employee made from the Chief of Staff template.
  chief_agent_id uuid,
  max_items smallint not null default 12 check (max_items between 1 and 20),
  max_rounds smallint not null default 3 check (max_rounds between 1 and 5),
  item_hours smallint not null default 96 check (item_hours between 1 and 720),
  budget_micros bigint not null default 10000000 check (budget_micros between 1000 and 1000000000),
  updated_at timestamptz not null default now(),
  foreign key (tenant_id, chief_agent_id) references app.agents (tenant_id, id)
);
insert into app.coordination_settings (tenant_id) select id from app.tenants;
create function app.add_coordination_settings() returns trigger
language plpgsql security definer set search_path = ''
as $$ begin insert into app.coordination_settings (tenant_id) values (new.id); return null; end $$;
create trigger tenants_coordination_settings after insert on app.tenants
  for each row execute function app.add_coordination_settings();

create table app.company_objectives (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  title text not null check (char_length(btrim(title)) between 2 and 200),
  details text not null default '' check (char_length(details) <= 2000),
  priority text not null default 'normal' check (priority in ('high', 'normal', 'low')),
  due_on date,
  status text not null default 'active' check (status in ('active', 'achieved', 'dropped')),
  created_by uuid not null references app.users (id),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (tenant_id, id)
);
create index company_objectives_list_idx on app.company_objectives (tenant_id, status, created_at);

-- Initiatives --------------------------------------------------------------------

create table app.initiatives (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  title text not null check (char_length(btrim(title)) between 2 and 200),
  requested_by uuid not null references app.users (id),
  chief_agent_id uuid not null,
  lead_task_id uuid,
  playbook text,
  -- Worked out from the records by coordination/state.py after every change.
  status text not null default 'planning' check (status in ('planning', 'plan_review', 'active', 'needs_answer',
    'reporting', 'report_review', 'answered', 'done', 'stopped')),
  due_on date,
  budget_micros bigint not null check (budget_micros between 1000 and 1000000000),
  round smallint not null default 0,
  -- Why the Chief has to look at it next, and the run that does.
  lead_due text check (lead_due in ('message', 'report')),
  lead_reason text check (lead_reason in ('message', 'report')),
  lead_execution_id uuid,
  question_open boolean not null default false,
  -- Written by a model. Does nothing until it is started, as exactly this version.
  proposed_plan jsonb,
  plan_version integer not null default 0,
  stop_reason text,
  check_at timestamptz default now(),
  finished_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (tenant_id, id),
  check ((status in ('done', 'stopped')) = (finished_at is not null)),
  foreign key (tenant_id, chief_agent_id) references app.agents (tenant_id, id),
  foreign key (tenant_id, lead_task_id) references app.tasks (tenant_id, id),
  foreign key (tenant_id, lead_execution_id) references app.executions (tenant_id, id)
);
create index initiatives_list_idx on app.initiatives (tenant_id, created_at desc);
create index initiatives_mine_idx on app.initiatives (tenant_id, requested_by, created_at desc);
create index initiatives_queue_idx on app.initiatives (check_at) where check_at is not null;
create index initiatives_chief_idx on app.initiatives (tenant_id, chief_agent_id);

alter table app.tasks add column initiative_id uuid,
  add foreign key (tenant_id, initiative_id) references app.initiatives (tenant_id, id);
create index tasks_initiative_idx on app.tasks (tenant_id, initiative_id) where initiative_id is not null;

create table app.initiative_documents (
  tenant_id uuid not null references app.tenants (id),
  initiative_id uuid not null,
  document_id uuid not null,
  primary key (tenant_id, initiative_id, document_id),
  foreign key (tenant_id, initiative_id) references app.initiatives (tenant_id, id),
  foreign key (tenant_id, document_id) references app.documents (tenant_id, id) on delete cascade
);
create index initiative_documents_document_idx on app.initiative_documents (tenant_id, document_id);

-- One owner, deadline and priority each: those of its task.
create table app.work_items (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  initiative_id uuid not null,
  task_id uuid not null,
  key text not null check (key ~ '^[a-z0-9_-]{1,40}$'),
  position smallint not null,
  round smallint not null,
  status text not null default 'waiting' check (status in ('waiting', 'working', 'blocked', 'delivered', 'skipped')),
  execution_id uuid,
  -- Empty: the Chief started it by itself, so it may never do more than the Chief.
  confirmed_by uuid references app.users (id),
  started_at timestamptz,
  finished_at timestamptz,
  late_at timestamptz,
  created_at timestamptz not null default now(),
  unique (tenant_id, id),
  unique (tenant_id, initiative_id, key),
  unique (tenant_id, task_id),
  check ((status in ('delivered', 'skipped')) = (finished_at is not null)),
  foreign key (tenant_id, initiative_id) references app.initiatives (tenant_id, id),
  foreign key (tenant_id, task_id) references app.tasks (tenant_id, id),
  foreign key (tenant_id, execution_id) references app.executions (tenant_id, id)
);

create table app.work_item_dependencies (
  tenant_id uuid not null references app.tenants (id),
  work_item_id uuid not null,
  depends_on_id uuid not null,
  primary key (tenant_id, work_item_id, depends_on_id),
  check (work_item_id <> depends_on_id),
  foreign key (tenant_id, work_item_id) references app.work_items (tenant_id, id),
  foreign key (tenant_id, depends_on_id) references app.work_items (tenant_id, id)
);
create index work_item_dependencies_on_idx on app.work_item_dependencies (tenant_id, depends_on_id);

create table app.work_item_documents (
  tenant_id uuid not null references app.tenants (id),
  work_item_id uuid not null,
  document_id uuid not null,
  primary key (tenant_id, work_item_id, document_id),
  foreign key (tenant_id, work_item_id) references app.work_items (tenant_id, id),
  foreign key (tenant_id, document_id) references app.documents (tenant_id, id) on delete cascade
);
create index work_item_documents_document_idx on app.work_item_documents (tenant_id, document_id);

-- Communication --------------------------------------------------------------------

create table app.collaboration_messages (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  initiative_id uuid,
  parent_task_id uuid not null,
  task_id uuid not null,
  -- The run that does what this message asks, or that wrote it.
  execution_id uuid,
  reply_to_id uuid,
  kind text not null check (kind in ('instruction', 'reply', 'assignment', 'handover', 'question', 'guidance', 'result')),
  -- The person this work is for. They can always see it.
  requested_by uuid not null references app.users (id),
  sender_agent_id uuid,
  sender_user_id uuid references app.users (id),
  recipient_agent_id uuid,
  recipient_user_id uuid references app.users (id),
  instruction text not null check (char_length(instruction) between 1 and 10000),
  context text not null default '' check (char_length(context) <= 60000),
  deliverable text not null default '' check (char_length(deliverable) <= 2000),
  due_on date,
  priority text not null default 'normal' check (priority in ('low', 'normal', 'high', 'urgent')),
  data_scope jsonb not null default '{}',
  status text not null default 'sent' check (status in ('sent', 'received', 'answered', 'failed', 'withdrawn')),
  status_at timestamptz not null default now(),
  created_at timestamptz not null default clock_timestamp(),
  unique (tenant_id, id),
  check (num_nonnulls(sender_agent_id, sender_user_id) = 1),
  check (num_nonnulls(recipient_agent_id, recipient_user_id) = 1),
  check (sender_agent_id is null or sender_agent_id is distinct from recipient_agent_id),
  foreign key (tenant_id, initiative_id) references app.initiatives (tenant_id, id),
  foreign key (tenant_id, parent_task_id) references app.tasks (tenant_id, id),
  foreign key (tenant_id, task_id) references app.tasks (tenant_id, id),
  foreign key (tenant_id, execution_id) references app.executions (tenant_id, id),
  foreign key (tenant_id, reply_to_id) references app.collaboration_messages (tenant_id, id),
  foreign key (tenant_id, sender_agent_id) references app.agents (tenant_id, id),
  foreign key (tenant_id, recipient_agent_id) references app.agents (tenant_id, id)
);
create index collaboration_messages_initiative_idx on app.collaboration_messages (tenant_id, initiative_id, created_at);
create index collaboration_messages_recent_idx on app.collaboration_messages (tenant_id, created_at desc);
create index collaboration_messages_task_idx on app.collaboration_messages (tenant_id, task_id, created_at);
create index collaboration_messages_run_idx on app.collaboration_messages (tenant_id, execution_id);
create index collaboration_messages_sender_idx on app.collaboration_messages (tenant_id, sender_agent_id);
create index collaboration_messages_recipient_idx on app.collaboration_messages (tenant_id, recipient_agent_id);

-- Issues and reports ---------------------------------------------------------------

create table app.initiative_issues (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  initiative_id uuid not null,
  work_item_id uuid,
  kind text not null check (kind in ('question', 'blocked', 'late', 'risk', 'conflict', 'decision')),
  severity text not null default 'normal' check (severity in ('normal', 'high')),
  title text not null check (char_length(title) between 1 and 300),
  details text not null default '' check (char_length(details) <= 5000),
  -- The keys of the work items it is about.
  about text[] not null default '{}',
  -- Empty: the platform noticed it from its records.
  raised_by_agent_id uuid,
  status text not null default 'open' check (status in ('open', 'resolved')),
  resolution text not null default '' check (char_length(resolution) <= 5000),
  resolved_by uuid references app.users (id),
  resolved_at timestamptz,
  created_at timestamptz not null default clock_timestamp(),
  unique (tenant_id, id),
  check ((status = 'resolved') = (resolved_at is not null)),
  foreign key (tenant_id, initiative_id) references app.initiatives (tenant_id, id),
  foreign key (tenant_id, work_item_id) references app.work_items (tenant_id, id),
  foreign key (tenant_id, raised_by_agent_id) references app.agents (tenant_id, id)
);
create index initiative_issues_list_idx on app.initiative_issues (tenant_id, status, created_at desc);
create index initiative_issues_initiative_idx on app.initiative_issues (tenant_id, initiative_id, created_at);
create index initiative_issues_item_idx on app.initiative_issues (tenant_id, work_item_id);

create table app.executive_reports (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  initiative_id uuid not null,
  execution_id uuid not null,
  version smallint not null,
  -- Written by a model.
  body jsonb not null,
  -- From the platform's records at that moment.
  facts jsonb not null,
  review text not null default 'waiting' check (review in ('waiting', 'accepted', 'changes_requested', 'replaced')),
  review_note text not null default '' check (char_length(review_note) <= 5000),
  reviewed_by uuid references app.users (id),
  reviewed_at timestamptz,
  created_at timestamptz not null default clock_timestamp(),
  unique (tenant_id, id),
  unique (tenant_id, initiative_id, version),
  foreign key (tenant_id, initiative_id) references app.initiatives (tenant_id, id),
  foreign key (tenant_id, execution_id) references app.executions (tenant_id, id)
);
create index executive_reports_recent_idx on app.executive_reports (tenant_id, created_at desc);
create index executive_reports_run_idx on app.executive_reports (tenant_id, execution_id);

-- Notifications --------------------------------------------------------------------

alter table app.notifications
  alter column execution_id drop not null,
  add column initiative_id uuid,
  add foreign key (tenant_id, initiative_id) references app.initiatives (tenant_id, id),
  add check (num_nonnulls(execution_id, initiative_id) > 0),
  drop constraint notifications_kind_check,
  add constraint notifications_kind_check check (kind in ('run_succeeded', 'run_failed', 'run_waiting', 'run_needs_person',
    'plan_ready', 'chief_replied', 'chief_question', 'issue_raised', 'report_ready'));
create index notifications_initiative_idx on app.notifications (tenant_id, initiative_id);

-- Waking an initiative ---------------------------------------------------------------

create function app.wake_initiative() returns trigger
language plpgsql set search_path = ''
as $$
begin
  if tg_table_name = 'tasks' then
    update app.initiatives set check_at = now()
    where id = new.initiative_id and tenant_id = new.tenant_id and finished_at is null;
  else
    update app.initiatives i set check_at = now() from app.tasks t
    where t.id = new.task_id and t.tenant_id = new.tenant_id
      and i.id = t.initiative_id and i.tenant_id = t.tenant_id and i.finished_at is null;
  end if;
  return null;
end $$;
create trigger executions_wake_initiative after insert on app.executions
  for each row when (new.parent_id is null) execute function app.wake_initiative();
create trigger executions_end_wakes_initiative after update of status on app.executions
  for each row when (new.parent_id is null and old.finished_at is distinct from new.finished_at)
  execute function app.wake_initiative();
create trigger tasks_wake_initiative after update of status, assignee_agent_id, assignee_member_id on app.tasks
  for each row when (new.initiative_id is not null) execute function app.wake_initiative();

-- The engine learns which initiative to look at. All work on it then happens as imboni_api, under RLS.
create function app.engine_claim_initiative()
returns table (initiative_id uuid, tenant_id uuid, user_id uuid)
language sql security definer set search_path = ''
as $$
  update app.initiatives x set check_at = now() + interval '2 minutes'
  where x.id = (
    select i.id from app.initiatives i
      join app.tenants t on t.id = i.tenant_id and t.status = 'active'
      join app.ai_policies p on p.tenant_id = i.tenant_id
      cross join app.platform_settings s
    where i.check_at <= now() and (i.finished_at is not null or not (p.paused or s.ai_paused))
    order by i.check_at limit 1
    for update of i skip locked)
  returning x.id, x.tenant_id, x.requested_by
$$;

-- Security ------------------------------------------------------------------------------

do $$
declare t text;
begin
  foreach t in array array['coordination_settings', 'company_objectives', 'initiatives', 'initiative_documents', 'work_items',
    'work_item_dependencies', 'work_item_documents', 'collaboration_messages', 'initiative_issues', 'executive_reports'] loop
    execute format('alter table app.%I enable row level security', t);
    execute format('alter table app.%I force row level security', t);
    execute format('create policy %I on app.%I for all to imboni_api using (tenant_id = app.current_tenant_id())'
      ' with check (tenant_id = app.current_tenant_id())', t || '_tenant', t);
  end loop;
end $$;
create trigger coordination_settings_touch before update on app.coordination_settings for each row execute function app.touch_updated_at();
create trigger company_objectives_touch before update on app.company_objectives for each row execute function app.touch_updated_at();
create trigger initiatives_touch before update on app.initiatives for each row execute function app.touch_updated_at();

grant select, update (chief_agent_id, max_items, max_rounds, item_hours, budget_micros) on app.coordination_settings to imboni_api;
grant select, insert, update (title, details, priority, due_on, status) on app.company_objectives to imboni_api;
grant select, insert, update (lead_task_id, status, due_on, budget_micros, round, lead_due, lead_reason, lead_execution_id,
  question_open, proposed_plan, plan_version, stop_reason, check_at, finished_at) on app.initiatives to imboni_api;
grant select, insert on app.initiative_documents, app.work_item_dependencies, app.work_item_documents to imboni_api;
grant select, insert, update (status, execution_id, started_at, finished_at, late_at) on app.work_items to imboni_api;
-- What was said can't be changed. Only what became of it.
grant select, insert, update (status, status_at, execution_id) on app.collaboration_messages to imboni_api;
grant select, insert, update (status, resolution, resolved_by, resolved_at) on app.initiative_issues to imboni_api;
grant select, insert, update (review, review_note, reviewed_by, reviewed_at) on app.executive_reports to imboni_api;
grant insert (initiative_id) on app.tasks to imboni_api;
grant update (initiative_id) on app.tasks to imboni_api;

revoke all on function app.add_coordination_settings(), app.wake_initiative(), app.engine_claim_initiative() from public;
grant execute on function app.engine_claim_initiative() to imboni_worker;
