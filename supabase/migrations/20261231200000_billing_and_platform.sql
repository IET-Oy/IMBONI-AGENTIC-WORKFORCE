-- Prompt 8: prices, invoices, payments, metering, support access and what the platform may see of it.
--
-- Imboni keeps its own subscriptions and invoices. A payment provider only collects money for an invoice, so it can be
-- replaced. Three processes change billing (company API, platform API, worker), each with its own restricted role. The
-- rules are therefore here, in functions that all three share.

-- Permission ------------------------------------------------------------------------------------------------

insert into app.permissions (position, code, area, description, company_wide) values
  (15, 'billing.manage', 'Company', 'See and change the subscription, invoices and usage', true);
insert into app.role_permissions (tenant_id, role_id, permission_code)
select tenant_id, id, 'billing.manage' from app.roles where key in ('owner', 'administrator');

-- Plans -----------------------------------------------------------------------------------------------------

create function app.is_billing_currency(p text) returns boolean
language sql immutable set search_path = ''
as $$ select p in ('EUR', 'USD', 'GBP', 'SEK', 'NOK', 'DKK', 'CHF', 'CAD', 'AUD', 'KES', 'ZAR', 'NGN', 'INR') $$;
comment on function app.is_billing_currency(text) is 'Only currencies with two decimals, so an amount in cents always means the same.';

alter table app.plans
  add column description text not null default '' check (char_length(description) <= 300),
  add column price_month_cents bigint check (price_month_cents > 0),
  add column price_year_cents bigint check (price_year_cents > 0),
  add column currency char(3) not null default 'EUR' check (app.is_billing_currency(currency)),
  -- Companies can choose it themselves.
  add column is_public boolean not null default false,
  add column max_integrations integer not null default 10 check (max_integrations >= 0),
  add column max_files_per_month integer not null default 500 check (max_files_per_month >= 0),
  add column max_api_requests_per_day integer not null default 100000 check (max_api_requests_per_day >= 1000),
  add constraint plans_public_has_price check (not is_public or price_month_cents is not null or price_year_cents is not null);

-- Billing settings of the platform ----------------------------------------------------------------------------

create table app.billing_settings (
  singleton boolean primary key default true check (singleton),
  seller_name text not null default '' check (char_length(seller_name) <= 200),
  seller_number text not null default '' check (char_length(seller_number) <= 60),
  seller_vat_id text not null default '' check (char_length(seller_vat_id) <= 60),
  seller_address text not null default '' check (char_length(seller_address) <= 500),
  seller_email text not null default '' check (char_length(seller_email) <= 254),
  bank_details text not null default '' check (char_length(bank_details) <= 500),
  -- Unknown until someone decides it. Without it there are no invoices.
  tax_percent numeric(5, 2) check (tax_percent between 0 and 50),
  payment_days smallint not null default 14 check (payment_days between 1 and 90),
  grace_days smallint not null default 7 check (grace_days between 0 and 90),
  suspend_automatically boolean not null default false,
  next_invoice bigint not null default 1,
  updated_at timestamptz not null default now()
);
insert into app.billing_settings default values;

-- Subscriptions -------------------------------------------------------------------------------------------------

-- Why a company is suspended. 'billing' ends by itself when it pays.
alter table app.tenants add column suspended_for text check (suspended_for = 'billing'),
  add check (suspended_for is null or status = 'suspended');

alter table app.subscriptions
  drop constraint subscriptions_status_check,
  add constraint subscriptions_status_check check (status in ('trialing', 'active', 'past_due', 'suspended', 'cancelled')),
  -- Empty for a subscription that the platform manages by hand, without invoices.
  add column billing_interval text check (billing_interval in ('month', 'year')),
  -- What was agreed. A new price of the plan does not change it.
  add column price_cents bigint check (price_cents >= 0),
  add column currency char(3),
  add column period_start timestamptz,
  add column period_end timestamptz,
  add column grace_ends_at timestamptz,
  add column trial_reminded_at timestamptz,
  add column cancel_at_period_end boolean not null default false,
  add column next_plan_code text references app.plans (code),
  add column next_interval text check (next_interval in ('month', 'year')),
  add check (num_nonnulls(billing_interval, price_cents, currency, period_start, period_end) in (0, 5)),
  add check ((next_plan_code is null) = (next_interval is null)),
  add check (period_end > period_start);
create index subscriptions_period_idx on app.subscriptions (period_end) where period_end is not null;

create table app.subscription_events (
  id bigint generated always as identity primary key,
  tenant_id uuid not null references app.tenants (id),
  actor_label text not null,
  changes jsonb not null,
  created_at timestamptz not null default now()
);
create index subscription_events_idx on app.subscription_events (tenant_id, id desc);

create table app.billing_profiles (
  tenant_id uuid primary key references app.tenants (id),
  name text not null check (char_length(btrim(name)) between 2 and 200),
  address text not null check (char_length(btrim(address)) between 5 and 500),
  vat_id text not null default '' check (char_length(vat_id) <= 60),
  email text not null default '' check (char_length(email) <= 254),
  updated_at timestamptz not null default now()
);
-- Set by the platform only: a company can't choose its own tax.
create table app.billing_tax (
  tenant_id uuid primary key references app.tenants (id),
  percent numeric(5, 2) not null check (percent between 0 and 50),
  note text not null default '' check (char_length(note) <= 300)
);

create table app.invoices (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  number text not null unique,
  -- start: a new period from the day it is paid. change: a better plan for the rest of the period. renewal: the next period.
  kind text not null check (kind in ('start', 'change', 'renewal')),
  status text not null default 'open' check (status in ('open', 'paid', 'void')),
  plan_code text not null references app.plans (code),
  billing_interval text not null check (billing_interval in ('month', 'year')),
  price_cents bigint not null,
  period_start timestamptz,
  period_end timestamptz,
  currency char(3) not null,
  lines jsonb not null,
  net_cents bigint not null check (net_cents >= 0),
  tax_percent numeric(5, 2) not null,
  tax_cents bigint not null check (tax_cents >= 0),
  total_cents bigint not null,
  tax_note text not null default '',
  -- Copies, so that an invoice never changes.
  seller jsonb not null,
  buyer jsonb not null,
  issued_at timestamptz not null default now(),
  due_at timestamptz not null,
  paid_at timestamptz,
  paid_by text check (paid_by in ('card', 'transfer', 'nothing_due')),
  payment_reference text not null default '' check (char_length(payment_reference) <= 200),
  payment_problem text not null default '' check (char_length(payment_problem) <= 300),
  voided_at timestamptz,
  void_reason text not null default '' check (char_length(void_reason) <= 300),
  unique (tenant_id, id),
  check (total_cents = net_cents + tax_cents),
  check ((status = 'paid') = (paid_at is not null) and (paid_at is null) = (paid_by is null)),
  check ((status = 'void') = (voided_at is not null))
);
create index invoices_company_idx on app.invoices (tenant_id, issued_at desc);
create index invoices_open_idx on app.invoices (due_at) where status = 'open';
-- One order at a time.
create unique index invoices_one_order_idx on app.invoices (tenant_id) where status = 'open' and kind in ('start', 'change');

