#!/usr/bin/env bash
# Puts a backup into a NEW Supabase project after a disaster. Never into one that is in use: it
# stops if the project holds any company or person.
#
#   RESTORE_DATABASE_URL=… SUPABASE_URL=… SUPABASE_SECRET_KEY=… BACKUP_PASSPHRASE=… \
#     scripts/restore.sh <backup file>
#
# First apply the migrations of the version that made the backup (supabase db push).
# RESTORE_DATABASE_URL is the new project's owner connection (Connect > Session pooler).
# Everyone has to sign in again. Passwords and authenticator apps stay as they were.
# Needs psql and pg_restore 17 or newer, uv and openssl. The steps around it: docs/operations.md
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
file="$(realpath "${1:?Name the backup file}")"
: "${RESTORE_DATABASE_URL:?}" "${SUPABASE_URL:?}" "${SUPABASE_SECRET_KEY:?}" "${BACKUP_PASSPHRASE:?}"
read -ra psql <<<"${PSQL:-psql}"
read -ra pg_restore <<<"${PG_RESTORE:-pg_restore}"
sql() { "${psql[@]}" "$RESTORE_DATABASE_URL" -v ON_ERROR_STOP=1 -qAt "$@"; }
umask 077
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
started=$SECONDS

used=$(sql -c "select (select count(*) from app.tenants) + (select count(*) from auth.users)")
[ "$used" = 0 ] || { echo "Stopped: this project is in use. Restore into a new one." >&2; exit 1; }

openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -pass env:BACKUP_PASSPHRASE -in "$file" | tar -C "$work" -xz
(cd "$work" && sha256sum --quiet -c checksums)

# A backup fits only the tables that it was made from.
saved=$("${pg_restore[@]}" --data-only --schema=supabase_migrations --table=schema_migrations -f - <"$work/database.dump" |
  sed -n '/^COPY/,/^\\\./p' | grep -oE '^[0-9]{14}' | sort | paste -sd, -)
here_now=$(sql -c "select string_agg(version, ',' order by version) from supabase_migrations.schema_migrations")
[ "$saved" = "$here_now" ] || {
  echo "Stopped: the backup and this project have different migrations." >&2
  echo "Backup:  $saved" >&2
  echo "Project: $here_now" >&2
  exit 1
}

# One transaction: all or nothing. Triggers rest, so nothing is sent, started or sealed again.
{
  echo "begin; set local session_replication_role = replica;"
  echo "do \$\$ declare t record; begin for t in select tablename from pg_tables where schemaname = 'app' loop
    execute format('truncate app.%I cascade', t.tablename); end loop; end \$\$;"
  "${pg_restore[@]}" --data-only --no-owner --schema=auth --table=users --table=identities --table=mfa_factors -f - <"$work/database.dump"
  "${pg_restore[@]}" --data-only --no-owner --schema=app -f - <"$work/database.dump"
  echo "commit;"
} >"$work/data.sql"
sql <"$work/data.sql" >/dev/null
echo "The records are back after $((SECONDS - started)) seconds."

if [ -d "$work/files" ]; then
  (cd "$here/services/backend" && uv run --frozen --no-dev python "$here/scripts/files.py" load "$work/files")
fi
missing=$(sql -c "select count(*) from app.document_versions v where not exists (
  select from storage.objects o where o.bucket_id = 'documents' and o.name = v.storage_key)")
[ "$missing" = 0 ] || echo "Warning: $missing versions of documents have no file" >&2
sql -c "select 'Companies: ' || (select count(*) from app.tenants) || ', people: ' || (select count(*) from auth.users)
  || ', newest audit entry: ' || coalesce((select max(created_at) from app.audit_log)::text, 'none')"
echo "Restored in $((SECONDS - started)) seconds. Next: new database passwords, then the settings of the services."
