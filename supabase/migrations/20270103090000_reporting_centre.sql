-- Prompt 15: the CEO's reporting centre. It reads what is there already. Only one thing was never
-- written down: when a project was completed, and so when a recommendation was carried out.

alter table app.projects add column completed_at timestamptz;
comment on column app.projects.completed_at is 'Set by the database when the project is completed, and taken away if it is opened again.';
-- The best that is known about projects from before.
alter table app.projects disable trigger projects_touch;
update app.projects set completed_at = updated_at where status = 'completed';
alter table app.projects enable trigger projects_touch;
alter table app.projects add check ((status = 'completed') = (completed_at is not null));

create function app.note_project_completed() returns trigger
language plpgsql set search_path = ''
as $$
begin
  if new.status <> 'completed' then
    new.completed_at := null;
  elsif tg_op = 'INSERT' or old.status <> 'completed' then
    new.completed_at := now();
  else
    new.completed_at := old.completed_at;
  end if;
  return new;
end $$;
create trigger projects_completed before insert or update on app.projects
  for each row execute function app.note_project_completed();