-- An issued invoice is a legal document: only its payment or its cancellation is added.
create function app.keep_invoice() returns trigger
language plpgsql set search_path = ''
as $$
begin
  if tg_op = 'DELETE' or old.status <> 'open' or row(new.id, new.tenant_id, new.number, new.kind, new.plan_code,
      new.billing_interval, new.price_cents, new.currency, new.lines, new.net_cents, new.tax_percent, new.tax_cents,
      new.total_cents, new.tax_note, new.seller, new.buyer, new.issued_at, new.due_at)
    is distinct from row(old.id, old.tenant_id, old.number, old.kind, old.plan_code,
      old.billing_interval, old.price_cents, old.currency, old.lines, old.net_cents, old.tax_percent, old.tax_cents,
      old.total_cents, old.tax_note, old.seller, old.buyer, old.issued_at, old.due_at) then
    raise exception 'An issued invoice can''t be changed' using errcode = 'insufficient_privilege';
  end if;
  return new;
end $$;
create trigger invoices_keep before update or delete on app.invoices for each row execute function app.keep_invoice();

-- Every message from a payment provider, once. Money that fits no open invoice stays visible here.
create table app.payment_events (
  provider text not null,
  event_id text not null check (char_length(event_id) <= 200),
  invoice_id uuid references app.invoices (id),
  amount_cents bigint not null,
  currency text not null,
  reference text not null default '',
  outcome text not null check (outcome in ('settled', 'failed', 'unmatched')),
  created_at timestamptz not null default now(),
  primary key (provider, event_id)
);
create index payment_events_unmatched_idx on app.payment_events (created_at desc) where outcome = 'unmatched';

-- A page at the provider where an invoice can be paid. Used again while it is valid, so nobody pays twice by accident.
create table app.payment_pages (
  invoice_id uuid primary key references app.invoices (id),
  tenant_id uuid not null references app.tenants (id),
  url text not null check (char_length(url) <= 4000),
  -- The provider's name for the page, to ask what became of it.
  reference text not null check (char_length(reference) <= 200),
  expires_at timestamptz not null
);

-- Notifications about billing lead to the billing page, so they need no other place.
alter table app.notifications
  drop constraint notifications_kind_check,
  add constraint notifications_kind_check check (kind in ('run_succeeded', 'run_failed', 'run_waiting', 'run_needs_person',
    'plan_ready', 'chief_replied', 'chief_question', 'issue_raised', 'report_ready',
    'task_assigned', 'task_commented', 'task_review', 'task_reviewed', 'task_overdue', 'task_escalated',
    'workflow_waiting', 'workflow_failed', 'workflow_message', 'billing', 'support')),
  drop constraint notifications_check,
  add constraint notifications_check check (kind in ('billing', 'support')
    or num_nonnulls(execution_id, initiative_id, task_id, workflow_run_id) > 0);

create function app.tell_billing(p_tenant uuid, p_kind text, p_title text) returns void
language sql set search_path = ''
as $$
  insert into app.notifications (tenant_id, user_id, kind, title)
  select distinct p_tenant, m.user_id, p_kind, left(p_title, 300)
  from app.memberships m join app.roles r on r.id = m.role_id
    left join app.role_permissions p on p.role_id = r.id and p.permission_code = 'billing.manage'
  where m.tenant_id = p_tenant and m.status = 'active'
    -- Only owners decide about support access.
    and (r.key = 'owner' or p.role_id is not null and p_kind = 'billing')
$$;

-- Who is acting, for both logs: a person of the company, the platform, or Imboni by itself.
create function app.billing_log(p_tenant uuid, p_action text, p_target_type text, p_target text, p_label text, p_details jsonb)
returns text
language plpgsql set search_path = ''
as $$
declare v_id uuid; v_label text;
begin
  select u.id, coalesce(nullif(u.full_name, ''), u.email) into v_id, v_label
  from app.memberships m join app.users u on u.id = m.user_id
  where m.tenant_id = p_tenant and p_tenant = app.current_tenant_id() and m.user_id = app.current_user_id() and m.status = 'active';
  v_label := coalesce(v_label, case when app.is_platform_staff() then 'Imboni platform' else 'Imboni' end);
  insert into app.audit_log (tenant_id, actor_type, actor_id, actor_label, action, target_type, target_id, target_label, details)
  values (p_tenant, case when v_id is null then 'system' else 'user' end, v_id, v_label, p_action, p_target_type, p_target, p_label, p_details);
  return v_label;
end $$;

-- The history can't be forgotten: whoever changes a subscription, the database notes it.
create function app.note_subscription() returns trigger
language plpgsql security definer set search_path = ''
as $$
declare v_changes jsonb; v_actor text;
begin
  select coalesce(jsonb_object_agg(n.key, jsonb_build_object('from', o.value, 'to', n.value)), '{}') into v_changes
  from jsonb_each(to_jsonb(new)) n join jsonb_each(to_jsonb(old)) o on o.key = n.key
  where n.value is distinct from o.value and n.key in ('plan_code', 'status', 'trial_ends_at', 'billing_interval', 'price_cents',
    'cancel_at_period_end', 'next_plan_code', 'next_interval');
  if v_changes = '{}' then return null; end if;
  v_actor := app.billing_log(new.tenant_id, 'subscription.changed', 'workspace', new.tenant_id::text,
    (select t.name from app.tenants t where t.id = new.tenant_id), v_changes);
  insert into app.subscription_events (tenant_id, actor_label, changes) values (new.tenant_id, v_actor, v_changes);
  return null;
end $$;
create trigger subscriptions_note after update on app.subscriptions for each row execute function app.note_subscription();

-- The rules -----------------------------------------------------------------------------------------------------

create function app.billing_ready() returns boolean
language sql stable security definer set search_path = ''
as $$ select btrim(seller_name) <> '' and btrim(seller_address) <> '' and tax_percent is not null from app.billing_settings $$;

-- What a change would mean. now: it is paid now and starts then. period_end: it starts with the next period.
create function app.billing_quote(p_tenant uuid, p_plan text, p_interval text)
returns table (starts text, kind text, price_cents bigint, credit_cents bigint, net_cents bigint, tax_percent numeric,
  tax_cents bigint, total_cents bigint, currency text, tax_note text, period_end timestamptz)
