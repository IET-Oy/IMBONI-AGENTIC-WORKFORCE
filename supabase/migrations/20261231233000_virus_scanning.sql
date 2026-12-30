-- Virus scanning: what is known about every version of every file.
-- "clean" is only ever written after the scanner said so. Everything stored before is "unchecked", which is true.

alter table app.document_versions
  add column virus_check text not null default 'unchecked' check (virus_check in ('unchecked', 'clean', 'harmful')),
  add column virus_checked_at timestamptz,
  -- What the scanner calls it.
  add column virus_name text check (char_length(virus_name) between 1 and 200),
  add column virus_try_at timestamptz not null default now(),
  add constraint document_versions_virus_check check (
    (virus_check = 'unchecked') = (virus_checked_at is null) and (virus_check = 'harmful') = (virus_name is not null));
create index document_versions_unchecked_idx on app.document_versions (virus_try_at) where virus_check = 'unchecked';

alter table app.notifications
  drop constraint notifications_kind_check,
  add constraint notifications_kind_check check (kind in ('run_succeeded', 'run_failed', 'run_waiting', 'run_needs_person',
    'plan_ready', 'chief_replied', 'chief_question', 'issue_raised', 'report_ready',
    'task_assigned', 'task_commented', 'task_review', 'task_reviewed', 'task_overdue', 'task_escalated',
    'workflow_waiting', 'workflow_failed', 'workflow_message', 'billing', 'support', 'harmful_file')),
  drop constraint notifications_check,
  add constraint notifications_check check (kind in ('billing', 'support', 'harmful_file')
    or num_nonnulls(execution_id, initiative_id, task_id, workflow_run_id) > 0);

-- A file that was stored before there was a scanner. One that couldn't be checked is tried again after ten minutes.
create function app.engine_claim_virus_check() returns table (document_id uuid, number integer, storage_key text)
language sql security definer set search_path = ''
as $$
  update app.document_versions v set virus_try_at = now() + interval '10 minutes'
  where (v.document_id, v.number) = (select x.document_id, x.number from app.document_versions x
    where x.virus_check = 'unchecked' and x.virus_try_at <= now() order by x.virus_try_at limit 1 for update skip locked)
  returning v.document_id, v.number, v.storage_key
$$;

-- p_virus is null for a clean file.
create function app.engine_virus_checked(p_document uuid, p_number integer, p_virus text) returns void
language plpgsql security definer set search_path = ''
as $$
declare v_tenant uuid; v_name text; v_uploader uuid;
begin
  update app.document_versions set virus_check = case when p_virus is null then 'clean' else 'harmful' end,
    virus_checked_at = now(), virus_name = left(p_virus, 200)
  where document_id = p_document and number = p_number and virus_check = 'unchecked'
  returning tenant_id, name, uploaded_by into v_tenant, v_name, v_uploader;
  if not found or p_virus is null then return; end if;

  -- Nobody finds or reads its text any more.
  update app.documents set text_status = 'failed', text_method = null, text_lease_until = null,
    text_error = 'A virus was found in this file.' where id = p_document and version = p_number;
  if found then
    delete from app.document_chunks where document_id = p_document;
  end if;
  insert into app.audit_log (tenant_id, actor_type, actor_label, action, target_type, target_id, target_label, details)
  values (v_tenant, 'system', 'Imboni', 'document.virus_found', 'document', p_document::text, v_name,
    jsonb_build_object('version', p_number, 'virus', left(p_virus, 200)));
  -- Whoever uploaded it, and those who look after all documents.
  insert into app.notifications (tenant_id, user_id, kind, title)
  select distinct v_tenant, m.user_id, 'harmful_file', left('A virus was found in ' || v_name || '. Nobody can open it any more.', 300)
  from app.memberships m join app.roles r on r.id = m.role_id
    left join app.role_permissions p on p.role_id = r.id and p.permission_code = 'documents.manage'
  where m.tenant_id = v_tenant and m.status = 'active' and (m.user_id = v_uploader or r.key = 'owner'
    -- Someone who manages one department only isn't told about the files of another.
    or p.role_id is not null and not r.department_scoped);
end $$;

-- As before, but the text of a harmful file is never read.
create or replace function app.engine_claim_document()
returns table (document_id uuid, tenant_id uuid, name text, version integer, storage_key text, ocr_languages text[])
language sql security definer set search_path = ''
as $$
  -- Three tries, then a person can see that it didn't work.
  update app.documents set text_status = 'failed', text_error = 'Reading this file stopped three times.'
  where text_status = 'pending' and text_attempts >= 3 and text_lease_until < now();
  update app.documents d set text_lease_until = now() + interval '10 minutes', text_attempts = d.text_attempts + 1
  from app.document_versions v, app.knowledge_settings s
  where v.document_id = d.id and v.number = d.version and s.tenant_id = d.tenant_id and d.id = (
    select x.id from app.documents x join app.document_versions c on c.document_id = x.id and c.number = x.version
    where x.text_status = 'pending' and x.text_attempts < 3 and coalesce(x.text_lease_until, '-infinity') < now()
      and c.virus_check <> 'harmful'
    order by x.created_at limit 1 for update of x skip locked)
  returning d.id, d.tenant_id, v.name, d.version, v.storage_key, s.ocr_languages
$$;

-- How many files are stored that no scanner has seen. Says nothing about whose.
create function app.platform_unchecked_files() returns bigint
language plpgsql stable security definer set search_path = ''
as $$
begin
  perform app.require_staff();
  return (select count(*) from app.document_versions where virus_check = 'unchecked');
end $$;

revoke all on function app.engine_claim_virus_check(), app.engine_virus_checked(uuid, integer, text),
  app.platform_unchecked_files() from public;
grant execute on function app.engine_claim_virus_check(), app.engine_virus_checked(uuid, integer, text) to imboni_worker;
grant execute on function app.platform_unchecked_files() to imboni_platform;
