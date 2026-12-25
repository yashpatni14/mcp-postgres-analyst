#!/usr/bin/env bash
set -euo pipefail

: "${MUSIC_OWNER_PASSWORD:?MUSIC_OWNER_PASSWORD is required}"
: "${MUSIC_READER_PASSWORD:?MUSIC_READER_PASSWORD is required}"

# Load passwords from the process environment inside psql instead of passing
# secrets as command-line arguments, which may be visible in process listings.
psql \
  --set=ON_ERROR_STOP=1 \
  --set=db_name="$POSTGRES_DB" \
  --username "$POSTGRES_USER" \
  --dbname "$POSTGRES_DB" \
  --file=/project-sql/001_roles.sql
