#!/usr/bin/env python3
"""Sync the rpi-rgb-led-matrix fork with upstream and update the submodule.

The driver lives in the `third_party/rpi-rgb-led-matrix` submodule, which points
to the fork at https://github.com/gelse/rpi-rgb-led-matrix. This script:

1. Fetches `master` from upstream (https://github.com/hzeller/rpi-rgb-led-matrix)
   and from the fork (`origin` in the submodule).
2. Fast-forwards and pushes the fork's `master` to the upstream commit. It never
   force-pushes: if the fork has diverged from upstream it stops with an error.
3. Checks out the new commit in the submodule and commits the updated submodule
   pointer on the current superproject branch.

The superproject commit is not pushed. Run this from a clean branch, then rebuild
the driver with `make -C third_party/rpi-rgb-led-matrix` and reapply the file
capabilities described in README.md.

Use `--dry-run` to fetch and report what would change without pushing, checking
out, or committing anything.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SUBMODULE_PATH = Path("third_party/rpi-rgb-led-matrix")
UPSTREAM_URL = "https://github.com/hzeller/rpi-rgb-led-matrix.git"
UPSTREAM_BRANCH = "master"


class UpdateError(RuntimeError):
    """A condition that prevents a safe fork and submodule update."""


@dataclass(frozen=True)
class UpdateResult:
    changed: bool
    fork_push_required: bool
    fork_pushed: bool
    commit_created: bool
    old_commit: str
    new_commit: str
    fork_url: str
    upstream_url: str
    branch: str
    parent_branch: str
    dry_run: bool
    commit_hash: str | None = None


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["git", "-C", str(cwd), *args],
        text=True,
        capture_output=True,
    )
    if check and result.returncode != 0:
        detail = (
            result.stderr.strip()
            or result.stdout.strip()
            or f"exit status {result.returncode}"
        )
        raise UpdateError(f"git {' '.join(args)} failed in {cwd}: {detail}")
    return result


def _is_ancestor(cwd: Path, ancestor: str, descendant: str) -> bool:
    return _git(
        cwd, "merge-base", "--is-ancestor", ancestor, descendant, check=False
    ).returncode == 0


def _require_clean_tracked(cwd: Path, label: str) -> None:
    status = _git(cwd, "status", "--porcelain", "--untracked-files=no").stdout
    if status.strip():
        raise UpdateError(
            f"{label} has uncommitted tracked changes; commit or stash them first:\n"
            f"{status.rstrip()}"
        )


def _resolve_commit(cwd: Path, ref: str) -> str:
    return _git(cwd, "rev-parse", "--verify", f"{ref}^{{commit}}").stdout.strip()


def _require_commit_identity(cwd: Path, label: str) -> None:
    for ident in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT"):
        result = _git(cwd, "var", ident, check=False)
        if result.returncode != 0:
            raise UpdateError(
                f"no git commit identity configured for {label}; set "
                "user.name and user.email before running this script"
            )


def _gitlink_commit(project_root: Path, submodule_rel: str) -> str:
    entry = _git(
        project_root, "ls-tree", "HEAD", "--", submodule_rel
    ).stdout.strip()
    parts = entry.split()
    if len(parts) < 3 or parts[0] != "160000" or parts[1] != "commit":
        raise UpdateError(
            f"{submodule_rel} is not a git submodule in the current commit"
        )
    return parts[2]


def update_driver_fork(
    *,
    project_root: Path = PROJECT_ROOT,
    submodule_path: Path = SUBMODULE_PATH,
    upstream_url: str = UPSTREAM_URL,
    upstream_branch: str = UPSTREAM_BRANCH,
    dry_run: bool = False,
) -> UpdateResult:
    project_root = Path(project_root).resolve()
    submodule_path = Path(submodule_path)
    if submodule_path.is_absolute():
        submodule = submodule_path.resolve()
        submodule_rel = submodule.relative_to(project_root).as_posix()
    else:
        submodule_rel = submodule_path.as_posix()
        submodule = project_root / submodule_path

    if _git(project_root, "rev-parse", "--git-dir", check=False).returncode != 0:
        raise UpdateError(f"{project_root} is not a git repository")
    if not submodule.is_dir():
        raise UpdateError(
            f"submodule directory not found: {submodule}; "
            "run `git submodule update --init --recursive`"
        )
    if not (submodule / ".git").exists():
        raise UpdateError(
            f"{submodule} is not an initialized git submodule; "
            "run `git submodule update --init --recursive`"
        )
    if _git(submodule, "rev-parse", "--git-dir", check=False).returncode != 0:
        raise UpdateError(f"{submodule} is not a working git checkout")

    branch_result = _git(
        project_root, "symbolic-ref", "--quiet", "--short", "HEAD", check=False
    )
    if branch_result.returncode != 0:
        raise UpdateError(
            "superproject is in detached HEAD state; check out a branch first"
        )
    parent_branch = branch_result.stdout.strip()

    _require_clean_tracked(project_root, "superproject")
    _require_clean_tracked(submodule, "driver submodule")

    fork_url = _git(submodule, "remote", "get-url", "origin").stdout.strip()
    if not fork_url:
        raise UpdateError("driver submodule has no `origin` remote for the fork")

    old_commit = _gitlink_commit(project_root, submodule_rel)

    refspec_upstream = (
        f"+refs/heads/{upstream_branch}:refs/remotes/upstream/{upstream_branch}"
    )
    _git(submodule, "fetch", "--no-tags", upstream_url, refspec_upstream)
    refspec_fork = (
        f"+refs/heads/{upstream_branch}:refs/remotes/origin/{upstream_branch}"
    )
    _git(submodule, "fetch", "--no-tags", "origin", refspec_fork)

    upstream_commit = _resolve_commit(
        submodule, f"refs/remotes/upstream/{upstream_branch}"
    )
    fork_commit = _resolve_commit(
        submodule, f"refs/remotes/origin/{upstream_branch}"
    )

    fork_pushed = False
    if fork_commit == upstream_commit:
        push_needed = False
    elif _is_ancestor(submodule, fork_commit, upstream_commit):
        push_needed = True
    elif _is_ancestor(submodule, upstream_commit, fork_commit):
        raise UpdateError(
            f"fork {upstream_branch} ({fork_commit[:12]}) is ahead of upstream "
            f"({upstream_commit[:12]}); refusing to overwrite or rebase the fork"
        )
    else:
        raise UpdateError(
            f"fork {upstream_branch} ({fork_commit[:12]}) has diverged from "
            f"upstream ({upstream_commit[:12]}); refusing to force-push"
        )

    target_commit = upstream_commit
    changed = target_commit != old_commit

    if dry_run:
        return UpdateResult(
            changed=changed,
            fork_push_required=push_needed,
            fork_pushed=False,
            commit_created=False,
            old_commit=old_commit,
            new_commit=target_commit,
            fork_url=fork_url,
            upstream_url=upstream_url,
            branch=upstream_branch,
            parent_branch=parent_branch,
            dry_run=True,
        )

    if changed:
        _require_commit_identity(project_root, "superproject")

    if push_needed:
        _git(
            submodule,
            "push",
            "origin",
            f"{upstream_commit}:refs/heads/{upstream_branch}",
        )
        _git(
            submodule,
            "update-ref",
            f"refs/remotes/origin/{upstream_branch}",
            upstream_commit,
        )
        fork_pushed = True

    if not changed:
        return UpdateResult(
            changed=False,
            fork_push_required=push_needed,
            fork_pushed=fork_pushed,
            commit_created=False,
            old_commit=old_commit,
            new_commit=target_commit,
            fork_url=fork_url,
            upstream_url=upstream_url,
            branch=upstream_branch,
            parent_branch=parent_branch,
            dry_run=False,
        )

    _git(submodule, "checkout", "--detach", target_commit)

    _git(project_root, "add", "--", submodule_rel)
    staged = _git(
        project_root, "diff", "--cached", "--name-only"
    ).stdout.splitlines()
    if staged != [submodule_rel]:
        raise UpdateError(
            "unexpected staged changes after updating the submodule: "
            f"{staged!r}; resolve manually"
        )

    subject = _git(
        submodule, "log", "-1", "--format=%s", target_commit
    ).stdout.strip()
    _git(
        project_root,
        "commit",
        "-m",
        f"Update rpi-rgb-led-matrix submodule to upstream {target_commit[:12]}",
        "-m",
        (
            f"Upstream: {upstream_url} ({upstream_branch})\n"
            f"Fork: {fork_url}\n"
            f"Upstream commit: {target_commit} ({subject})"
        ),
    )
    commit_hash = _git(project_root, "rev-parse", "HEAD").stdout.strip()

    return UpdateResult(
        changed=True,
        fork_push_required=push_needed,
        fork_pushed=fork_pushed,
        commit_created=True,
        old_commit=old_commit,
        new_commit=target_commit,
        fork_url=fork_url,
        upstream_url=upstream_url,
        branch=upstream_branch,
        parent_branch=parent_branch,
        dry_run=False,
        commit_hash=commit_hash,
    )


def _print_result(result: UpdateResult) -> None:
    if result.dry_run:
        if result.fork_pushed:
            # fork_pushed is always false in dry-run mode.
            raise AssertionError("dry run cannot push the fork")
        print(
            f"Dry run: upstream {result.upstream_url} ({result.branch}) is at "
            f"{result.new_commit[:12]}"
        )
        if result.fork_push_required:
            print(
                f"Dry run: fork {result.fork_url} ({result.branch}) would be "
                f"fast-forwarded and pushed to {result.new_commit[:12]}."
            )
        else:
            print(
                f"Dry run: fork {result.fork_url} ({result.branch}) is already "
                "at the upstream commit."
            )
        if result.changed:
            print(
                f"Dry run: submodule would be updated from "
                f"{result.old_commit[:12]} to {result.new_commit[:12]} and "
                f"committed on {result.parent_branch}."
            )
        else:
            print(
                f"Dry run: submodule is already at {result.new_commit[:12]}; "
                "the pointer would not change."
            )
        print("Dry run: no changes were pushed, checked out, or committed.")
        return

    if not result.changed:
        if result.fork_pushed:
            print(
                f"Pushed fork {result.fork_url} ({result.branch}) to "
                f"{result.new_commit[:12]}; submodule and superproject commit "
                "already match."
            )
        else:
            print(
                f"Fork and submodule are already at upstream {result.branch} "
                f"commit {result.new_commit[:12]}; nothing to do."
            )
        return

    if result.fork_pushed:
        print(
            f"Pushed fork {result.fork_url} ({result.branch}) to "
            f"{result.new_commit[:12]}."
        )
    print(
        f"Updated submodule from {result.old_commit[:12]} to "
        f"{result.new_commit[:12]} and committed {result.commit_hash[:12]} "
        f"on {result.parent_branch} (not pushed)."
    )
    print("Next: rebuild the driver with:")
    print("    make -C third_party/rpi-rgb-led-matrix")
    print("and reapply its file capabilities as described in README.md.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Fast-forward the rpi-rgb-led-matrix fork to upstream and update "
            "the driver submodule pointer."
        )
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Fetch and report planned changes without pushing or committing.",
    )
    args = parser.parse_args(argv)
    try:
        result = update_driver_fork(dry_run=args.dry_run)
    except UpdateError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    _print_result(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
