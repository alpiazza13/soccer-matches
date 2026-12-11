#!/usr/bin/env bash
# Parallel agent sessions: one git worktree per branch (docs/adr/0002-parallel-sessions-in-worktrees.md).
#
#   scripts/worktree.sh new <branch>      create .claude/worktrees/<branch> on a new branch from origin/main
#   scripts/worktree.sh remove <branch>   remove it and delete the local branch (never deletes commits that exist only locally)
#   scripts/worktree.sh list              show worktrees
#
# Run from the main folder (the repo root that stays on main), never from inside a worktree.
set -euo pipefail

usage() { sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit 1; }

# Warn about what a Docker Compose stack run in the worktree left behind (docker-compose.yml names
# the stack after its folder, so after the branch): containers, the database volume, ~2 GB of images.
# Only a warning: it holds made-up data, and deleting it is the owner's choice. Silent without Docker.
compose_leftovers() {
  local project="$1" path="$2" label containers dirs volumes images
  command -v docker >/dev/null 2>&1 || return 0
  if ! docker info >/dev/null 2>&1; then
    echo "note: Docker isn't running, so leftovers of a Compose stack named $project weren't checked."
    return 0
  fi
  # Each lookup tolerates a failing docker call (e.g. Docker stopping meanwhile): the worktree is
  # already removed, so this must never change the script's exit status.
  label="label=com.docker.compose.project=$project"
  containers="$( { docker ps -aq --filter "$label" 2>/dev/null || true; } | wc -l | tr -d ' ')"
  dirs="$( { docker ps -a --filter "$label" --format '{{.Label "com.docker.compose.project.working_dir"}}' 2>/dev/null || true; } | sort -u | tr '\n' ' ' | sed 's/ $//')"
  volumes="$( { docker volume ls -q --filter "$label" 2>/dev/null || true; } | tr '\n' ' ' | sed 's/ $//')"
  images="$( { docker images --filter "$label" --format '{{.Repository}}' 2>/dev/null || true; } | sort -u | tr '\n' ' ' | sed 's/ $//')"
  [ "$containers" = 0 ] && [ -z "$volumes" ] && [ -z "$images" ] && return 0
  echo
  if [ "$containers" != 0 ] && [ "$dirs" != "$path" ]; then
    # Same name, another folder (e.g. another clone): not this worktree's, so suggest nothing.
    echo "note: a Docker Compose stack named $project exists, but it was started from $dirs, not this worktree. Left alone."
    return 0
  fi
  echo "warning: the worktree's Docker Compose stack is still there: $containers container(s); volume: ${volumes:-none}; images: ${images:-none}"
  if [ "$containers" != 0 ]; then
    # Works without the folder: Compose finds everything by its project label.
    echo "Remove it with: docker compose -p $project down -v --rmi local"
  else
    # Without containers, `down` finds nothing to remove, and nothing records which folder the
    # volume and images came from; name them instead.
    echo "If they were this worktree's (only containers record the folder):"
    [ -n "$volumes" ] && echo "  docker volume rm $volumes"
    [ -n "$images" ] && echo "  docker rmi $images"
  fi
  return 0
}

main_root="$(git rev-parse --show-toplevel)"
if [ "$(git rev-parse --path-format=absolute --git-dir)" != "$(git rev-parse --path-format=absolute --git-common-dir)" ]; then
  echo "error: run this from the main folder, not from inside a worktree" >&2
  exit 1
fi

cmd="${1:-}"; branch="${2:-}"
case "$cmd" in
  new)
    [ -n "$branch" ] || usage
    if ! [[ "$branch" =~ ^(feature|fix|chore)-[a-z0-9-]+$ ]]; then
      echo "error: branch must look like feature-<name>, fix-<name> or chore-<name> (lowercase, digits, dashes)" >&2
      exit 1
    fi
    path="$main_root/.claude/worktrees/$branch"
    [ ! -e "$path" ] || { echo "error: $path already exists" >&2; exit 1; }
    if git show-ref --quiet "refs/heads/$branch" || git ls-remote --exit-code --heads origin "$branch" >/dev/null; then
      echo "error: branch $branch already exists locally or on origin" >&2
      exit 1
    fi
    git fetch -q origin main
    git worktree add -q -b "$branch" "$path" origin/main
    # Don't track origin/main: the first push sets the branch's own upstream.
    git -C "$path" branch -q --unset-upstream
    # Shared, gitignored pieces: the Python virtualenv and local env files (used only by the dev servers;
    # agent tests and scripts turn .env loading off, CLAUDE.md rule 1).
    ln -s "$main_root/venv" "$path/venv"
    [ -e "$main_root/backend/.env" ] && ln -s "$main_root/backend/.env" "$path/backend/.env"
    [ -e "$main_root/frontend/.env.local" ] && ln -s "$main_root/frontend/.env.local" "$path/frontend/.env.local"
    # Claude Code's "always allow" choices (gitignored), so approvals carry over between sessions.
    # Linked only if the main folder has one; otherwise the worktree keeps its own, removed with it.
    settings_local="not present in the main folder, so not shared"
    if [ -e "$main_root/.claude/settings.local.json" ]; then
      ln -s "$main_root/.claude/settings.local.json" "$path/.claude/settings.local.json"
      settings_local="shared (symlink)"
    fi
    # Git hooks from the checked-out branch's .githooks/ (secret scanning, ADR-0005). The setting is in the shared
    # .git/config, so it covers the main folder and every worktree; a relative path resolves in each one's own folder.
    git config core.hooksPath .githooks
    hooks="on (core.hooksPath .githooks)"
    command -v gitleaks >/dev/null 2>&1 || hooks="$hooks, but gitleaks is not installed: commits will be blocked until you run brew install gitleaks"
    echo "Installing frontend packages (npm ci)…"
    (cd "$path/frontend" && npm ci --no-audit --no-fund --loglevel=error)
    echo
    echo "Worktree ready: $path"
    echo "Branch:         $branch (from origin/main $(git rev-parse --short origin/main))"
    echo "Shared:         venv/ (symlink); backend/.env and frontend/.env.local if present (symlinks)"
    echo "Claude Code:    .claude/settings.local.json $settings_local"
    echo "Own:            frontend/node_modules"
    echo "Git hooks:      $hooks"
    ;;
  remove)
    [ -n "$branch" ] || usage
    path="$main_root/.claude/worktrees/$branch"
    [ -d "$path" ] || { echo "error: no worktree at $path" >&2; exit 1; }
    if [ -n "$(git -C "$path" status --porcelain --untracked-files=normal | grep -vE '^\?\? (venv|backend/\.env|frontend/\.env\.local|\.claude/settings\.local\.json)$' || true)" ]; then
      echo "error: $path has uncommitted changes; commit or discard them first" >&2
      exit 1
    fi
    git worktree remove --force "$path"   # --force only for the untracked symlinks and node_modules; checked clean above
    if git branch -d "$branch" 2>/dev/null; then
      echo "Removed $path and deleted local branch $branch."
    else
      # Squash or GitHub merges can leave the branch "unmerged" locally; check the PR instead of forcing.
      echo "Removed $path. Local branch $branch was kept: git doesn't see it as merged into main."
      echo "If its PR is merged (gh pr view $branch --json state), delete it with: git branch -D $branch"
    fi
    git worktree prune
    compose_leftovers "$branch" "$path"
    ;;
  list)
    git worktree list
    ;;
  *) usage ;;
esac
