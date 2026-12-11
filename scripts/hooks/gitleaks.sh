#!/bin/sh
# Secret scanning with gitleaks' default rules (docs/adr/0005-secret-scanning-with-gitleaks.md).
#
#   scripts/hooks/gitleaks.sh staged             staged changes        (.githooks/pre-commit)
#   scripts/hooks/gitleaks.sh message <file>     a commit message      (.githooks/commit-msg)
#   scripts/hooks/gitleaks.sh range <git-log>    commits' changes (merge resolutions included) and messages,
#                                                e.g. origin/main..HEAD or --all (/implement, reviewer, .githooks/pre-push)
#
# Output is only rule id, file, line, commit and fingerprint (finding.tmpl), never the value or the line around it:
# agents run this and their output is logged. Fails closed: no gitleaks, an unreadable range, a gitleaks error or a
# rules override blocks.
set -eu

mode="${1:-}"
root="$(git rev-parse --show-toplevel)"
template="$root/scripts/hooks/finding.tmpl"

if ! command -v gitleaks >/dev/null 2>&1; then
  echo "gitleaks is not installed (brew install gitleaks). Blocked." >&2
  exit 1
fi
# gitleaks replaces its default rules with a config from these variables or a .gitleaks.toml in the scanned folder,
# which could switch every rule off. ADR-0005: default rules only.
unset GITLEAKS_CONFIG GITLEAKS_CONFIG_TOML
if [ -e "$root/.gitleaks.toml" ]; then
  echo "gitleaks.sh: .gitleaks.toml would replace the default rules (ADR-0005). Remove it. Blocked." >&2
  exit 1
fi

reports="$(mktemp -d "${TMPDIR:-/tmp}/gitleaks-report.XXXXXX")"
trap 'rm -rf "$reports"' EXIT
set -- "$@" ""   # so "$2" exists below even when it wasn't given

status=0
found=""
failed=""
# scan <name> <gitleaks args…>: one gitleaks run with value-free output to its own report. Remembers a nonzero
# exit, and whether that run reported findings ($found) or failed without any ($failed).
scan() {
  name="$1"; shift
  s=0
  gitleaks "$@" --redact --no-banner --log-level error \
    --report-format template --report-template "$template" --report-path "$reports/$name" || s=$?
  if [ "$s" -ne 0 ]; then
    status="$s"
    if grep -q . "$reports/$name" 2>/dev/null; then found="$found $name"; else failed="$failed $name:$s"; fi
  fi
  return 0
}

case "$mode" in
  staged)
    where="the staged changes"
    scan changes git --pre-commit --staged "$root"
    ;;
  message)
    where="the commit message"
    [ -n "$2" ] || { echo "usage: gitleaks.sh message <file>" >&2; exit 2; }
    scan messages stdin <"$2"
    ;;
  range)
    where="commits $2"
    [ -n "$2" ] || { echo "usage: gitleaks.sh range <git-log range>, e.g. origin/main..HEAD" >&2; exit 2; }
    # gitleaks exits 0 when git log fails (e.g. an unknown ref), so check the range first or it fails open.
    # shellcheck disable=SC2086  # split on purpose: the range can be several git-log arguments
    # Same options as the scan's git log below, so an old git that lacks --diff-merges also blocks.
    if ! git log --diff-merges=first-parent --format=%H $2 -- >/dev/null; then
      echo "gitleaks.sh: git can't read the range \"$2\"; nothing was checked. Blocked." >&2
      exit 1
    fi
    # Plain git log -p shows no diff for merge commits; first-parent shows what a merge (and its conflict
    # resolution) changed on the branch.
    scan changes git --log-opts="--diff-merges=first-parent $2" "$root"
    # gitleaks git reads only the changes. Messages: commit-msg covers them unless --no-verify skipped it.
    # shellcheck disable=SC2086
    git log --format='gitleaks-commit %H%n%B' $2 -- >"$reports/messages.txt"
    scan messages stdin <"$reports/messages.txt"
    # A stdin finding has only a line number in that file, which is deleted on exit; name the commit instead, so
    # nobody has to print the message to find it.
    if [ -s "$reports/messages" ]; then
      while IFS= read -r finding || [ -n "$finding" ]; do
        n="$(printf '%s\n' "$finding" | sed -n 's/.*  line \([0-9][0-9]*\)  .*/\1/p')"
        if [ -n "$n" ]; then
          commit="$(awk -v n="$n" 'NR <= n && /^gitleaks-commit ([0-9a-f]{40}|[0-9a-f]{64})$/ { c = $2 } END { print substr(c, 1, 8) }' "$reports/messages.txt")"
          rule="$(printf '%s\n' "$finding" | awk '{ print $1 }')"
          echo "  $rule  message of commit $commit"
        else
          echo "$finding"
        fi
      done <"$reports/messages" >"$reports/messages.named"
      mv "$reports/messages.named" "$reports/messages"
    fi
    ;;
  *)
    echo "usage: gitleaks.sh staged | message <file> | range <git-log range>" >&2
    exit 2
    ;;
esac

if [ "$status" -eq 0 ]; then
  echo "gitleaks: no secrets in $where."
else
  for f in $failed; do
    echo "gitleaks failed (exit ${f#*:}) on the ${f%%:*} without reporting a finding; they weren't checked. Blocked." >&2
  done
fi
if [ -n "$found" ]; then
  echo "gitleaks: possible secret in $where (values not shown):" >&2
  for name in $found; do
    [ "$mode" = range ] && echo "  in the $name:" >&2
    cat "$reports/$name" >&2
    echo "" >&2
  done
  echo "Remove it, or if it's a false positive see docs/working_with_agents.md#secret-scanning. Don't bypass with --no-verify." >&2
fi
exit "$status"
