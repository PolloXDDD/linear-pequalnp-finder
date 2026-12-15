#!/usr/bin/env bash
set -euo pipefail

# Keep trusted source in the checkout and only data in the progress worktree.
branch=levin-progress
progress="$RUNNER_TEMP/$branch"
if git ls-remote --exit-code --heads origin "refs/heads/$branch" > /dev/null; then
  git fetch --depth=1 origin "refs/heads/$branch"
  git worktree add --detach "$progress" FETCH_HEAD
  test "$(cat "$progress/FORMAT")" = sat-search-v1
else
  # git ls-remote returns 2 for a missing ref. Network/permission errors must fail.
  status=$?
  if [[ $status != 2 ]]; then exit "$status"; fi
  git worktree add --orphan -b empty-progress "$progress"
  echo sat-search-v1 > "$progress/FORMAT"
fi

# A change to candidate semantics, kernel version, or executable code starts a
# separate sequence; reverting to an older version resumes its own sequence.
version=$(bash .github/scripts/fingerprint.sh)
run="$progress/runs/$version"
live="$RUNNER_TEMP/sat-search-live"
mkdir -p "$run" "$live"
for f in cursor.json explore.json found.json; do
  if [[ -f "$run/$f" ]]; then cp "$run/$f" "$live/$f"; fi
done
if [[ -d "$run/cursor.parts" ]]; then
  (cd "$run/cursor.parts" && sha256sum --strict -c SHA256SUMS >&2 && cat part-* | gzip -dc) > "$live/cursor.json"
elif [[ -f "$run/cursor.json.gz" ]]; then
  gzip -dc -- "$run/cursor.json.gz" > "$live/cursor.json"
fi
git -C "$progress" config user.name 'github-actions[bot]'
git -C "$progress" config user.email '41898282+github-actions[bot]@users.noreply.github.com'

# Both workers replace their JSON atomically. Snapshot their independent cursors
# in the progress worktree while the certificate checker continues uninterrupted.
publish() {
  for f in explore.json found.json; do
    if [[ -f "$live/$f" ]]; then cp "$live/$f" "$run/$f"; fi
  done
  if [[ -f "$live/cursor.json" ]]; then
    local staging
    staging=$(mktemp -d "$RUNNER_TEMP/cursor-parts.XXXXXXXX")
    gzip -n -c -- "$live/cursor.json" | split -b 25000000 -d -a 8 - "$staging/part-"
    (cd "$staging" && sha256sum part-* > SHA256SUMS)
    rm -rf -- "$run/cursor.parts"
    mv "$staging" "$run/cursor.parts"
    rm -f -- "$run/cursor.json" "$run/cursor.json.gz"
  fi
  git -C "$progress" add -- FORMAT "runs/$version"
  if git -C "$progress" diff --cached --quiet; then return 0; fi
  git -C "$progress" commit -m "Avance de $GITHUB_RUN_ID en $GITHUB_SHA"
  for attempt in 1 2 3; do
    if git -C "$progress" push origin "HEAD:refs/heads/$branch"; then return 0; fi
    if [[ $attempt != 3 ]]; then sleep "$((attempt * 2))"; fi
  done
  return 1
}

start=0
if [[ -f "$live/explore.json" ]]; then
  start=$(jq -er '.next | strings | select(test("^(0|[1-9][0-9]*)$"))' "$live/explore.json")
fi
initial_start=$start
# Amortize the process launch and JSON validation over a native batch.
count=33554432
interval=${CHECKPOINT_SECONDS:-300}
now=$(date +%s)
remaining=$((SEARCH_DEADLINE - now))
if ((remaining <= 0 || interval <= 0)); then
  echo 'Se necesita tiempo disponible para iniciar la búsqueda.' >&2
  exit 1
fi
next_save=$((now + (interval < 60 ? interval : 60)))
next_report=$next_save
export PYTHONINTMAXSTRDIGITS=0
python3 search.py --native --state-dir "$live" --seconds "$remaining" &
search_pid=$!
trap 'kill "$search_pid" 2>/dev/null || true' EXIT

while [[ ! -f "$live/found.json" ]] && kill -0 "$search_pid" 2>/dev/null && (( $(date +%s) < SEARCH_DEADLINE )); do
  .lake/build/bin/explore-cpp "$start" "$count" > "$live/explore.tmp"
  # Keep ordinals as decimal strings, including values beyond machine integers.
  start=$(python3 - "$live/explore.tmp" "$start" "$count" <<'PY'
import json, sys
with open(sys.argv[1]) as f:
    following = json.load(f)["next"]
if following != str(int(sys.argv[2]) + int(sys.argv[3])):
    sys.exit("El explorador devolvió un cursor inesperado")
print(following)
PY
  )
  mv "$live/explore.tmp" "$live/explore.json"
  now=$(date +%s)
  if ((now >= next_save)); then
    publish
    if ((now >= next_report)); then
      # Dispatch only the reporter. The independent six-hour search uses cron.
      if gh workflow run progreso.yml --repo "$GITHUB_REPOSITORY" --ref main; then
        next_report=$((now + 1800))
      else
        echo '::warning::Se reintentará la actualización de main en el siguiente guardado.'
      fi
    fi
    next_save=$((now + interval))
  fi
done

# A worker error must make the job fail. A successful early exit is expected
# when the Lean checker verifies a certificate.
wait "$search_pid"
trap - EXIT
publish
snapshot=$(git -C "$progress" rev-parse HEAD)
{
  printf 'Exploración desde el ordinal %s hasta %s (excluido).\n\n' "$initial_start" "$start"
  printf '[Ver cursores y resultados](%s/%s/tree/%s/runs/%s)\n' "$GITHUB_SERVER_URL" "$GITHUB_REPOSITORY" "$snapshot" "$version"
  if [[ -f "$run/found.json" ]]; then
    printf '\nEl verificador aceptó un certificado. [Abrir certificado](%s/%s/blob/%s/runs/%s/found.json)\n' "$GITHUB_SERVER_URL" "$GITHUB_REPOSITORY" "$snapshot" "$version"
  fi
} >> "$GITHUB_STEP_SUMMARY"
