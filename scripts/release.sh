#!/usr/bin/env bash
# Release fin-conventions: check, bump, run every gate, commit, wait for CI, tag, report.
#
#   scripts/release.sh X.Y.Z            release that version
#   DRY_RUN=1 scripts/release.sh X.Y.Z  do steps 1 to 4 on a temporary clone, and print the rest
#
# The rules are in docs/rules.md. The tag comes last, only when CI succeeded for the exact commit
# (E6, E7), and this script never moves, replaces or deletes a tag that was pushed (E8).
#
# When CI fails after the release commit was pushed, fix it with a later commit, push that, and
# run the same command again: VERSION already holds the version, so the script runs the gates
# again, waits for CI on the new commit, and tags that one.
#
# The tests shorten the waiting with RELEASE_CI_TIMEOUT and RELEASE_CI_INTERVAL, in seconds.
set -euo pipefail

files=(VERSION conventions.json markets.json fixings.json CHANGELOG.md README.md
  docs/facts.json registry_release.json)
ci_timeout="${RELEASE_CI_TIMEOUT:-900}"
ci_interval="${RELEASE_CI_INTERVAL:-15}"
dry_run="${DRY_RUN:-0}"

die() { echo "release.sh: $*" >&2; exit 1; }
step() { echo; echo "== $*"; }
# For git commands whose output is read here: always in English.
read_git() { LC_ALL=C git "$@"; }

[ "$#" -eq 1 ] || die "usage: [DRY_RUN=1] scripts/release.sh X.Y.Z"
version="$1"
[[ "$version" =~ ^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]] \
  || die "$version is not a version such as 1.2.3"
[[ "$dry_run" =~ ^[01]$ ]] || die "DRY_RUN is $dry_run, not 0 or 1"
tag="v$version"

cd "$(dirname "${BASH_SOURCE[0]}")/.."
root="$(pwd -P)"
[ "$(read_git rev-parse --show-toplevel)" = "$root" ] || die "this is not the root of a repository"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

step "1. The repository and the tools are ready (E1)"
branch="$(read_git branch --show-current)"
[ "$branch" = main ] || die "the branch is ${branch:-detached}, not main"
[ -z "$(read_git status --porcelain --untracked-files=all)" ] || die "the working tree is not clean"
git fetch --quiet --no-tags origin main || die "git fetch failed"
head="$(read_git rev-parse HEAD)"
[ "$head" = "$(read_git rev-parse refs/remotes/origin/main)" ] \
  || die "HEAD is not origin/main. Pull, or push and wait for CI, and run this again"
command -v gh >/dev/null || die "gh is not installed"
gh auth status >/dev/null 2>&1 || die "gh is not signed in: run gh auth login"
python3 tools/release_steps.py environment
python3 tools/release_steps.py workflows

step "2. $tag can be released (E2)"
if read_git rev-parse --quiet --verify "refs/tags/$tag" >/dev/null; then
  die "the tag $tag already exists here"
fi
remote_tag="$(read_git ls-remote --tags origin "refs/tags/$tag")" || die "git ls-remote failed"
[ -z "$remote_tag" ] || die "the tag $tag already exists on origin"
resume=0
if [ "$(<VERSION)" = "$version" ]; then
  resume=1
  echo "VERSION is already $version and nothing is tagged: resuming with $head"
  python3 tools/check_release.py
else
  python3 tools/check_release.py --target "$version"
fi

# Steps 3 and 4 run in a folder, so that a dry run can use a clone.
# The commands are chained because set -e is off in a function that is called before ||.
prepare() (
  today="$(date -u +%Y-%m-%d)" \
    && cd "$1" \
    && python3 tools/bump_version.py --version "$version" --date "$today" \
    && python3 tools/gen_facts.py --write \
    && python3 tools/gen_registry_release.py --write --version "$version" --date "$today"
)
run_gates() (
  cd "$1" && python3 tools/release_steps.py gates --log "$work/gates.json"
)

