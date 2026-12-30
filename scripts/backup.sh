#!/usr/bin/env bash
# Makes one encrypted backup: the whole database and every stored file.
#
#   BACKUP_DATABASE_URL=… SUPABASE_URL=… SUPABASE_SECRET_KEY=… BACKUP_PASSPHRASE=… \
#     scripts/backup.sh <folder>
#
# BACKUP_DATABASE_URL is the owner's connection (Supabase: Connect > Session pooler). Keep all four
# values in a secret store. Keep the passphrase apart from the backups: without it, nobody can read
# them. IMBONI_ENCRYPTION_KEY isn't in a backup either. Without it, saved provider keys and
# connections to outside services can't be opened again.
# Needs pg_dump of the database's version or newer (17), uv and openssl.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
folder="${1:?Name the folder for the backup}"
: "${BACKUP_DATABASE_URL:?}" "${SUPABASE_URL:?}" "${SUPABASE_SECRET_KEY:?}" "${BACKUP_PASSPHRASE:?}"
umask 077
mkdir -p "$folder"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

# Set PG_DUMP to use another program, for example one in a container.
read -ra dump <<<"${PG_DUMP:-pg_dump}"
# The files' records come from the same moment as the database, so files are copied after it. A file
# that is deleted in between is reported, not hidden.
"${dump[@]}" --format=custom --no-owner --schema=app --schema=auth --schema=storage \
  --schema=supabase_migrations "$BACKUP_DATABASE_URL" >"$work/database.dump"
(cd "$here/services/backend" && uv run --frozen --no-dev python "$here/scripts/files.py" save "$work/files")
(cd "$work" && find . -type f ! -name checksums -print0 | sort -z | xargs -0 sha256sum >checksums)

out="$folder/imboni-$stamp.backup"
tar -C "$work" -cz . | openssl enc -aes-256-cbc -pbkdf2 -iter 600000 -salt \
  -pass env:BACKUP_PASSPHRASE -out "$out.part"
mv "$out.part" "$out"
echo "$out"