language plpgsql stable security definer set search_path = ''
as $$
declare s app.subscriptions; p app.plans; o app.plans; v_left numeric; v_level bigint; v_old_level bigint;
begin
  if not app.billing_ready() then raise exception 'Billing is not set up' using errcode = 'IM007'; end if;
  select * into p from app.plans where code = p_plan and is_active;
  price_cents := case p_interval when 'month' then p.price_month_cents when 'year' then p.price_year_cents end;
  if price_cents is null then raise exception 'Not for sale' using errcode = 'IM008'; end if;
  select * into s from app.subscriptions where tenant_id = p_tenant;
  currency := p.currency; credit_cents := 0; starts := 'now'; kind := 'start'; net_cents := price_cents;
  period_end := now() + ('1 ' || p_interval)::interval;
  if exists (select from app.invoices i where i.tenant_id = p_tenant and i.status = 'open' and i.kind = 'renewal') then
    raise exception 'Pay the open invoice first' using errcode = 'IM009';
  end if;
  if s.status in ('active', 'past_due') and s.period_end > now() then
    if s.plan_code = p_plan and s.billing_interval = p_interval then
      raise exception 'Already on this plan' using errcode = 'IM011';
    end if;
    select * into o from app.plans where code = s.plan_code;
    v_left := extract(epoch from s.period_end - now()) / extract(epoch from s.period_end - s.period_start);
    v_level := coalesce(p.price_month_cents, p.price_year_cents / 12);
    v_old_level := coalesce(o.price_month_cents, o.price_year_cents / 12, 0);
    if s.currency = p.currency and s.billing_interval = p_interval and price_cents > s.price_cents then
      kind := 'change'; period_end := s.period_end; net_cents := round((price_cents - s.price_cents) * v_left);
    elsif s.currency = p.currency and s.billing_interval = 'month' and p_interval = 'year' and v_level >= v_old_level then
      credit_cents := least(round(s.price_cents * v_left), price_cents); net_cents := price_cents - credit_cents;
    else
      starts := 'period_end'; kind := 'renewal'; period_end := s.period_end;
    end if;
  end if;
  select coalesce(t.percent, b.tax_percent), coalesce(t.note, '') into tax_percent, tax_note
  from app.billing_settings b left join app.billing_tax t on t.tenant_id = p_tenant;
  tax_cents := round(net_cents * tax_percent / 100); total_cents := net_cents + tax_cents;
  return next;
end $$;

create function app.issue_invoice(p_tenant uuid, p_kind text, p_plan text, p_interval text, p_price bigint, p_currency text,
  p_lines jsonb, p_net bigint, p_start timestamptz, p_end timestamptz) returns app.invoices
language plpgsql set search_path = ''
as $$
declare b app.billing_settings; v app.invoices; v_percent numeric; v_note text; v_tax bigint; v_buyer jsonb;
begin
  -- The row lock keeps the numbers without gaps or repeats.
  update app.billing_settings set next_invoice = next_invoice + 1 returning * into b;
  select coalesce(t.percent, b.tax_percent), coalesce(t.note, '') into v_percent, v_note
  from (select 1) one left join app.billing_tax t on t.tenant_id = p_tenant;
  select jsonb_build_object('name', p.name, 'address', p.address, 'vat_id', p.vat_id, 'email', p.email, 'country', c.country)
  into v_buyer from app.billing_profiles p join app.tenants c on c.id = p.tenant_id where p.tenant_id = p_tenant;
  if v_buyer is null then raise exception 'Billing details are missing' using errcode = 'IM010'; end if;
  v_tax := round(p_net * v_percent / 100);
  insert into app.invoices (tenant_id, number, kind, plan_code, billing_interval, price_cents, currency, lines, net_cents,
    tax_percent, tax_cents, total_cents, tax_note, seller, buyer, period_start, period_end, due_at)
  values (p_tenant, 'IMB-' || lpad((b.next_invoice - 1)::text, 6, '0'), p_kind, p_plan, p_interval, p_price, p_currency, p_lines, p_net,
    v_percent, v_tax, p_net + v_tax, v_note, jsonb_build_object('name', b.seller_name, 'number', b.seller_number,
      'vat_id', b.seller_vat_id, 'address', b.seller_address, 'email', b.seller_email, 'bank_details', b.bank_details),
    v_buyer, p_start, p_end, now() + make_interval(days => b.payment_days)) returning * into v;
  perform app.billing_log(p_tenant, 'invoice.issued', 'invoice', v.id::text, v.number,
    jsonb_build_object('total_cents', v.total_cents, 'currency', v.currency));
  return v;
end $$;

create function app.void_invoice(p_invoice uuid, p_reason text) returns void
language plpgsql set search_path = ''
as $$
declare v app.invoices;
begin
  update app.invoices set status = 'void', voided_at = now(), void_reason = p_reason
  where id = p_invoice and status = 'open' returning * into v;
  if v.id is null then raise exception 'Not open' using errcode = 'IM012'; end if;
  perform app.billing_log(v.tenant_id, 'invoice.voided', 'invoice', v.id::text, v.number, jsonb_build_object('reason', p_reason));
  if v.kind = 'renewal' and not exists (
      select from app.invoices i where i.tenant_id = v.tenant_id and i.status = 'open' and i.kind = 'renewal' and i.due_at < now()) then
    update app.subscriptions set status = 'active', grace_ends_at = null where tenant_id = v.tenant_id and status = 'past_due';
  end if;
end $$;

create function app.void_orders(p_tenant uuid, p_reason text) returns void
language sql set search_path = ''
as $$
  select app.void_invoice(i.id, p_reason) from app.invoices i
  where i.tenant_id = p_tenant and i.status = 'open' and i.kind in ('start', 'change')
$$;

-- Call with the company locked.
create function app.settle_invoice(p_invoice uuid, p_by text, p_reference text) returns void
language plpgsql set search_path = ''
as $$
declare v app.invoices; s app.subscriptions; v_start timestamptz; v_end timestamptz;
begin
  select * into v from app.invoices where id = p_invoice and status = 'open' for update;
  if v.id is null then raise exception 'Not open' using errcode = 'IM012'; end if;
  select * into s from app.subscriptions where tenant_id = v.tenant_id;
  v_start := v.period_start; v_end := v.period_end;
  -- A renewal paid after a suspension starts anew: nobody pays for time without access.
  if v.kind = 'start' or (v.kind = 'renewal' and s.status = 'suspended') then
    v_start := now(); v_end := now() + ('1 ' || v.billing_interval)::interval;
  end if;
  update app.invoices set status = 'paid', paid_at = now(), paid_by = p_by, payment_reference = p_reference,
    payment_problem = '', period_start = v_start, period_end = v_end where id = v.id;
  perform app.billing_log(v.tenant_id, 'invoice.paid', 'invoice', v.id::text, v.number, jsonb_build_object('paid_by', p_by));
  if v.kind = 'renewal' then
    update app.subscriptions set grace_ends_at = null, status = 'active',
      period_start = case when s.status = 'suspended' then v_start else period_start end,
      period_end = case when s.status = 'suspended' then v_end else period_end end
    where tenant_id = v.tenant_id and status in ('active', 'past_due', 'suspended') and not exists (
      select from app.invoices i where i.tenant_id = v.tenant_id and i.status = 'open' and i.kind = 'renewal' and i.due_at < now());
  else
    -- What was owed for an earlier subscription stays owed, but a new period begins.
    update app.subscriptions set plan_code = v.plan_code, billing_interval = v.billing_interval, price_cents = v.price_cents,
      currency = v.currency, period_start = v_start, period_end = v_end, status = 'active', trial_ends_at = null,
      grace_ends_at = null, cancel_at_period_end = false, next_plan_code = null, next_interval = null
    where tenant_id = v.tenant_id;
  end if;
  update app.tenants t set status = 'active', suspended_for = null from app.subscriptions x
  where t.id = v.tenant_id and x.tenant_id = t.id and x.status = 'active' and t.suspended_for = 'billing';
  if v.total_cents > 0 then
    perform app.tell_billing(v.tenant_id, 'billing', 'Payment received for invoice ' || v.number);
  end if;
