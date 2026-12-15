#!/usr/bin/env bash
set -euo pipefail
shopt -s inherit_errexit

# Fetch commit/tree history for the path-specific date. Git can fetch the few
# required JSON blobs on demand; no files from the progress branch are executed.
progress_snapshot() {
  if git ls-remote --exit-code --heads origin refs/heads/levin-progress >/dev/null; then
    git fetch --quiet --no-tags --filter=blob:none origin refs/heads/levin-progress
    git rev-parse FETCH_HEAD
  else
    local status=$?
    if [[ $status != 2 ]]; then return "$status"; fi
  fi
}

if [[ ${1:-} == snapshot ]]; then
  sha=$(progress_snapshot)
  certificate=false
  if [[ -n $sha ]]; then
    files=$(git ls-tree -r --name-only "$sha" -- runs)
    if grep -Eq '^runs/[0-9a-f]{64}/found\.json$' <<< "$files"; then certificate=true; fi
  fi
  printf 'sha=%s\ncertificate=%s\n' "$sha" "$certificate" >> "$GITHUB_OUTPUT"
  exit
fi

if [[ ! -v PROGRESS_SHA ]]; then PROGRESS_SHA=$(progress_snapshot); fi
temp=$(mktemp -d "$RUNNER_TEMP/sat-status.XXXXXXXX")
report="$temp/main"
historical="$temp/historical"
cleanup() {
  git worktree remove --force "$historical" 2>/dev/null || true
  git worktree remove --force "$report" 2>/dev/null || true
  rm -rf -- "$temp"
}
trap cleanup EXIT

# Extract plain Git blobs at one immutable revision, using a separate input
# directory for each version. A directory without a checkpoint is valid.
render() {
  local source=$1 fingerprint=$2
  shift 2
  local state="$temp/state/$fingerprint" path="runs/$fingerprint"
  local -a args=(--state-dir "$state" --fingerprint "$fingerprint" --repository "$GITHUB_REPOSITORY")
  mkdir -p "$state"
  if [[ -n $PROGRESS_SHA ]] && git cat-file -e "$PROGRESS_SHA:$path" 2>/dev/null; then
    [[ $(git show "$PROGRESS_SHA:FORMAT") == sat-search-v1 ]]
    local checkpoint timestamp
    checkpoint=$(git log -1 --format=%H "$PROGRESS_SHA" -- "$path")
    timestamp=$(git show -s --format=%cI "$checkpoint")
    args+=(--checkpoint-commit "$checkpoint" --timestamp "$timestamp")
    for file in cursor.json explore.json found.json; do
      if git cat-file -e "$PROGRESS_SHA:$path/$file" 2>/dev/null; then
        git show "$PROGRESS_SHA:$path/$file" > "$state/$file"
      fi
    done
    if git cat-file -e "$PROGRESS_SHA:$path/cursor.parts/SHA256SUMS" 2>/dev/null; then
      mkdir -p "$state/cursor.parts"
      git show "$PROGRESS_SHA:$path/cursor.parts/SHA256SUMS" > "$state/cursor.parts/SHA256SUMS"
      local part
      while IFS= read -r part; do
        [[ $part =~ ^part-[0-9]{8}$ ]] || return 1
        git show "$PROGRESS_SHA:$path/cursor.parts/$part" > "$state/cursor.parts/$part"
      done < <(git ls-tree --name-only "$PROGRESS_SHA:$path/cursor.parts" | grep '^part-')
      (cd "$state/cursor.parts" && sha256sum --strict -c SHA256SUMS >&2 && cat part-* | gzip -dc) > "$state/cursor.json"
    elif git cat-file -e "$PROGRESS_SHA:$path/cursor.json.gz" 2>/dev/null; then
      git show "$PROGRESS_SHA:$path/cursor.json.gz" | gzip -dc > "$state/cursor.json"
    fi
  fi
  (cd "$source" && python3 "$report/.github/scripts/render_status.py" "${args[@]}" "$@")
}

for attempt in 1 2 3; do
  git fetch --quiet --no-tags origin refs/heads/main
  base=$(git rev-parse FETCH_HEAD)
  git worktree add --quiet --detach "$report" "$base"
  fp=$(cd "$report" && bash .github/scripts/fingerprint.sh)
  # A completed run can belong to a previous model. Replay its data only with
  # that model, and keep the current main README bound to the current model.
  if [[ -n ${SOURCE_SHA:-} && $SOURCE_SHA != "$base" && -n $PROGRESS_SHA ]]; then
    [[ $SOURCE_SHA =~ ^[a-f0-9]{40}$ ]]
    if [[ $(git rev-parse --is-shallow-repository) == true ]]; then
      git fetch --quiet --no-tags --unshallow origin refs/heads/main
    fi
    if git merge-base --is-ancestor "$SOURCE_SHA" "$base"; then
      git worktree add --quiet --detach "$historical" "$SOURCE_SHA"
      old=$(cd "$historical" && bash "$report/.github/scripts/fingerprint.sh")
      archive="resultados/$old/found.json"
      if [[ $old != "$fp" && ! -e "$report/$archive" ]] && git cat-file -e "$PROGRESS_SHA:runs/$old/found.json" 2>/dev/null; then
        render "$historical" "$old" --archive-only
        mkdir -p "$(dirname "$report/$archive")"
        cp "$historical/$archive" "$report/$archive"
        git -C "$report" add -- "$archive"
      fi
      git worktree remove --force "$historical"
    fi
  fi
  render "$report" "$fp"
  git -C "$report" add -- README.md
  if [[ -f "$report/resultados/$fp/found.json" ]]; then
    git -C "$report" add -- "resultados/$fp/found.json"
  fi
  if git -C "$report" diff --cached --quiet; then exit 0; fi
  git -C "$report" -c user.name='github-actions[bot]' \
    -c user.email='41898282+github-actions[bot]@users.noreply.github.com' \
    commit --quiet -m 'Actualizar el progreso verificado de SAT'
  if git -C "$report" push origin HEAD:refs/heads/main; then exit 0; fi
  git worktree remove --force "$report"
done
echo 'No se pudo publicar el informe sobre la última revisión de main.' >&2
exit 1
