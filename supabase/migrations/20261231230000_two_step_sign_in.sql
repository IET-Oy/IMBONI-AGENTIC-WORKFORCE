-- Two-step sign-in for everyone: people turn it on themselves, and a company can ask everyone for it.
-- The app that shows the codes is kept by Supabase Auth, which also checks the codes.

alter table app.tenants add column require_two_step boolean not null default false;
grant update (require_two_step) on app.tenants to imboni_api;

-- Whoever has turned it on is asked for a code, whichever company they open.
create function app.has_second_step() returns boolean
language sql stable security definer set search_path = ''
as $$
  select exists (select from auth.mfa_factors f where f.user_id = app.current_user_id() and f.status = 'verified')
$$;

create function app.platform_has_second_step(p_user uuid) returns boolean
language plpgsql stable security definer set search_path = ''
as $$
begin
  perform app.require_staff();
  return exists (select from auth.mfa_factors f where f.user_id = p_user and f.status = 'verified');
end $$;

-- For someone who has lost their phone. It also ends every sign-in of theirs, so only the password opens the account again.
create function app.platform_remove_second_step(p_user uuid) returns void
language plpgsql security definer set search_path = ''
as $$
begin
  perform app.require_staff();
  if p_user = app.current_user_id() then
    raise exception 'Not your own' using errcode = 'insufficient_privilege';
  end if;
  delete from auth.mfa_factors where user_id = p_user;
  delete from auth.sessions where user_id = p_user;
end $$;

revoke all on function app.has_second_step(), app.platform_has_second_step(uuid), app.platform_remove_second_step(uuid) from public;
grant execute on function app.has_second_step() to imboni_api;
grant execute on function app.platform_has_second_step(uuid), app.platform_remove_second_step(uuid) to imboni_platform;