if [ "$dry_run" = 1 ]; then
  git clone --quiet --no-hardlinks "$root" "$work/clone"
  if [ "$resume" = 0 ]; then
    step "3. Bump the version and generate the files (E3), on a temporary clone"
    prepare "$work/clone"
    git -C "$work/clone" add --intent-to-add -- "${files[@]}"
    git -C "$work/clone" --no-pager diff --stat
  fi
  step "4. Every gate (E4, E5), on a temporary clone"
  run_gates "$work/clone"
  step "This was a dry run. A release would now:"
  [ "$resume" = 1 ] || echo "5. commit ${files[*]} as 'Release $tag', and push it to main"
  echo "6. wait up to $ci_timeout seconds for CI to succeed for that commit"
  echo "7. create the annotated tag $tag from the changelog section, read it back, and push it"
  echo "8. commit docs/$tag-verification.md and its SHA-256, and push them"
  echo "9. print the gh release create command"
  exit 0
fi

if [ "$resume" = 0 ]; then
  undo="Nothing was committed. To undo: git reset --hard && git clean -f -- registry_release.json"
  step "3. Bump the version and generate the files (E3)"
  prepare "$root" || die "$undo"
  step "4. Every gate (E4, E5)"
  run_gates "$root" || die "$undo"

  step "5. The release commit (H2)"
  others=()
  for file in "${files[@]}"; do others+=(":(exclude)$file"); done
  unexpected="$(read_git status --porcelain --untracked-files=all -- . "${others[@]}")"
  [ -z "$unexpected" ] || die "other files changed too: $unexpected. $undo"
  git add -- "${files[@]}"
  git --no-pager diff --cached --stat
  git commit --quiet -m "Release $tag" || die "$undo"
  git push --quiet origin main \
    || die "the push failed. Push main by hand, then run this again: it will resume"
else
  step "4. Every gate, again (E4, E5)"
  run_gates "$root" || die "nothing is tagged. Commit and push a fix, then run this again"
fi

step "6. CI for the exact commit (E6)"
commit="$(read_git rev-parse HEAD)"
SECONDS=0
while true; do
  verdict=2
  if gh run list --branch main --event push --limit 100 \
    --json databaseId,headSha,event,status,conclusion,workflowName,url >"$work/runs.json"; then
    verdict=0
    python3 tools/release_steps.py ci --commit "$commit" --runs "$work/runs.json" || verdict=$?
  fi
  [ "$verdict" != 0 ] || break
  again="$tag was not created. Fix CI with a new commit on main, then run this again"
  [ "$verdict" = 2 ] || die "CI did not succeed for $commit. $again"
  [ "$SECONDS" -lt "$ci_timeout" ] || die "no result from CI after $ci_timeout seconds. $again"
  sleep "$ci_interval"
done

step "7. The tag (E7, E8)"
python3 tools/release_steps.py notes --version "$version" --out "$work/notes.md"
git tag --annotate "$tag" --file "$work/notes.md" --cleanup=verbatim "$commit"
if ! python3 tools/release_steps.py tag --version "$version" --notes "$work/notes.md"; then
  git tag --delete "$tag"
  die "git recorded another tag message. The local tag is deleted, and nothing was pushed"
fi
if ! git push --quiet origin "refs/tags/$tag"; then
  git tag --delete "$tag"
  die "the tag was not pushed, and the local one is deleted. Run this again: it will resume"
fi
echo "pushed $tag on $commit"

step "8. The verification report"
late="$tag is released. Only docs/$tag-verification.md and its .sha256 are missing: commit and push them by hand"
python3 tools/release_steps.py report --version "$version" \
  --log "$work/gates.json" --runs "$work/runs.json" || die "$late"
git add -- "docs/$tag-verification.md" "docs/$tag-verification.md.sha256"
git commit --quiet -m "docs: verification report for $tag" || die "$late"
git push --quiet origin main || die "$late"

step "9. $tag is released. To publish it on GitHub, run:"
echo "gh release create $tag --verify-tag --title $tag" \
  "--notes \"\$(git tag --list --format='%(contents)' $tag)\" registry_release.json"
