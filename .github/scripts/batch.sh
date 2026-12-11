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
version=$(git ls-files --stage -z -- . ':(exclude)*.md' ':(exclude).github/**' | sha256sum | cut -d' ' -f1)
run="$progress/runs/$version"
mkdir -p "$run"
start=0
if [[ -e "$run/explore.json" ]]; then
  start=$(jq -er '.next | strings | select(test("^(0|[1-9][0-9]*)$"))' "$run/explore.json")
fi
count=1048576
.lake/build/bin/explore "$start" "$count" > "$run/explore.tmp"
# Preserve arbitrarily large ordinals as decimal strings across JSON, the
# shell, and Python. Reject an invalid cursor before publishing either stream.
PYTHONINTMAXSTRDIGITS=0 python3 - "$run/explore.tmp" "$start" "$count" <<'PY'
import json, sys
with open(sys.argv[1]) as f:
    result = json.load(f)
if result['next'] != str(int(sys.argv[2]) + int(sys.argv[3])):
    sys.exit('El explorador devolvió un cursor inesperado')
PY
mv "$run/explore.tmp" "$run/explore.json"
PYTHONINTMAXSTRDIGITS=0 lake env python3 search.py --state-dir "$run" --steps 200000 --seconds 90

git -C "$progress" config user.name 'github-actions[bot]'
git -C "$progress" config user.email '41898282+github-actions[bot]@users.noreply.github.com'
git -C "$progress" add -- FORMAT "runs/$version"
git -C "$progress" commit -m "Lote $GITHUB_RUN_ID de $GITHUB_SHA"
# A normal push protects concurrent progress. Retry the exact commit for
# transient errors; a conflicting update must remain untouched.
for attempt in 1 2 3; do
  if git -C "$progress" push origin "HEAD:refs/heads/$branch"; then break; fi
  if [[ $attempt == 3 ]]; then exit 1; fi
  sleep "$((attempt * 2))"
done
snapshot=$(git -C "$progress" rev-parse HEAD)
{
  printf 'Se exploraron %s turnos desde el ordinal `%s`.\n\n' "$count" "$start"
  printf '[Ver cursores y resultados de este lote](%s/%s/tree/%s/runs/%s)\n' "$GITHUB_SERVER_URL" "$GITHUB_REPOSITORY" "$snapshot" "$version"
  if [[ -f "$run/found.json" ]]; then
    printf '\nEl verificador aceptó un certificado. [Abrir certificado](%s/%s/blob/%s/runs/%s/found.json)\n' "$GITHUB_SERVER_URL" "$GITHUB_REPOSITORY" "$snapshot" "$version"
  fi
} >> "$GITHUB_STEP_SUMMARY"
