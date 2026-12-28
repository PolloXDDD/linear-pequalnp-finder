#!/usr/bin/env bash
set -euo pipefail

# Diagnostics only: stderr keeps command substitutions and state files unchanged.
trace() {
  printf '[runner-diag %s] %s\n' "$EPOCHREALTIME" "$*" >&2 || true
}
resource_sample() {
  trace "RESOURCES (memory in kB, disk in KiB, processes in kB)"
  grep -E '^(MemTotal|MemAvailable|SwapTotal|SwapFree):' /proc/meminfo >&2 || true
  df -Pk "$RUNNER_TEMP" >&2 || true
  ps -eo pid,ppid,stat,rss,etimes,comm --sort=-rss | head -n 11 >&2 || true
  if [[ -r /sys/fs/cgroup/memory.events ]]; then
    cat /sys/fs/cgroup/memory.events >&2 || true
  fi
  if [[ -r /sys/fs/cgroup/memory.current ]]; then
    printf 'cgroup memory.current: ' >&2 || true
    cat /sys/fs/cgroup/memory.current >&2 || true
  fi
}
# No environment dump, command tracing, or arguments containing credentials.
# A heartbeat also runs while a foreground command is blocked.
heartbeat() {
  local sleep_pid=
  trap 'if [[ -n "$sleep_pid" ]]; then kill "$sleep_pid" 2>/dev/null || true; fi; exit 0' TERM INT
  while :; do
    sleep 15 &
    sleep_pid=$!
    wait "$sleep_pid" || return 0
    sleep_pid=
    resource_sample
  done
}
heartbeat &
heartbeat_pid=$!
trap 'rc=$?; trace "EXIT status=$rc"; kill "$heartbeat_pid" 2>/dev/null || true; wait "$heartbeat_pid" 2>/dev/null || true' EXIT
trap 'trace "ERROR line=$LINENO status=$?"' ERR
trace "BEGIN batch.sh run=${GITHUB_RUN_ID:-unknown} attempt=${GITHUB_RUN_ATTEMPT:-unknown}"
resource_sample

# Keep trusted source in the checkout and only data in the progress worktree.
branch=levin-progress
progress="$RUNNER_TEMP/$branch"
trace "BEGIN check progress branch"
if git ls-remote --exit-code --heads origin "refs/heads/$branch" > /dev/null; then
  trace "END check progress branch: exists"
  trace "BEGIN fetch progress branch"
  git fetch --depth=1 origin "refs/heads/$branch"
  trace "END fetch progress branch"
  trace "BEGIN create detached worktree"
  git worktree add --detach "$progress" FETCH_HEAD
  trace "END create detached worktree"
  trace "BEGIN validate FORMAT"
  test "$(cat "$progress/FORMAT")" = sat-search-v1
  trace "END validate FORMAT"
else
  # git ls-remote returns 2 for a missing ref. Network/permission errors must fail.
  status=$?
  trace "END check progress branch: exit=$status"
  if [[ $status != 2 ]]; then exit "$status"; fi
  trace "BEGIN create orphan worktree"
  git worktree add --orphan -b empty-progress "$progress"
  trace "END create orphan worktree"
  trace "BEGIN write FORMAT"
  echo sat-search-v1 > "$progress/FORMAT"
  trace "END write FORMAT"
fi

# A change to candidate semantics, kernel version, or executable code starts a
# separate sequence; reverting to an older version resumes its own sequence.
trace "BEGIN fingerprint"
version=$(bash .github/scripts/fingerprint.sh)
trace "END fingerprint version=$version"
run="$progress/runs/$version"
live="$RUNNER_TEMP/sat-search-live"
trace "BEGIN create run and live directories"
mkdir -p "$run" "$live"
trace "END create run and live directories"
for f in cursor.json explore.json found.json; do
  if [[ -f "$run/$f" ]]; then
    trace "BEGIN restore $f"
    cp "$run/$f" "$live/$f"
    trace "END restore $f"
  else
    trace "SKIP restore $f (absent)"
  fi
done
if [[ -d "$run/cursor.parts" ]]; then
  trace "BEGIN restore split cursor: verify checksums and decompress"
  (cd "$run/cursor.parts" && trace "BEGIN verify checksums" && sha256sum --strict -c SHA256SUMS >&2 && trace "END verify checksums; BEGIN concatenate/decompress" && cat part-* | gzip -dc) > "$live/cursor.json"
  trace "END concatenate/decompress"
elif [[ -f "$run/cursor.json.gz" ]]; then
  trace "BEGIN decompress legacy cursor"
  gzip -dc -- "$run/cursor.json.gz" > "$live/cursor.json"
  trace "END decompress legacy cursor"
fi
trace "BEGIN configure progress Git identity"
git -C "$progress" config user.name 'github-actions[bot]'
git -C "$progress" config user.email '41898282+github-actions[bot]@users.noreply.github.com'
trace "END configure progress Git identity"

