#!/bin/sh
# Secret scanning with gitleaks' default rules (docs/adr/0005-secret-scanning-with-gitleaks.md).
#
#   scripts/hooks/gitleaks.sh staged             staged changes        (.githooks/pre-commit)
#   scripts/hooks/gitleaks.sh message <file>     a commit message      (.githooks/commit-msg)
#   scripts/hooks/gitleaks.sh range <git-log>    commits, e.g. origin/main..HEAD (/implement, reviewer, .githooks/pre-push)
#
# Output is only rule id, file, line, commit and fingerprint (finding.tmpl), never the value or the line around it:
# agents run this and their output is logged. Fails closed: no gitleaks, no commit or push.
set -eu

mode="${1:-}"
root="$(git rev-parse --show-toplevel)"
template="$root/scripts/hooks/finding.tmpl"

if ! command -v gitleaks >/dev/null 2>&1; then
  echo "gitleaks is not installed (brew install gitleaks). Blocked." >&2
  exit 1
fi

report="$(mktemp "${TMPDIR:-/tmp}/gitleaks-report.XXXXXX")"
trap 'rm -f "$report"' EXIT
set -- "$@" ""   # so "$2" exists below even when it wasn't given

run() {
  gitleaks "$@" --redact --no-banner --log-level error \
    --report-format template --report-template "$template" --report-path "$report"
}

status=0
case "$mode" in
  staged)
    where="the staged changes"
    run git --pre-commit --staged "$root" || status=$?
    ;;
  message)
    where="the commit message"
    [ -n "$2" ] || { echo "usage: gitleaks.sh message <file>" >&2; exit 2; }
    run stdin <"$2" || status=$?
    ;;
  range)
    where="commits $2"
    [ -n "$2" ] || { echo "usage: gitleaks.sh range <git-log range>, e.g. origin/main..HEAD" >&2; exit 2; }
    # gitleaks exits 0 when git log fails (e.g. an unknown ref), so check the range first or it fails open.
    # shellcheck disable=SC2086  # split on purpose: the range can be several git-log arguments
    if ! git rev-list $2 -- >/dev/null; then
      echo "gitleaks.sh: git can't read the range \"$2\"; nothing was checked. Blocked." >&2
      exit 1
    fi
    run git --log-opts="$2" "$root" || status=$?
    ;;
  *)
    echo "usage: gitleaks.sh staged | message <file> | range <git-log range>" >&2
    exit 2
    ;;
esac

if [ "$status" -ne 0 ]; then
  if grep -q . "$report"; then
    echo "gitleaks: possible secret in $where (values not shown):" >&2
    cat "$report" >&2
    echo "" >&2
    echo "Remove it, or if it's a false positive see docs/working_with_agents.md#secret-scanning. Don't bypass with --no-verify." >&2
  else
    echo "gitleaks failed (exit $status) without reporting a finding; nothing was checked. Blocked." >&2
  fi
else
  echo "gitleaks: no secrets in $where."
fi
exit "$status"