end $$;

-- Returns the invoice to pay, or nothing if the change waits for the next period.
create function app.place_order(p_tenant uuid, p_plan text, p_interval text) returns uuid
language plpgsql set search_path = ''
as $$
declare q record; p app.plans; v app.invoices; v_lines jsonb;
begin
  perform 1 from app.tenants where id = p_tenant and (status = 'active' or suspended_for = 'billing') for no key update;
  if not found then raise exception 'Not active' using errcode = 'IM008'; end if;
  if not exists (select from app.billing_profiles where tenant_id = p_tenant) then
    raise exception 'Billing details are missing' using errcode = 'IM010';
  end if;
  select * into q from app.billing_quote(p_tenant, p_plan, p_interval);
  perform app.void_orders(p_tenant, 'Replaced by another order');
  if q.starts = 'period_end' then
    update app.subscriptions set next_plan_code = p_plan, next_interval = p_interval, cancel_at_period_end = false where tenant_id = p_tenant;
    return null;
  end if;
  select * into p from app.plans where code = p_plan;
  v_lines := case when q.kind = 'change'
    then jsonb_build_array(jsonb_build_object('text', p.name || ' plan, difference until the end of the period', 'cents', q.net_cents))
    else jsonb_build_array(jsonb_build_object('text', p.name || ' plan, one ' || p_interval, 'cents', q.price_cents)) end;
  if q.credit_cents > 0 then
    v_lines := v_lines || jsonb_build_object('text', 'Unused time of the current period', 'cents', -q.credit_cents);
  end if;
  v := app.issue_invoice(p_tenant, q.kind, p_plan, p_interval, q.price_cents, q.currency, v_lines, q.net_cents,
    case when q.kind = 'change' then now() end, case when q.kind = 'change' then q.period_end end);
  if v.total_cents = 0 then perform app.settle_invoice(v.id, 'nothing_due', ''); end if;
  return v.id;
end $$;

-- What the company may do. Python has checked the person's permission; the company comes from the transaction. ----

create function app.my_billing_quote(p_plan text, p_interval text)
returns table (starts text, kind text, price_cents bigint, credit_cents bigint, net_cents bigint, tax_percent numeric,
  tax_cents bigint, total_cents bigint, currency text, tax_note text, period_end timestamptz)
language plpgsql stable security definer set search_path = ''
as $$
begin
  if not exists (select from app.plans p where p.code = p_plan and p.is_public) then
    raise exception 'Not for sale' using errcode = 'IM008';
  end if;
  return query select * from app.billing_quote(app.current_tenant_id(), p_plan, p_interval);
end $$;

create function app.my_billing_order(p_plan text, p_interval text) returns uuid
language plpgsql security definer set search_path = ''
as $$
begin
  if not exists (select from app.plans p where p.code = p_plan and p.is_public) then
    raise exception 'Not for sale' using errcode = 'IM008';
  end if;
  return app.place_order(app.current_tenant_id(), p_plan, p_interval);
end $$;

create function app.my_billing_withdraw(p_invoice uuid) returns void
language plpgsql security definer set search_path = ''
as $$
begin
  perform 1 from app.tenants where id = app.current_tenant_id() for no key update;
  perform 1 from app.invoices where id = p_invoice and tenant_id = app.current_tenant_id() and status = 'open' and kind <> 'renewal';
  if not found then raise exception 'Not open' using errcode = 'IM012'; end if;
  perform app.void_invoice(p_invoice, 'Withdrawn by the company');
end $$;

-- True: end with the period. False: go on as before, also instead of a planned change.
create function app.my_billing_cancel(p_cancel boolean) returns void
language plpgsql security definer set search_path = ''
as $$
begin
  perform 1 from app.tenants where id = app.current_tenant_id() for no key update;
  update app.subscriptions set cancel_at_period_end = p_cancel, next_plan_code = null, next_interval = null
  where tenant_id = app.current_tenant_id() and status in ('active', 'past_due') and period_end is not null;
  if not found then raise exception 'Nothing to change' using errcode = 'IM008'; end if;
  if p_cancel then perform app.void_orders(app.current_tenant_id(), 'The subscription was cancelled'); end if;
end $$;

-- A message from a payment provider, after its signature was checked.
create function app.receive_payment(p_provider text, p_event text, p_invoice uuid, p_amount bigint, p_currency text,
  p_reference text, p_succeeded boolean) returns text
language plpgsql security definer set search_path = ''
as $$
declare v app.invoices; v_outcome text;
begin
  select * into v from app.invoices where id = p_invoice;
  perform 1 from app.tenants where id = v.tenant_id for no key update;
  select * into v from app.invoices where id = p_invoice;
  v_outcome := case when not p_succeeded then 'failed'
    when v.id is not null and v.status = 'open' and v.total_cents = p_amount and v.currency = upper(p_currency) then 'settled'
    else 'unmatched' end;
  insert into app.payment_events (provider, event_id, invoice_id, amount_cents, currency, reference, outcome)
  values (p_provider, p_event, v.id, p_amount, upper(p_currency), left(p_reference, 200), v_outcome) on conflict do nothing;
  if not found then return 'repeated'; end if;
  if v_outcome = 'settled' then
    perform app.settle_invoice(v.id, 'card', left(p_reference, 200));
  elsif v_outcome = 'failed' and v.status = 'open' then
    update app.invoices set payment_problem = 'The payment didn''t go through.' where id = v.id;
    delete from app.payment_pages where invoice_id = v.id;
    perform app.tell_billing(v.tenant_id, 'billing', 'The payment for invoice ' || v.number || ' didn''t go through');
  end if;
  return v_outcome;
end $$;

-- What platform administrators may do ----------------------------------------------------------------------------

create function app.require_staff() returns void
language plpgsql stable security definer set search_path = ''
as $$
begin
  if not app.is_platform_staff() then raise exception 'Staff only' using errcode = 'insufficient_privilege'; end if;
end $$;

create function app.platform_order(p_tenant uuid, p_plan text, p_interval text) returns uuid
language plpgsql security definer set search_path = ''
as $$
begin
  perform app.require_staff();
  return app.place_order(p_tenant, p_plan, p_interval);
end $$;

create function app.platform_record_payment(p_invoice uuid, p_reference text) returns void
language plpgsql security definer set search_path = ''
as $$
begin
  perform app.require_staff();
  perform 1 from app.tenants where id = (select tenant_id from app.invoices where id = p_invoice) for no key update;
  perform app.settle_invoice(p_invoice, 'transfer', p_reference);
end $$;

