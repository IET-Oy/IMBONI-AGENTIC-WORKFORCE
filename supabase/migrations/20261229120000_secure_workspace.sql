-- Stage 1: tenants, membership, invitations, entitlements and audit.
--
-- The application connects as imboni_api, which cannot bypass RLS. It supplies
-- the verified user and workspace for each transaction. With no context, every
-- policy below evaluates to false and no rows are visible.

create schema app;
revoke all on schema app from public;

do $$
begin
  if not exists (select from pg_roles where rolname = 'imboni_api') then
    -- Has no password, so it cannot log in until an operator sets one.
    create role imboni_api login noinherit nobypassrls nocreatedb nocreaterole;
  end if;
end $$;
grant usage on schema app to imboni_api;

-- Context ------------------------------------------------------------------

create function app.current_user_id() returns uuid
language sql stable set search_path = ''
as $$ select nullif(current_setting('app.user_id', true), '')::uuid $$;

create function app.current_tenant_id() returns uuid
language sql stable set search_path = ''
as $$ select nullif(current_setting('app.tenant_id', true), '')::uuid $$;

create function app.touch_updated_at() returns trigger
language plpgsql set search_path = ''
as $$ begin new.updated_at := now(); return new; end $$;

-- Tables -------------------------------------------------------------------

create table app.users (
  id uuid primary key references auth.users (id),
  email text not null,
  full_name text not null default '' check (char_length(full_name) <= 120),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table app.plans (
  code text primary key,
  name text not null,
  max_users integer not null check (max_users > 0),
  trial_days integer not null default 0 check (trial_days >= 0)
);
comment on table app.plans is 'Limits are provisional until commercial plans are defined in stage 8.';
insert into app.plans (code, name, max_users, trial_days) values ('trial', 'Trial', 10, 14);

create table app.tenants (
  id uuid primary key default gen_random_uuid(),
  name text not null check (char_length(btrim(name)) between 2 and 120),
  status text not null default 'active' check (status in ('active', 'suspended', 'cancelled')),
  country char(2) not null check (country ~ '^[A-Z]{2}$'),
  currency char(3) not null check (currency ~ '^[A-Z]{3}$'),
  timezone text not null,
  working_days smallint[] not null default '{1,2,3,4,5}'
    check (cardinality(working_days) between 1 and 7 and working_days <@ '{1,2,3,4,5,6,7}'::smallint[]),
  work_start time not null default '09:00',
  work_end time not null default '17:00',
  created_by uuid not null references app.users (id),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  check (work_start <> work_end)
);
comment on column app.tenants.working_days is 'ISO weekdays: 1 is Monday, 7 is Sunday.';

create table app.memberships (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  user_id uuid not null references app.users (id),
  role text not null check (role in ('owner', 'admin', 'manager', 'member', 'viewer')),
  status text not null default 'active' check (status in ('active', 'suspended')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (tenant_id, user_id),
  unique (tenant_id, id)
);
create index memberships_user_idx on app.memberships (user_id);

create table app.invitations (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  email text not null check (email = lower(btrim(email)) and char_length(email) <= 254),
  role text not null check (role in ('admin', 'manager', 'member', 'viewer')),
  token_hash bytea not null unique,
  status text not null default 'pending' check (status in ('pending', 'accepted', 'revoked', 'expired')),
  invited_by uuid not null references app.users (id),
  expires_at timestamptz not null,
  resolved_at timestamptz,
  created_at timestamptz not null default now()
);
create unique index invitations_one_pending_idx on app.invitations (tenant_id, email) where status = 'pending';
create index invitations_recent_idx on app.invitations (tenant_id, created_at desc);
create index invitations_invited_by_idx on app.invitations (invited_by);

create table app.subscriptions (
  tenant_id uuid primary key references app.tenants (id),
  plan_code text not null references app.plans (code),
  status text not null check (status in ('trialing', 'active', 'past_due', 'cancelled')),
  trial_ends_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table app.audit_log (
  id bigint generated always as identity primary key,
  tenant_id uuid not null references app.tenants (id),
  actor_type text not null check (actor_type in ('user', 'agent', 'system')),
  actor_id uuid,
  actor_label text not null,
  action text not null,
  target_type text not null,
  target_id text,
  target_label text,
  details jsonb not null default '{}',
  created_at timestamptz not null default now()
);
comment on column app.audit_log.actor_label is 'Name at the time of the action, so history survives renames and departures.';
create index audit_log_recent_idx on app.audit_log (tenant_id, created_at desc, id desc);

create trigger users_touch before update on app.users for each row execute function app.touch_updated_at();
create trigger tenants_touch before update on app.tenants for each row execute function app.touch_updated_at();
create trigger memberships_touch before update on app.memberships for each row execute function app.touch_updated_at();
create trigger subscriptions_touch before update on app.subscriptions for each row execute function app.touch_updated_at();

-- A workspace must always have an active owner. Checked at commit, so an
-- ownership handover can happen in one transaction. The tenant row lock stops
-- two owners from removing each other at the same moment.
create function app.require_active_owner() returns trigger
language plpgsql security definer set search_path = ''
as $$
begin
  perform 1 from app.tenants where id = old.tenant_id for update;
  if found and not exists (
    select 1 from app.memberships
    where tenant_id = old.tenant_id and role = 'owner' and status = 'active'
  ) then
    raise exception 'A workspace needs at least one active owner' using errcode = 'IM001';
  end if;
  return null;
end $$;

create constraint trigger memberships_keep_owner
after update or delete on app.memberships
deferrable initially deferred
for each row when (old.role = 'owner' and old.status = 'active')
execute function app.require_active_owner();

-- Mirror Supabase Auth users ----------------------------------------------

create function app.sync_auth_user() returns trigger
language plpgsql security definer set search_path = ''
as $$
begin
  insert into app.users (id, email, full_name)
  values (new.id, lower(coalesce(new.email, '')), left(coalesce(new.raw_user_meta_data ->> 'full_name', ''), 120))
  on conflict (id) do update set email = excluded.email;
  return new;
end $$;

create trigger app_sync_user after insert or update of email on auth.users
for each row execute function app.sync_auth_user();

insert into app.users (id, email, full_name)
select id, lower(coalesce(email, '')), left(coalesce(raw_user_meta_data ->> 'full_name', ''), 120) from auth.users;

-- Operations that run before a workspace context exists --------------------

create function app.create_workspace(p_name text, p_country text, p_currency text, p_timezone text)
returns uuid
language plpgsql security definer set search_path = ''
as $$
declare
  v_user app.users;
  v_tenant uuid;
begin
  select u.* into v_user from app.users u join auth.users a on a.id = u.id
  where u.id = app.current_user_id() and a.email_confirmed_at is not null;
  if v_user.id is null then
    raise exception 'A confirmed account is required' using errcode = 'IM002';
  end if;

  insert into app.tenants (name, country, currency, timezone, created_by)
  values (btrim(p_name), p_country, p_currency, p_timezone, v_user.id) returning id into v_tenant;
  insert into app.memberships (tenant_id, user_id, role) values (v_tenant, v_user.id, 'owner');
  insert into app.subscriptions (tenant_id, plan_code, status, trial_ends_at)
  select v_tenant, code, 'trialing', now() + make_interval(days => trial_days) from app.plans where code = 'trial';
  insert into app.audit_log (tenant_id, actor_type, actor_id, actor_label, action, target_type, target_id, target_label)
  values (v_tenant, 'user', v_user.id, coalesce(nullif(v_user.full_name, ''), v_user.email),
          'workspace.created', 'workspace', v_tenant::text, btrim(p_name));
  return v_tenant;
end $$;

-- Only the invited address learns anything about the invitation.
create function app.preview_invitation(p_token_hash bytea)
returns table (workspace_name text, role text, expires_at timestamptz)
language sql stable security definer set search_path = ''
as $$
  select t.name, i.role, i.expires_at
  from app.invitations i
  join app.tenants t on t.id = i.tenant_id and t.status = 'active'
  join app.users u on u.id = app.current_user_id() and u.email = i.email
  where i.token_hash = p_token_hash and i.status = 'pending' and i.expires_at > now()
$$;

create function app.accept_invitation(p_token_hash bytea) returns uuid
language plpgsql security definer set search_path = ''
as $$
declare
  v_user app.users;
  v_inv app.invitations;
  v_tenant uuid;
  v_membership uuid;
begin
  select u.* into v_user from app.users u join auth.users a on a.id = u.id
  where u.id = app.current_user_id() and a.email_confirmed_at is not null;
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

  insert into app.memberships (tenant_id, user_id, role)
  values (v_tenant, v_user.id, v_inv.role) returning id into v_membership;
  update app.invitations set status = 'accepted', resolved_at = now() where id = v_inv.id;
  insert into app.audit_log (tenant_id, actor_type, actor_id, actor_label, action, target_type, target_id, target_label, details)
  values (v_tenant, 'user', v_user.id, coalesce(nullif(v_user.full_name, ''), v_user.email),
          'member.joined', 'member', v_membership::text, v_user.email, jsonb_build_object('role', v_inv.role));
  return v_tenant;
end $$;

-- Row level security -------------------------------------------------------

alter table app.users enable row level security;
alter table app.users force row level security;
alter table app.plans enable row level security;
alter table app.plans force row level security;
alter table app.tenants enable row level security;
alter table app.tenants force row level security;
alter table app.memberships enable row level security;
alter table app.memberships force row level security;
alter table app.invitations enable row level security;
alter table app.invitations force row level security;
alter table app.subscriptions enable row level security;
alter table app.subscriptions force row level security;
alter table app.audit_log enable row level security;
alter table app.audit_log force row level security;

create policy plans_read on app.plans for select to imboni_api using (true);

create policy memberships_read on app.memberships for select to imboni_api
  using (tenant_id = app.current_tenant_id() or user_id = app.current_user_id());
create policy memberships_update on app.memberships for update to imboni_api
  using (tenant_id = app.current_tenant_id()) with check (tenant_id = app.current_tenant_id());
create policy memberships_delete on app.memberships for delete to imboni_api
  using (tenant_id = app.current_tenant_id());

create policy users_read on app.users for select to imboni_api
  using (id = app.current_user_id() or exists (
    select 1 from app.memberships m where m.user_id = users.id and m.tenant_id = app.current_tenant_id()));
create policy users_update_self on app.users for update to imboni_api
  using (id = app.current_user_id()) with check (id = app.current_user_id());

create policy tenants_read on app.tenants for select to imboni_api
  using (id = app.current_tenant_id() or exists (
    select 1 from app.memberships m
    where m.tenant_id = tenants.id and m.user_id = app.current_user_id() and m.status = 'active'));
create policy tenants_update on app.tenants for update to imboni_api
  using (id = app.current_tenant_id()) with check (id = app.current_tenant_id());

create policy invitations_tenant on app.invitations for all to imboni_api
  using (tenant_id = app.current_tenant_id()) with check (tenant_id = app.current_tenant_id());
create policy subscriptions_read on app.subscriptions for select to imboni_api
  using (tenant_id = app.current_tenant_id());

create policy audit_read on app.audit_log for select to imboni_api
  using (tenant_id = app.current_tenant_id());
create policy audit_append on app.audit_log for insert to imboni_api
  with check (tenant_id = app.current_tenant_id()
    and (actor_type <> 'user' or actor_id = app.current_user_id()));

-- Grants: the least each operation needs -----------------------------------

grant select on app.plans, app.subscriptions to imboni_api;
grant select, update (full_name) on app.users to imboni_api;
grant select, update (name, country, currency, timezone, working_days, work_start, work_end) on app.tenants to imboni_api;
grant select, update (role, status), delete on app.memberships to imboni_api;
grant select, insert, update (status, resolved_at) on app.invitations to imboni_api;
grant select, insert on app.audit_log to imboni_api;

revoke all on all functions in schema app from public;
grant execute on function
  app.current_user_id(), app.current_tenant_id(), app.create_workspace(text, text, text, text),
  app.preview_invitation(bytea), app.accept_invitation(bytea)
to imboni_api;
