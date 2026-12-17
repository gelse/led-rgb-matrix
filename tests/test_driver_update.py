"""Tests for tools/update_driver_fork.py using local git repositories."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
SCRIPT = PROJECT / "tools" / "update_driver_fork.py"


def _load_update_module():
    spec = importlib.util.spec_from_file_location("update_driver_fork", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


UPDATE_MODULE = _load_update_module()


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        [
            "git",
            "-c",
            "protocol.file.allow=always",
            "-C",
            str(cwd),
            *args,
        ],
        text=True,
        capture_output=True,
    )
    if result.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed in {cwd}: "
            f"{result.stderr.strip() or result.stdout.strip()}"
        )
    return result


def _rev(cwd: Path, ref: str = "HEAD") -> str:
    return _git(cwd, "rev-parse", ref).stdout.strip()


def _configure_identity(repo: Path) -> None:
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")


def _make_repos(tmp: Path) -> dict[str, Path]:
    upstream_bare = tmp / "upstream.git"
    _git(tmp, "init", "--bare", "--initial-branch=master", str(upstream_bare))

    upstream_work = tmp / "upstream-work"
    _git(tmp, "init", "--initial-branch=master", str(upstream_work))
    _configure_identity(upstream_work)
    (upstream_work / "driver.c").write_text("driver v1\n", encoding="utf-8")
    _git(upstream_work, "add", "driver.c")
    _git(upstream_work, "commit", "-m", "Initial driver")
    _git(upstream_work, "remote", "add", "origin", str(upstream_bare))
    _git(upstream_work, "push", "origin", "master")

    fork_bare = tmp / "fork.git"
    _git(tmp, "clone", "--bare", str(upstream_bare), str(fork_bare))

    parent = tmp / "parent"
    _git(tmp, "init", "--initial-branch=main", str(parent))
    _configure_identity(parent)
    _git(
        parent,
        "submodule",
        "add",
        str(fork_bare),
        "third_party/driver",
    )
    _git(parent, "commit", "-m", "Initial commit")

    return {
        "upstream_bare": upstream_bare,
        "upstream_work": upstream_work,
        "fork_bare": fork_bare,
        "parent": parent,
        "submodule": parent / "third_party" / "driver",
    }


def _advance_upstream(repos: dict[str, Path], content: str, message: str) -> str:
    work = repos["upstream_work"]
    (work / "driver.c").write_text(content, encoding="utf-8")
    _git(work, "add", "driver.c")
    _git(work, "commit", "-m", message)
    _git(work, "push", "origin", "master")
    return _rev(work)


def _update(repos: dict[str, Path], *, dry_run: bool = False):
    return UPDATE_MODULE.update_driver_fork(
        project_root=repos["parent"],
        submodule_path=Path("third_party/driver"),
        upstream_url=str(repos["upstream_bare"]),
        upstream_branch="master",
        dry_run=dry_run,
    )


def test_update_fast_forwards_fork_and_commits_submodule_pointer():
    with tempfile.TemporaryDirectory() as tmp:
        repos = _make_repos(Path(tmp))
        old_submodule = _rev(repos["submodule"])
        old_parent = _rev(repos["parent"])
        new_upstream = _advance_upstream(
            repos, "driver v2\n", "Second driver change"
        )

        result = _update(repos)

        assert result.changed is True
        assert result.fork_push_required is True
        assert result.fork_pushed is True
        assert result.commit_created is True
        assert result.dry_run is False
        assert result.old_commit == old_submodule
        assert result.new_commit == new_upstream
        assert _rev(repos["fork_bare"], "refs/heads/master") == new_upstream
        assert _rev(repos["submodule"]) == new_upstream
        new_parent = _rev(repos["parent"])
        assert new_parent != old_parent
        assert result.commit_hash == new_parent
        assert _git(repos["parent"], "status", "--porcelain").stdout == ""
        assert (
            _git(repos["parent"], "log", "-1", "--format=%s").stdout.strip()
            == f"Update rpi-rgb-led-matrix submodule to upstream {new_upstream[:12]}"
        )
        changed_paths = _git(
            repos["parent"],
            "diff-tree",
            "--no-commit-id",
            "--name-only",
            "-r",
            "HEAD",
        ).stdout.splitlines()
        assert changed_paths == ["third_party/driver"]


def test_update_is_idempotent_when_already_in_sync():
    with tempfile.TemporaryDirectory() as tmp:
        repos = _make_repos(Path(tmp))
        _advance_upstream(repos, "driver v2\n", "Second driver change")
        first = _update(repos)
        assert first.changed is True
        parent_after_first = _rev(repos["parent"])

        _git(repos["submodule"], "checkout", "-b", "driver-branch")
        second = _update(repos)

        assert second.changed is False
        assert second.fork_push_required is False
        assert second.fork_pushed is False
        assert second.commit_created is False
        assert second.commit_hash is None
        assert _rev(repos["parent"]) == parent_after_first
        assert (
            _git(repos["submodule"], "symbolic-ref", "--short", "HEAD").stdout.strip()
            == "driver-branch"
        )


def test_dry_run_reports_without_modifying_repositories():
    with tempfile.TemporaryDirectory() as tmp:
        repos = _make_repos(Path(tmp))
        old_parent = _rev(repos["parent"])
        old_submodule = _rev(repos["submodule"])
        old_fork = _rev(repos["fork_bare"], "refs/heads/master")
        new_upstream = _advance_upstream(
            repos, "driver v2\n", "Second driver change"
        )

        preview = _update(repos, dry_run=True)

        assert preview.dry_run is True
        assert preview.changed is True
        assert preview.fork_push_required is True
        assert preview.fork_pushed is False
        assert preview.commit_created is False
        assert preview.commit_hash is None
        assert preview.new_commit == new_upstream
        assert _rev(repos["parent"]) == old_parent
        assert _rev(repos["submodule"]) == old_submodule
        assert _rev(repos["fork_bare"], "refs/heads/master") == old_fork

        applied = _update(repos)
        assert applied.changed is True
        assert applied.fork_pushed is True
        assert _rev(repos["fork_bare"], "refs/heads/master") == new_upstream


def test_update_refuses_diverged_fork_without_pushing():
    with tempfile.TemporaryDirectory() as tmp:
        repos = _make_repos(Path(tmp))
        fork_work = Path(tmp) / "fork-work"
        _git(Path(tmp), "clone", str(repos["fork_bare"]), str(fork_work))
        _configure_identity(fork_work)
        (fork_work / "fork-only.c").write_text("fork change\n", encoding="utf-8")
        _git(fork_work, "add", "fork-only.c")
        _git(fork_work, "commit", "-m", "Fork-only change")
        _git(fork_work, "push", "origin", "master")
        fork_head = _rev(repos["fork_bare"], "refs/heads/master")

        old_parent = _rev(repos["parent"])
        old_submodule = _rev(repos["submodule"])
        _advance_upstream(repos, "driver v2\n", "Second driver change")

        try:
            _update(repos)
        except UPDATE_MODULE.UpdateError as exc:
            assert "diverged" in str(exc)
        else:
            raise AssertionError("diverged fork should be rejected")

        assert _rev(repos["fork_bare"], "refs/heads/master") == fork_head
        assert _rev(repos["parent"]) == old_parent
        assert _rev(repos["submodule"]) == old_submodule


def test_update_refuses_fork_ahead_of_upstream_without_pushing():
    with tempfile.TemporaryDirectory() as tmp:
        repos = _make_repos(Path(tmp))
        fork_work = Path(tmp) / "fork-work"
        _git(Path(tmp), "clone", str(repos["fork_bare"]), str(fork_work))
        _configure_identity(fork_work)
        (fork_work / "fork-only.c").write_text("fork change\n", encoding="utf-8")
        _git(fork_work, "add", "fork-only.c")
        _git(fork_work, "commit", "-m", "Fork-only change")
        _git(fork_work, "push", "origin", "master")
        fork_head = _rev(repos["fork_bare"], "refs/heads/master")

        old_parent = _rev(repos["parent"])
        old_submodule = _rev(repos["submodule"])

        try:
            _update(repos)
        except UPDATE_MODULE.UpdateError as exc:
            assert "ahead of upstream" in str(exc)
        else:
            raise AssertionError("fork ahead of upstream should be rejected")

        assert _rev(repos["fork_bare"], "refs/heads/master") == fork_head
        assert _rev(repos["parent"]) == old_parent
        assert _rev(repos["submodule"]) == old_submodule


def test_update_refuses_detached_superproject_head():
    with tempfile.TemporaryDirectory() as tmp:
        repos = _make_repos(Path(tmp))
        _advance_upstream(repos, "driver v2\n", "Second driver change")
        _git(repos["parent"], "checkout", "--detach", "HEAD")

        try:
            _update(repos)
        except UPDATE_MODULE.UpdateError as exc:
            assert "detached HEAD" in str(exc)
        else:
            raise AssertionError("detached superproject HEAD should be rejected")


def test_update_refuses_without_commit_identity_before_pushing():
    with tempfile.TemporaryDirectory() as tmp:
        repos = _make_repos(Path(tmp))
        fork_work = Path(tmp) / "fork-work"
        _git(Path(tmp), "clone", str(repos["fork_bare"]), str(fork_work))
        _configure_identity(fork_work)
        _git(repos["parent"], "config", "--unset", "user.name")
        _git(repos["parent"], "config", "--unset", "user.email")
        old_fork = _rev(repos["fork_bare"], "refs/heads/master")
        old_parent = _rev(repos["parent"])
        _advance_upstream(repos, "driver v2\n", "Second driver change")

        home = Path(tmp) / "empty-home"
        home.mkdir()
        keys = (
            "HOME",
            "EMAIL",
            "XDG_CONFIG_HOME",
            "GIT_CONFIG_GLOBAL",
            "GIT_CONFIG_NOSYSTEM",
            "GIT_AUTHOR_NAME",
            "GIT_AUTHOR_EMAIL",
            "GIT_COMMITTER_NAME",
            "GIT_COMMITTER_EMAIL",
        )
        saved = {key: os.environ.get(key) for key in keys}
        try:
            for key in keys:
                os.environ.pop(key, None)
            os.environ.update(
                {
                    "HOME": str(home),
                    "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CONFIG_GLOBAL": str(home / "gitconfig"),
                }
            )
            try:
                _update(repos)
            except UPDATE_MODULE.UpdateError as exc:
                assert "commit identity" in str(exc)
            else:
                raise AssertionError("missing commit identity should be rejected")
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

        assert _rev(repos["fork_bare"], "refs/heads/master") == old_fork
        assert _rev(repos["parent"]) == old_parent


def test_gitlink_commit_rejects_non_submodule_path():
    with tempfile.TemporaryDirectory() as tmp:
        repos = _make_repos(Path(tmp))
        (repos["parent"] / "README.md").write_text("docs\n", encoding="utf-8")
        _git(repos["parent"], "add", "README.md")
        _git(repos["parent"], "commit", "-m", "Add README")

        assert (
            UPDATE_MODULE._gitlink_commit(repos["parent"], "third_party/driver")
            == _rev(repos["submodule"])
        )
        for path in ("README.md", "missing/path"):
            try:
                UPDATE_MODULE._gitlink_commit(repos["parent"], path)
            except UPDATE_MODULE.UpdateError as exc:
                assert "not a git submodule" in str(exc)
            else:
                raise AssertionError(f"{path} should not be accepted as a gitlink")