# Both workers replace their JSON atomically. Snapshot their independent cursors
# in the progress worktree while the certificate checker continues uninterrupted.
publish() {
  trace "BEGIN publish checkpoint"
  for f in explore.json found.json; do
    if [[ -f "$live/$f" ]]; then
      trace "BEGIN snapshot $f"
      cp "$live/$f" "$run/$f"
      trace "END snapshot $f"
    fi
  done
  if [[ -f "$live/cursor.json" ]]; then
    local staging
    trace "BEGIN create staging directory"
    staging=$(mktemp -d "$RUNNER_TEMP/cursor-parts.XXXXXXXX")
    trace "END staging directory; BEGIN gzip and split cursor"
    gzip -n -c -- "$live/cursor.json" | split -b 25000000 -d -a 8 - "$staging/part-"
    trace "END gzip and split cursor; BEGIN generate checksums"
    (cd "$staging" && sha256sum part-* > SHA256SUMS)
    trace "END generate checksums; BEGIN replace old cursor parts"
    rm -rf -- "$run/cursor.parts"
    trace "END remove old parts; BEGIN move new parts"
    mv "$staging" "$run/cursor.parts"
    trace "END move new parts; BEGIN remove old cursor formats"
    rm -f -- "$run/cursor.json" "$run/cursor.json.gz"
    trace "END remove old cursor formats"
  fi
  trace "BEGIN git add checkpoint"
  git -C "$progress" add -- FORMAT "runs/$version"
  trace "END git add checkpoint; BEGIN check staged changes"
  if git -C "$progress" diff --cached --quiet; then
    trace "END publish checkpoint (unchanged)"
    return 0
  fi
  trace "END check staged changes; BEGIN git commit checkpoint"
  git -C "$progress" commit -m "Avance de $GITHUB_RUN_ID en $GITHUB_SHA"
  trace "END git commit checkpoint"
  for attempt in 1 2 3; do
    trace "BEGIN push checkpoint attempt=$attempt"
    if git -C "$progress" push origin "HEAD:refs/heads/$branch"; then
      trace "END push checkpoint; END publish checkpoint"
      return 0
    fi
    trace "END push checkpoint: failed attempt=$attempt"
    if [[ $attempt != 3 ]]; then sleep "$((attempt * 2))"; fi
  done
  trace "END publish checkpoint: failed"
  return 1
}

start=0
if [[ -f "$live/explore.json" ]]; then
  trace "BEGIN restore explorer ordinal"
  start=$(jq -er '.next | strings | select(test("^(0|[1-9][0-9]*)$"))' "$live/explore.json")
  trace "END restore explorer ordinal start=$start"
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
export PYTHONUNBUFFERED=1
trace "BEGIN launch Python search remaining=$remaining seconds"
python3 search.py --native --state-dir "$live" --seconds "$remaining" &
search_pid=$!
trace "END launch Python search pid=$search_pid"
trap 'rc=$?; trace "EXIT status=$rc"; kill "$search_pid" 2>/dev/null || true; kill "$heartbeat_pid" 2>/dev/null || true; wait "$heartbeat_pid" 2>/dev/null || true' EXIT

while [[ ! -f "$live/found.json" ]] && kill -0 "$search_pid" 2>/dev/null && (( $(date +%s) < SEARCH_DEADLINE )); do
  trace "BEGIN explore-cpp start=$start count=$count"
  .lake/build/bin/explore-cpp "$start" "$count" > "$live/explore.tmp"
  trace "END explore-cpp; BEGIN validate explorer cursor"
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
  trace "END validate explorer cursor next=$start; BEGIN replace explorer cursor"
  mv "$live/explore.tmp" "$live/explore.json"
  trace "END replace explorer cursor"
  now=$(date +%s)
  if ((now >= next_save)); then
    publish
    if ((now >= next_report)); then
      # Dispatch only the reporter. The independent six-hour search uses cron.
      trace "BEGIN dispatch progress reporter"
      if gh workflow run progreso.yml --repo "$GITHUB_REPOSITORY" --ref main; then
        trace "END dispatch progress reporter: success"
        next_report=$((now + 1800))
      else
        trace "END dispatch progress reporter: failed"
        echo '::warning::Se reintentará la actualización de main en el siguiente guardado.'
      fi
    fi
    next_save=$((now + interval))
  fi
done

# A worker error must make the job fail. A successful early exit is expected
# when the Lean checker verifies a certificate.
trace "BEGIN wait for Python search pid=$search_pid"
wait "$search_pid"
trace "END wait for Python search: success"
trap 'rc=$?; trace "EXIT status=$rc"; kill "$heartbeat_pid" 2>/dev/null || true; wait "$heartbeat_pid" 2>/dev/null || true' EXIT
trace "BEGIN final publish"
publish
trace "END final publish"
trace "BEGIN read final snapshot"
snapshot=$(git -C "$progress" rev-parse HEAD)
trace "END read final snapshot; BEGIN write summary"
{
  printf 'Exploración desde el ordinal %s hasta %s (excluido).\n\n' "$initial_start" "$start"
  printf '[Ver cursores y resultados](%s/%s/tree/%s/runs/%s)\n' "$GITHUB_SERVER_URL" "$GITHUB_REPOSITORY" "$snapshot" "$version"
  if [[ -f "$run/found.json" ]]; then
    printf '\nEl verificador aceptó un certificado. [Abrir certificado](%s/%s/blob/%s/runs/%s/found.json)\n' "$GITHUB_SERVER_URL" "$GITHUB_REPOSITORY" "$snapshot" "$version"
  fi
} >> "$GITHUB_STEP_SUMMARY"
trace "END write summary; END batch.sh"
