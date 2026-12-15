"""docker-compose.yml: what the containers can see, checked without Docker.

The frontend service mounts frontend/'s source entries one by one (mounting the whole folder
would bring in .env.local and the Mac's node_modules), so a new top-level folder such as
`lib/` must be added there, or the stack's frontend fails to import it.
"""

import subprocess

import yaml

from tests.isolated_process import REPO_ROOT

COMPOSE = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text())

# Tracked in frontend/ but deliberately not mounted: the image builds node_modules from the
# package files, and the rest isn't needed to run `next dev` (the component tests, `tests/` and
# `vitest.config.mts`, run on the host with `npm test`).
FRONTEND_NOT_MOUNTED = {
    ".gitignore",
    ".nvmrc",
    "README.md",
    "scripts",  # gen-icons.mjs, run on the host (#77)
    "package.json",
    "package-lock.json",
    "Dockerfile.dev",
    "Dockerfile.dev.dockerignore",
    "tests",
    "vitest.config.mts",
}


def mounts(service: str) -> list[tuple[str, str]]:
    """(host path relative to the repo root, container path) for each bind mount."""
    result = []
    for volume in COMPOSE["services"][service].get("volumes", []):
        source, target = volume.split(":")[:2]
        if source.startswith("./"):
            result.append((source[2:], target))
    return result


def tracked_top_level(folder: str) -> set[str]:
    out = subprocess.run(
        ["git", "ls-files", folder], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    ).stdout
    return {line.split("/")[1] for line in out.splitlines()}


def test_frontend_mounts_every_tracked_source_entry():
    mounted = {source.split("/")[1] for source, _ in mounts("frontend")}
    missing = tracked_top_level("frontend") - mounted - FRONTEND_NOT_MOUNTED
    assert not missing, (
        f"frontend/{sorted(missing)} is not mounted in docker-compose.yml: add it to the "
        "frontend service's volumes, or to FRONTEND_NOT_MOUNTED here if it isn't needed"
    )


def test_no_service_can_see_an_env_file():
    """CLAUDE.md rule 1: backend/.env and frontend/.env.local may hold production values."""
    for name in COMPOSE["services"]:
        for source, _ in mounts(name):
            assert ".env" not in source, f"{name} mounts {source}"
            assert source not in {"backend", "frontend", "."}, (
                f"{name} mounts all of {source or '.'}"
            )
        assert "env_file" not in COMPOSE["services"][name], f"{name} has env_file"


def test_ports_are_published_on_loopback_only():
    """The dev database's password is `postgres`: nothing else on the network may reach it."""
    for name, service in COMPOSE["services"].items():
        for port in service.get("ports", []):
            assert port.startswith("127.0.0.1:"), f"{name} publishes {port} on every interface"


def test_no_fixed_project_name():
    """Each worktree gets its own stack; a second one fails on the ports (working_with_agents.md)."""
    assert "name" not in COMPOSE