create function app.platform_void_invoice(p_invoice uuid, p_reason text) returns void
language plpgsql security definer set search_path = ''
as $$
begin
  perform app.require_staff();
  perform 1 from app.tenants where id = (select tenant_id from app.invoices where id = p_invoice) for no key update;
  perform app.void_invoice(p_invoice, p_reason);
end $$;

-- A subscription managed by hand: for partners, for IET's own company, or to put something right. No invoices follow.
create function app.platform_set_subscription(p_tenant uuid, p_plan text, p_status text, p_trial_ends timestamptz) returns void
language plpgsql security definer set search_path = ''
as $$
begin
  perform app.require_staff();
  perform 1 from app.tenants where id = p_tenant for no key update;
  perform app.void_orders(p_tenant, 'The subscription was changed by Imboni');
  update app.subscriptions set plan_code = p_plan, status = p_status, trial_ends_at = p_trial_ends, trial_reminded_at = null,
    billing_interval = null, price_cents = null, currency = null, period_start = null, period_end = null, grace_ends_at = null,
    cancel_at_period_end = false, next_plan_code = null, next_interval = null where tenant_id = p_tenant;
  if p_status = 'cancelled' then
    update app.tenants set status = 'suspended', suspended_for = 'billing' where id = p_tenant and status = 'active';
  else
    update app.tenants set status = 'active', suspended_for = null where id = p_tenant and suspended_for = 'billing';
  end if;
end $$;

-- True: only reading is possible. False: work goes on. The reason is logged by the caller.
create function app.platform_suspend(p_tenant uuid, p_suspend boolean) returns void
language plpgsql security definer set search_path = ''
as $$
declare t app.tenants; s app.subscriptions;
begin
  perform app.require_staff();
  select * into t from app.tenants where id = p_tenant for no key update;
  if p_suspend then
    update app.tenants set status = 'suspended', suspended_for = null where id = p_tenant and status in ('active', 'suspended');
    return;
  end if;
  select * into s from app.subscriptions where tenant_id = p_tenant;
  if t.suspended_for = 'billing' and s.status = 'cancelled' then
    raise exception 'It needs a subscription first' using errcode = 'IM014';
  end if;
  update app.tenants set status = 'active', suspended_for = null where id = p_tenant and status = 'suspended';
  -- Nobody pays for time without access, and someone who still has to pay gets new time for it.
  update app.subscriptions set period_end = case when period_end < now() then now() else period_end end,
    status = case when status <> 'suspended' then status when period_end is null then 'trialing' else 'past_due' end,
    grace_ends_at = case when status = 'suspended'
      then now() + make_interval(days => greatest(1, (select grace_days from app.billing_settings))) else grace_ends_at end
  where tenant_id = p_tenant;
end $$;

-- The worker: renewals, late payments, ends of trials -----------------------------------------------------------------

create function app.advance_billing(p_tenant uuid) returns void
language plpgsql set search_path = ''
as $$
declare s app.subscriptions; b app.billing_settings; t app.tenants; p app.plans; v app.invoices; v_price bigint; v_end timestamptz;
  v_plan_name text;
begin
  select * into t from app.tenants where id = p_tenant for no key update;
  select * into s from app.subscriptions where tenant_id = p_tenant;
  select * into b from app.billing_settings;
  if t.status = 'cancelled' then
    perform app.void_orders(p_tenant, 'The company was closed');
    update app.subscriptions set status = 'cancelled', cancel_at_period_end = false, next_plan_code = null, next_interval = null
    where tenant_id = p_tenant and status <> 'cancelled';
    return;
  end if;
  -- An order that nobody paid.
  perform app.void_invoice(i.id, 'Not paid in time') from app.invoices i
  where i.tenant_id = p_tenant and i.status = 'open' and i.kind in ('start', 'change') and i.due_at < now();
  if t.status <> 'active' then return; end if;

  if s.status in ('active', 'past_due') and s.period_end <= now() then
    perform app.void_orders(p_tenant, 'The period ended');
    if s.cancel_at_period_end then
      update app.subscriptions set status = 'cancelled', cancel_at_period_end = false, grace_ends_at = null where tenant_id = p_tenant;
      update app.tenants set status = 'suspended', suspended_for = 'billing' where id = p_tenant;
      perform app.tell_billing(p_tenant, 'billing', 'Your subscription has ended. Everything can still be read.');
      return;
    end if;
    if not app.billing_ready() then raise exception 'Billing is not set up' using errcode = 'IM007'; end if;
    if s.next_plan_code is not null then
      select * into p from app.plans where code = s.next_plan_code and is_active;
      v_price := case s.next_interval when 'month' then p.price_month_cents else p.price_year_cents end;
      -- If it is no longer for sale, the company keeps what it has.
      update app.subscriptions set next_plan_code = null, next_interval = null,
        plan_code = case when v_price is null then plan_code else s.next_plan_code end,
        billing_interval = case when v_price is null then billing_interval else s.next_interval end,
        price_cents = coalesce(v_price, price_cents), currency = case when v_price is null then currency else p.currency end
      where tenant_id = p_tenant returning * into s;
    end if;
    v_end := s.period_end + ('1 ' || s.billing_interval)::interval;
    select name into v_plan_name from app.plans where code = s.plan_code;
    v := app.issue_invoice(p_tenant, 'renewal', s.plan_code, s.billing_interval, s.price_cents, s.currency,
      jsonb_build_array(jsonb_build_object('text', v_plan_name || ' plan, one ' || s.billing_interval, 'cents', s.price_cents)),
      s.price_cents, s.period_end, v_end);
    update app.subscriptions set period_start = s.period_end, period_end = v_end where tenant_id = p_tenant returning * into s;
    if v.total_cents = 0 then
      perform app.settle_invoice(v.id, 'nothing_due', '');
    else
      perform app.tell_billing(p_tenant, 'billing', 'Invoice ' || v.number || ' is ready to pay');
    end if;
  end if;

  if s.status = 'active' and s.period_end is not null and exists (select from app.invoices i where i.tenant_id = p_tenant and i.status = 'open'
      and i.kind = 'renewal' and i.due_at < now()) then
    update app.subscriptions set status = 'past_due', grace_ends_at = now() + make_interval(days => b.grace_days)
    where tenant_id = p_tenant returning * into s;
    perform app.tell_billing(p_tenant, 'billing', 'An invoice is overdue');
  end if;

  if s.status = 'trialing' and s.trial_reminded_at is null and s.trial_ends_at < now() + interval '3 days' then
    update app.subscriptions set trial_reminded_at = now() where tenant_id = p_tenant;
    perform app.tell_billing(p_tenant, 'billing', case when s.trial_ends_at < now() then 'Your trial has ended' else 'Your trial ends soon' end);
  end if;

  if not b.suspend_automatically then return; end if;
  if s.status = 'trialing' and s.trial_ends_at < now() and s.grace_ends_at is null then
    update app.subscriptions set grace_ends_at = now() + make_interval(days => b.grace_days) where tenant_id = p_tenant returning * into s;
  end if;
  if s.status in ('trialing', 'past_due') and s.grace_ends_at <= now() then
    update app.subscriptions set status = 'suspended', grace_ends_at = null where tenant_id = p_tenant;
    update app.tenants set status = 'suspended', suspended_for = 'billing' where id = p_tenant;
    perform app.tell_billing(p_tenant, 'billing', 'Your company was suspended because of an unpaid subscription. Everything can still be read.');
  end if;
