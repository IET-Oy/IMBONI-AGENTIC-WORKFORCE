-- AI employees written by the assistant: what it proposed is kept, and nothing it wrote starts working
-- before a person with the right to manage AI employees has reviewed it.

alter table app.ai_requests
  drop constraint ai_requests_purpose_check,
  add constraint ai_requests_purpose_check
    check (purpose in ('profile_draft', 'profile_test', 'plan', 'work', 'index', 'search', 'portrait'));

create table app.agent_proposals (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  -- The AI employee it would change. Null: for a new one.
  agent_id uuid,
  brief text not null check (char_length(brief) between 1 and 4000),
  profile jsonb not null,
  model text not null,
  simulated boolean not null,
  created_by uuid not null references app.users (id),
  created_at timestamptz not null default now(),
  unique (tenant_id, id),
  foreign key (tenant_id, agent_id) references app.agents (tenant_id, id)
);
comment on table app.agent_proposals is 'What the assistant wrote, as it wrote it. Never changed, so a review can be compared with it.';
create index agent_proposals_agent_idx on app.agent_proposals (tenant_id, agent_id);
create index agent_proposals_created_by_idx on app.agent_proposals (created_by);

alter table app.agents
  add column proposal_id uuid,
  add column reviewed_by uuid references app.users (id),
  add column reviewed_at timestamptz,
  add foreign key (tenant_id, proposal_id) references app.agent_proposals (tenant_id, id),
  add constraint agents_reviewed check (status <> 'active' or proposal_id is null or reviewed_at is not null),
  add constraint agents_review_complete check ((reviewed_by is null) = (reviewed_at is null));
comment on column app.agents.proposal_id is 'The latest proposal of the assistant in this profile. It needs a review before the AI employee can be active.';
create index agents_proposal_idx on app.agents (tenant_id, proposal_id);
create index agents_reviewed_by_idx on app.agents (reviewed_by);

-- A template made from such a profile takes the need for a review with it.
alter table app.agent_templates
  add column proposal_id uuid,
  add foreign key (tenant_id, proposal_id) references app.agent_proposals (tenant_id, id);
create index agent_templates_proposal_idx on app.agent_templates (tenant_id, proposal_id);

alter table app.agent_proposals enable row level security;
alter table app.agent_proposals force row level security;
create policy agent_proposals_tenant on app.agent_proposals for all to imboni_api
  using (tenant_id = app.current_tenant_id()) with check (tenant_id = app.current_tenant_id());
grant select, insert on app.agent_proposals to imboni_api;
grant update (proposal_id, reviewed_by, reviewed_at) on app.agents to imboni_api;
