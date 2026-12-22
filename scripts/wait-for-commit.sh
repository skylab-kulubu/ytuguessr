#!/usr/bin/env bash
# Waits until URL (GET /api/game/stats) answers from the database and with this commit in X-Commit.
# A version from before the header, or another commit, still answers 200: that is not a success, keep waiting.
#   scripts/wait-for-commit.sh URL COMMIT      (ATTEMPTS and DELAY in seconds: 40 times 6 by default)
set -euo pipefail

url=$1
commit=$2
[ -n "$commit" ] || { echo "no commit given"; exit 1; }
headers=$(mktemp)
body=$(mktemp)
trap 'rm -f "$headers" "$body"' EXIT

seen='no answer'
for ((i = 1; i <= ${ATTEMPTS:-40}; i++)); do
  [ "$i" = 1 ] || sleep "${DELAY:-6}"
  if status=$(curl -s -o "$body" -D "$headers" -w '%{http_code}' --max-time 5 "$url"); then
    served=$(tr -d '\r' < "$headers" | awk 'tolower($1) == "x-commit:" { print $2 }')
    seen="$status from ${served:-a version that does not tell its commit}"
    if [ "$status" = 200 ] && [ "$served" = "$commit" ] && grep -q '"total_locations"' "$body"; then
      echo "$url serves $commit"
      exit 0
    fi
  else
    seen='no answer'
  fi
done
echo "::error::$url does not serve $commit (last: $seen)"
exit 1