end $$;

-- The worker asks which companies need attention and then handles each in its own transaction. One company's problem
-- never stops the others, and no lock is held longer than one company takes.
create function app.worker_companies_to_bill() returns setof uuid
language sql stable security definer set search_path = ''
as $$
  select s.tenant_id from app.subscriptions s join app.tenants t on t.id = s.tenant_id cross join app.billing_settings b
  where s.period_end <= now() and s.status in ('active', 'past_due') and t.status = 'active'
    or t.status = 'cancelled' and s.status <> 'cancelled'
    or s.status = 'trialing' and t.status = 'active' and (
      s.trial_reminded_at is null and s.trial_ends_at < now() + interval '3 days'
      or b.suspend_automatically and s.grace_ends_at is null and s.trial_ends_at < now())
    or b.suspend_automatically and s.grace_ends_at <= now() and t.status = 'active'
    or exists (select from app.invoices i where i.tenant_id = s.tenant_id and i.status = 'open' and i.due_at < now()
      and (i.kind <> 'renewal' or s.status = 'active' and s.period_end is not null and t.status = 'active'))
$$;

create function app.worker_bill(p_tenant uuid) returns void
language plpgsql security definer set search_path = ''
as $$
begin
  -- After a long pause of the worker, several periods may have ended.
  for v_step in 1..24 loop
    perform app.advance_billing(p_tenant);
    exit when not exists (select from app.subscriptions s join app.tenants t on t.id = s.tenant_id and t.status = 'active'
      where s.tenant_id = p_tenant and s.period_end <= now() and s.status in ('active', 'past_due'));
  end loop;
end $$;

-- Recurring revenue at the end of each day. A year counts as a twelfth a month. Currencies are never added up.
create table app.revenue_days (
  day date not null,
  currency char(3) not null,
  monthly_cents bigint not null,
  subscriptions integer not null,
  primary key (day, currency)
);

create function app.worker_count_revenue() returns void
language sql security definer set search_path = ''
as $$
  insert into app.revenue_days (day, currency, monthly_cents, subscriptions)
  select (now() at time zone 'UTC')::date, s.currency,
    sum(case s.billing_interval when 'year' then round(s.price_cents / 12.0) else s.price_cents end), count(*)
  from app.subscriptions s join app.tenants t on t.id = s.tenant_id and t.status = 'active'
  where s.status in ('active', 'past_due') and s.price_cents > 0 group by s.currency
  on conflict (day, currency) do update set monthly_cents = excluded.monthly_cents, subscriptions = excluded.subscriptions;
  update app.revenue_days r set monthly_cents = 0, subscriptions = 0
  where r.day = (now() at time zone 'UTC')::date and not exists (
    select from app.subscriptions s join app.tenants t on t.id = s.tenant_id and t.status = 'active'
    where s.status in ('active', 'past_due') and s.price_cents > 0 and s.currency = r.currency);
$$;

-- Usage -----------------------------------------------------------------------------------------------------------------

alter table app.usage_records
  drop constraint usage_records_metric_check,
  add constraint usage_records_metric_check check (metric in ('active_users', 'ai_employees', 'storage_bytes', 'integrations',
    'agent_runs', 'agent_runs_failed', 'workflow_runs', 'workflow_runs_failed', 'ai_requests', 'ai_tokens', 'ai_cost_micros',
    'files_read', 'files_failed', 'integration_failures', 'api_requests'));
create index usage_records_day_idx on app.usage_records (day, metric);

create table app.ai_usage_days (
  tenant_id uuid not null references app.tenants (id),
  day date not null,
  provider text not null,
  -- Whose key was used. Only 'platform' costs IET money.
  key_source text not null,
  simulated boolean not null,
  requests bigint not null,
  failures bigint not null,
  tokens bigint not null,
  cost_micros bigint not null,
  primary key (tenant_id, day, provider, key_source, simulated)
);
create index ai_usage_days_day_idx on app.ai_usage_days (day);

-- What is there now is read for today. What happened is counted for today and yesterday, so late results are included.
create or replace function app.worker_record_usage() returns integer
language sql security definer set search_path = ''
as $$
  with days as (
    select d.day, d.day::timestamp at time zone 'UTC' as since, (d.day + 1)::timestamp at time zone 'UTC' as until
    from (values ((now() at time zone 'UTC')::date), ((now() at time zone 'UTC')::date - 1)) as d (day)),
  ai as (
    insert into app.ai_usage_days (tenant_id, day, provider, key_source, simulated, requests, failures, tokens, cost_micros)
    select r.tenant_id, d.day, r.provider, r.key_source, r.simulated, count(*), count(*) filter (where r.status = 'failed'),
      coalesce(sum(coalesce(r.input_tokens, 0) + coalesce(r.output_tokens, 0)), 0), coalesce(sum(coalesce(r.cost_micros, r.reserved_micros)), 0)
    from days d join app.ai_requests r on r.created_at >= d.since and r.created_at < d.until
    group by r.tenant_id, d.day, r.provider, r.key_source, r.simulated
    on conflict (tenant_id, day, provider, key_source, simulated) do update set requests = excluded.requests,
      failures = excluded.failures, tokens = excluded.tokens, cost_micros = excluded.cost_micros returning 1),
  readings as (
    select t.id as tenant_id, (now() at time zone 'UTC')::date as day, x.metric, x.quantity
    from app.tenants t cross join lateral (values
      ('active_users', (select count(*) from app.memberships m where m.tenant_id = t.id and m.status = 'active')),
      ('ai_employees', (select count(*) from app.agents a where a.tenant_id = t.id and a.status <> 'archived')),
      ('integrations', (select count(*) from app.integration_connections c where c.tenant_id = t.id and c.status <> 'disconnected')),
      ('storage_bytes', (select coalesce(sum(d.size_bytes), 0)::bigint from app.document_versions d where d.tenant_id = t.id)
        + (select coalesce(sum(p.size_bytes), 0)::bigint from app.agent_portraits p where p.tenant_id = t.id))
    ) as x (metric, quantity)
    where t.status <> 'cancelled'
    union all
    select e.tenant_id, d.day, x.metric, x.quantity
    from days d cross join lateral (
      select r.tenant_id, count(*) as n from app.executions r where r.created_at >= d.since and r.created_at < d.until group by 1) e
      cross join lateral (values ('agent_runs', e.n)) as x (metric, quantity)
    union all
    select r.tenant_id, d.day, 'agent_runs_failed', count(*) from days d
      join app.executions r on r.status = 'failed' and r.finished_at >= d.since and r.finished_at < d.until group by 1, 2
    union all
    select r.tenant_id, d.day, 'workflow_runs', count(*) from days d
      join app.workflow_runs r on r.created_at >= d.since and r.created_at < d.until group by 1, 2
    union all
    select r.tenant_id, d.day, 'workflow_runs_failed', count(*) from days d
      join app.workflow_runs r on r.status = 'failed' and r.finished_at >= d.since and r.finished_at < d.until group by 1, 2
    union all
    select r.tenant_id, d.day, 'integration_failures', count(*) from days d
      join app.integration_events r on not r.succeeded and r.created_at >= d.since and r.created_at < d.until group by 1, 2
    union all
    select r.tenant_id, d.day, x.metric, case x.metric when 'ai_requests' then count(*)
        when 'ai_tokens' then coalesce(sum(coalesce(r.input_tokens, 0) + coalesce(r.output_tokens, 0)), 0)
        else coalesce(sum(coalesce(r.cost_micros, r.reserved_micros)), 0) end
    from days d join app.ai_requests r on r.created_at >= d.since and r.created_at < d.until
      cross join (values ('ai_requests'), ('ai_tokens'), ('ai_cost_micros')) as x (metric) group by r.tenant_id, d.day, x.metric
  ), saved as (
    insert into app.usage_records (tenant_id, metric, day, quantity)
    select tenant_id, metric, day, quantity from readings order by tenant_id, metric, day
    on conflict (tenant_id, metric, day) do update set quantity = excluded.quantity, recorded_at = now()
    returning 1)
  select ((select count(*) from saved) + 0 * (select count(*) from ai))::integer
