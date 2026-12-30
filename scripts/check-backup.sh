#!/usr/bin/env bash
# Proves that a backup can be restored: puts it into an empty database of its own on the local
# Supabase and compares it. Nothing that exists is changed, and the copy is deleted at the end.
#
#   BACKUP_PASSPHRASE=… scripts/check-backup.sh <backup file>
#
# Needs `pnpm supabase start`. The copy holds everyone's data while this runs, so use a computer
# that may hold it.
set -euo pipefail
file="${1:?Name the backup file}"
: "${BACKUP_PASSPHRASE:?}"
container=supabase_db_imboni-workforce
copy="imboni_restore_check"
umask 077
work="$(mktemp -d)"
sql() { docker exec -i "$container" psql -v ON_ERROR_STOP=1 -qAt -U supabase_admin "$@"; }
cleanup() {
  sql -d postgres -c "drop database if exists $copy with (force)" || true
  rm -rf "$work"
}
trap cleanup EXIT
started=$SECONDS

openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -pass env:BACKUP_PASSPHRASE -in "$file" | tar -C "$work" -xz
(cd "$work" && sha256sum --quiet -c checksums)
echo "The backup opens and every checksum is right."

sql -d postgres -c "drop database if exists $copy with (force)" -c "create database $copy"
# What a new Supabase project already has.
sql -d "$copy" -c "create schema extensions; create extension vector schema extensions;
  create extension pgcrypto schema extensions; create extension \"uuid-ossp\" schema extensions;
  alter database $copy set search_path = public, extensions"
docker exec -i "$container" pg_restore -U supabase_admin -d "$copy" --no-owner --exit-on-error <"$work/database.dump"
echo "The database was restored in $((SECONDS - started)) seconds."

# 1. The rules that keep companies apart came back too.
open=$(sql -d "$copy" -c "select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace
  where n.nspname = 'app' and c.relkind = 'r' and not (c.relrowsecurity and c.relforcerowsecurity)")
policies=$(sql -d "$copy" -c "select count(*) from pg_policies where schemaname = 'app'")
[ "$open" = 0 ] && [ "$policies" -gt 0 ] || { echo "FAILED: $open tables without protection" >&2; exit 1; }
echo "All tables are protected, by $policies policies."

# 2. Every stored version of a document has its file, with the content that was recorded.
sql -d "$copy" -c "select encode(sha256, 'hex') || '  files/documents/' || storage_key from app.document_versions" >"$work/expected"
if [ -s "$work/expected" ]; then (cd "$work" && sha256sum --quiet -c expected); fi
echo "$(wc -l <"$work/expected") files match their records."

# 3. The audit log is unbroken: every seal is worked out again from its entry and the seal before it.
broken=$(sql -d "$copy" -c "with chain as (
    select s.*, lag(s.hash) over w as before, lag(s.position, 1, 0::bigint) over w as before_position
    from app.audit_seals s window w as (partition by s.tenant_id order by s.position))
  select (select count(*) from chain c left join app.audit_log l on l.id = c.entry_id and l.tenant_id = c.tenant_id
      where l.id is null or c.position <> c.before_position + 1 or c.hash is distinct from app.audit_hash(c.before, l))
    + (select count(*) from app.audit_log l where not exists (select from app.audit_seals s where s.entry_id = l.id))")
[ "$broken" = 0 ] || { echo "FAILED: $broken audit entries don't match their seal" >&2; exit 1; }
echo "Every audit entry matches its seal."
sql -d "$copy" -c "select 'Companies: ' || (select count(*) from app.tenants) || ', people: ' || (select count(*) from app.users)
  || ', sign-ins: ' || (select count(*) from auth.users) || ', newest audit entry: ' || (select max(created_at) from app.audit_log)"
echo "PASSED in $((SECONDS - started)) seconds."
