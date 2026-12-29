#!/usr/bin/env bash
# Writes local settings from the running Supabase stack and enables the restricted
# database roles. For local use and CI only; the password below is not a secret.
set -euo pipefail
cd "$(dirname "$0")/.."

eval "$(pnpm --silent supabase status -o env 2>/dev/null | grep -E '^(API_URL|DB_URL|PUBLISHABLE_KEY|SECRET_KEY)=')"
case "$DB_URL" in
  *@127.0.0.1:*|*@localhost:*) ;;
  *) echo "Refusing to run against a database that is not local" >&2; exit 1 ;;
esac

password=local-only-password
for role in imboni_api imboni_platform imboni_worker; do
  docker exec supabase_db_imboni-workforce \
    psql -q -U postgres -c "alter role $role password '$password'"
done

# Provider keys of your own, if you added any, survive this script.
kept=$(grep -E '^IMBONI_(ANTHROPIC|OPENAI|GOOGLE)_API_KEY=.' services/backend/.env 2>/dev/null || true)
cat > services/backend/.env <<ENV
DATABASE_URL=${DB_URL/postgres:postgres@/imboni_api:$password@}
SUPABASE_URL=$API_URL
WEB_ORIGIN=http://127.0.0.1:3000
SUPABASE_SECRET_KEY=$SECRET_KEY
PLATFORM_DATABASE_URL=${DB_URL/postgres:postgres@/imboni_platform:$password@}
ADMIN_ORIGIN=http://127.0.0.1:3100
WORKER_DATABASE_URL=${DB_URL/postgres:postgres@/imboni_worker:$password@}
IMBONI_ENCRYPTION_KEY=aW1ib25pLWxvY2FsLW9ubHktbm90LWEtc2VjcmV0ISE=
$kept
ENV
cat > services/backend/.env.test <<ENV
SUPABASE_URL=$API_URL
ADMIN_DATABASE_URL=$DB_URL
SUPABASE_PUBLISHABLE_KEY=$PUBLISHABLE_KEY
SUPABASE_SECRET_KEY=$SECRET_KEY
ENV
cat > apps/web/.env.local <<ENV
NEXT_PUBLIC_SUPABASE_URL=$API_URL
NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=$PUBLISHABLE_KEY
NEXT_PUBLIC_API_URL=http://127.0.0.1:8000
ENV
cat > apps/admin/.env.local <<ENV
NEXT_PUBLIC_SUPABASE_URL=$API_URL
NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=$PUBLISHABLE_KEY
NEXT_PUBLIC_API_URL=http://127.0.0.1:8100
NEXT_PUBLIC_SESSION_COOKIE=imboni-platform
ENV
echo "Local settings written."