$$;

-- Counted when it happens, because a file can be deleted afterwards.
create function app.count_file_read() returns trigger
language plpgsql security definer set search_path = ''
as $$
begin
  insert into app.usage_records (tenant_id, metric, day, quantity)
  select new.tenant_id, m, (now() at time zone 'UTC')::date, 1
  from unnest(case when new.text_status = 'failed' then array['files_failed', 'files_read'] else array['files_read'] end) m
  on conflict (tenant_id, metric, day) do update set quantity = app.usage_records.quantity + 1, recorded_at = now();
  return null;
end $$;
create trigger documents_count_read after update of text_status on app.documents for each row
  when (old.text_status = 'pending' and new.text_status <> 'pending') execute function app.count_file_read();

-- Each API process adds up its requests and hands them in every few seconds. Returns who is over the limit of the plan.
create function app.count_api_requests(p_counts jsonb) returns table (tenant_id uuid)
language sql security definer set search_path = ''
as $$
  with counted as (
    insert into app.usage_records as u (tenant_id, metric, day, quantity)
    select t.id, 'api_requests', (now() at time zone 'UTC')::date, c.value::bigint
    from jsonb_each_text(p_counts) c join app.tenants t on t.id = c.key::uuid where c.value::bigint >= 0 order by t.id
    on conflict (tenant_id, metric, day) do update set quantity = u.quantity + excluded.quantity, recorded_at = now()
    returning u.tenant_id, u.quantity)
  select c.tenant_id from counted c join app.subscriptions s on s.tenant_id = c.tenant_id join app.plans p on p.code = s.plan_code
  where c.quantity >= p.max_api_requests_per_day
$$;

-- Support ------------------------------------------------------------------------------------------------------------------

create table app.support_cases (
  tenant_id uuid primary key references app.tenants (id),
  status text not null check (status in ('none', 'open', 'waiting', 'resolved')),
  -- For administrators only. The company doesn't see it.
  note text not null default '' check (char_length(note) <= 2000),
  updated_by text not null,
  updated_at timestamptz not null default now()
);

-- Administrators see no company content. A company can let one of them see why work failed, for a while.
create table app.support_access (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references app.tenants (id),
  staff_id uuid not null references app.users (id),
  staff_label text not null,
  reason text not null check (char_length(btrim(reason)) between 5 and 500),
  status text not null default 'requested' check (status in ('requested', 'approved', 'declined', 'ended')),
  decided_by uuid references app.users (id),
  decided_at timestamptz,
  expires_at timestamptz,
  created_at timestamptz not null default now(),
  check ((status = 'approved') <= (expires_at is not null and decided_by is not null))
);
create unique index support_access_one_idx on app.support_access (tenant_id, staff_id) where status in ('requested', 'approved');
create index support_access_company_idx on app.support_access (tenant_id, created_at desc);

create function app.platform_request_support(p_tenant uuid, p_reason text) returns void
language plpgsql security definer set search_path = ''
as $$
declare v_label text; v_name text;
begin
  perform app.require_staff();
  select coalesce(nullif(full_name, ''), email) into v_label from app.users where id = app.current_user_id();
  update app.support_access set status = 'ended' where tenant_id = p_tenant and staff_id = app.current_user_id()
    and (status = 'requested' or status = 'approved' and expires_at <= now());
  insert into app.support_access (tenant_id, staff_id, staff_label, reason) values (p_tenant, app.current_user_id(), v_label, p_reason);
  select name into v_name from app.tenants where id = p_tenant;
  perform app.billing_log(p_tenant, 'support.requested', 'workspace', p_tenant::text, v_name,
    jsonb_build_object('administrator', v_label, 'reason', p_reason));
  perform app.tell_billing(p_tenant, 'support', 'Imboni support asks to see failed work');
end $$;

create function app.platform_end_support(p_tenant uuid) returns void
language plpgsql security definer set search_path = ''
as $$
begin
  perform app.require_staff();
  update app.support_access set status = 'ended' where tenant_id = p_tenant and staff_id = app.current_user_id()
    and status in ('requested', 'approved');
end $$;

-- The only company content an administrator can reach. Each look is recorded for the company and for the platform.
create function app.platform_support_failures(p_tenant uuid)
returns table (kind text, title text, problem text, failed_at timestamptz)
language plpgsql security definer set search_path = ''
as $$
declare a app.support_access; v_name text;
begin
  perform app.require_staff();
  select * into a from app.support_access x where x.tenant_id = p_tenant and x.staff_id = app.current_user_id()
    and x.status = 'approved' and x.expires_at > now();
  if a.id is null then raise exception 'No access' using errcode = 'IM013'; end if;
  select name into v_name from app.tenants where id = p_tenant;
  perform app.billing_log(p_tenant, 'support.viewed', 'workspace', p_tenant::text, v_name, jsonb_build_object('administrator', a.staff_label));
  insert into app.platform_audit_log (actor_id, actor_label, action, target_type, target_id, target_label, details)
  values (a.staff_id, a.staff_label, 'support.viewed', 'company', p_tenant::text, v_name, jsonb_build_object('reason', a.reason));
  return query
    select * from (
      select 'ai_work', t.title, coalesce(e.error_message, e.error_code, ''), e.finished_at
      from app.executions e join app.tasks t on t.id = e.task_id where e.tenant_id = p_tenant and e.status = 'failed'
      union all
      select 'workflow', w.name, r.message, r.finished_at
      from app.workflow_runs r join app.workflows w on w.id = r.workflow_id where r.tenant_id = p_tenant and r.status = 'failed'
    ) f (kind, title, problem, failed_at) order by f.failed_at desc limit 50;
end $$;

-- How the platform is doing, in numbers only ----------------------------------------------------------------------------------

create function app.platform_queues() returns table (name text, waiting bigint, oldest timestamptz)
language plpgsql stable security definer set search_path = ''
as $$
begin
  perform app.require_staff();
  -- Paused work waits on purpose, so it isn't late.
  return query
    select 'ai_work', count(*), min(e.available_at) from app.executions e join app.tenants t on t.id = e.tenant_id and t.status = 'active'
      join app.ai_policies p on p.tenant_id = e.tenant_id and not p.paused
      where e.status = 'queued' and e.available_at <= now() and not (select s.ai_paused from app.platform_settings s)
    union all
    select 'files', count(*), null::timestamptz from app.documents d where d.text_status = 'pending'
    union all
    select 'workflows', count(*), min(r.check_at) from app.workflow_runs r join app.tenants t on t.id = r.tenant_id and t.status = 'active'
      where r.check_at <= now();
end $$;

create function app.platform_integration_failures(p_days integer) returns table (connector text, failures bigint, companies bigint)
language plpgsql stable security definer set search_path = ''
as $$
begin
  perform app.require_staff();
  return query
    select c.connector, count(*), count(distinct e.tenant_id) from app.integration_events e
      join app.integration_connections c on c.id = e.connection_id
    where not e.succeeded and e.created_at > now() - make_interval(days => p_days) group by 1 order by 2 desc, 1;
end $$;

create index executions_created_idx on app.executions (created_at);
create index ai_requests_created_idx on app.ai_requests (created_at);
create index workflow_runs_created_idx on app.workflow_runs (created_at);
create index integration_events_failed_idx on app.integration_events (created_at) where not succeeded;

-- Security --------------------------------------------------------------------------------------------------------------------

do $$
declare t text;
begin
  foreach t in array array['billing_settings', 'subscription_events', 'billing_profiles', 'billing_tax', 'invoices',
    'payment_events', 'payment_pages', 'revenue_days', 'ai_usage_days', 'support_cases', 'support_access'] loop
    execute format('alter table app.%I enable row level security', t);
    execute format('alter table app.%I force row level security', t);
    execute format('grant select on app.%I to imboni_platform', t);
    execute format('create policy %I on app.%I for all to imboni_platform using (app.is_platform_staff())'
      ' with check (app.is_platform_staff())', t || '_platform', t);
  end loop;
  foreach t in array array['subscription_events', 'billing_profiles', 'invoices', 'support_access', 'payment_pages'] loop
    execute format('grant select on app.%I to imboni_api', t);
    execute format('create policy %I on app.%I for all to imboni_api using (tenant_id = app.current_tenant_id())'
      ' with check (tenant_id = app.current_tenant_id())', t || '_tenant', t);
  end loop;
end $$;
create trigger billing_settings_touch before update on app.billing_settings for each row execute function app.touch_updated_at();
create trigger billing_profiles_touch before update on app.billing_profiles for each row execute function app.touch_updated_at();

grant insert, update (name, address, vat_id, email) on app.billing_profiles to imboni_api;
grant insert, update (url, reference, expires_at) on app.payment_pages to imboni_api;
grant update (status, decided_by, decided_at, expires_at) on app.support_access to imboni_api;
grant update (seller_name, seller_number, seller_vat_id, seller_address, seller_email, bank_details, tax_percent, payment_days,
  grace_days, suspend_automatically) on app.billing_settings to imboni_platform;
grant insert, update (percent, note), delete on app.billing_tax to imboni_platform;
grant insert, update (status, note, updated_by, updated_at) on app.support_cases to imboni_platform;
revoke update (status) on app.tenants from imboni_platform;
revoke update (plan_code, status, trial_ends_at) on app.subscriptions from imboni_platform;
grant update (description, price_month_cents, price_year_cents, currency, is_public, max_integrations, max_files_per_month,
  max_api_requests_per_day) on app.plans to imboni_platform;

revoke all on function app.is_billing_currency(text), app.keep_invoice(), app.tell_billing(uuid, text, text),
  app.billing_log(uuid, text, text, text, text, jsonb), app.note_subscription(), app.billing_ready(),
  app.billing_quote(uuid, text, text), app.issue_invoice(uuid, text, text, text, bigint, text, jsonb, bigint, timestamptz, timestamptz),
  app.void_invoice(uuid, text), app.void_orders(uuid, text), app.settle_invoice(uuid, text, text), app.place_order(uuid, text, text),
  app.my_billing_quote(text, text), app.my_billing_order(text, text), app.my_billing_withdraw(uuid), app.my_billing_cancel(boolean),
  app.receive_payment(text, text, uuid, bigint, text, text, boolean), app.require_staff(), app.platform_order(uuid, text, text),
  app.platform_record_payment(uuid, text), app.platform_void_invoice(uuid, text),
  app.platform_set_subscription(uuid, text, text, timestamptz), app.advance_billing(uuid),
  app.worker_companies_to_bill(), app.worker_bill(uuid), app.worker_count_revenue(),
  app.count_file_read(), app.count_api_requests(jsonb), app.platform_request_support(uuid, text), app.platform_support_failures(uuid),
  app.platform_suspend(uuid, boolean), app.platform_end_support(uuid), app.platform_queues(), app.platform_integration_failures(integer)
  from public;
grant execute on function app.billing_ready(), app.my_billing_quote(text, text), app.my_billing_order(text, text),
  app.my_billing_withdraw(uuid), app.my_billing_cancel(boolean), app.receive_payment(text, text, uuid, bigint, text, text, boolean),
  app.count_api_requests(jsonb) to imboni_api;
grant execute on function app.is_billing_currency(text), app.billing_ready(), app.platform_order(uuid, text, text),
  app.platform_record_payment(uuid, text), app.platform_void_invoice(uuid, text),
  app.platform_set_subscription(uuid, text, text, timestamptz), app.platform_suspend(uuid, boolean), app.platform_request_support(uuid, text),
  app.platform_end_support(uuid), app.platform_support_failures(uuid), app.platform_queues(), app.platform_integration_failures(integer) to imboni_platform;
grant execute on function app.worker_companies_to_bill(), app.worker_bill(uuid), app.worker_count_revenue() to imboni_worker;

-- Ask once for each query whether someone is staff, not again for every row. Written as a plain call, the platform's
-- pages get slower with each customer.
do $$
declare p record;
begin
  for p in select tablename, policyname, qual, with_check from pg_policies
    where schemaname = 'app' and concat(qual, with_check) like '%app.is_platform_staff()%'
      and concat(qual, with_check) not ilike '%select app.is_platform_staff()%' loop
    execute format('alter policy %I on app.%I', p.policyname, p.tablename)
      || coalesce(' using (' || replace(p.qual, 'app.is_platform_staff()', '(select app.is_platform_staff())') || ')', '')
      || coalesce(' with check (' || replace(p.with_check, 'app.is_platform_staff()', '(select app.is_platform_staff())') || ')', '');
  end loop;
end $$;
