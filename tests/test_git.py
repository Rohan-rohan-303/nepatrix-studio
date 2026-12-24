from __future__ import annotations

from pathlib import Path

import pytest

from studio.sync.git import GitConflictError, GitError, GitRepo
from tests.conftest import run_git


def test_commit_paths_push_and_unpushed_count(workspace):
    repo = workspace.git
    assert repo.unpushed_count() == 0
    file_path = workspace.data / "manifest" / "ab" / "x.json"
    file_path.parent.mkdir(parents=True)
    file_path.write_text('{"ok": true}', encoding="utf-8")
    assert repo.commit_paths([file_path], "add x") is True
    assert repo.unpushed_count() == 1
    # Nothing changed: no-op commit
    assert repo.commit_paths([file_path], "noop") is False
    repo.push()
    assert repo.unpushed_count() == 0


def test_pull_rebase_brings_remote_changes(workspace):
    repo = workspace.git
    # Create a second clone, push a change, then pull into workspace.
    other = workspace.tmp / "other"
    run_git(workspace.tmp, "clone", str(workspace.remote), str(other))
    run_git(other, "config", "user.name", "Other")
    run_git(other, "config", "user.email", "other@example.com")
    (other / "results").mkdir()
    (other / "results" / "job.json").write_text("{}", encoding="utf-8")
    run_git(other, "add", "-A")
    run_git(other, "commit", "-m", "result")
    run_git(other, "push")

    repo.pull_rebase()
    assert (workspace.data / "results" / "job.json").is_file()
    assert repo.unpushed_count() == 0


def test_pull_rebase_conflict_aborts_and_raises(workspace):
    repo = workspace.git
    shared = workspace.data / "conflict.json"
    shared.write_text('{"v": 1}', encoding="utf-8")
    repo.commit_paths([shared], "local change")

    other = workspace.tmp / "other-conflict"
    run_git(workspace.tmp, "clone", str(workspace.remote), str(other))
    run_git(other, "config", "user.name", "Other")
    run_git(other, "config", "user.email", "other@example.com")
    (other / "conflict.json").write_text('{"v": 2}', encoding="utf-8")
    run_git(other, "add", "-A")
    run_git(other, "commit", "-m", "remote change")
    run_git(other, "push")

    with pytest.raises(GitConflictError) as exc:
        repo.pull_rebase()
    assert "conflict.json" in str(exc.value)
    assert not (workspace.data / ".git" / "rebase-merge").exists()
    assert not (workspace.data / ".git" / "rebase-apply").exists()


def test_push_without_upstream_raises_error(tmp_path: Path):
    data = tmp_path / "data"
    data.mkdir()
    run_git(data, "init", "-b", "main")
    run_git(data, "config", "user.name", "Test")
    run_git(data, "config", "user.email", "test@example.com")
    (data / "x.txt").write_text("x", encoding="utf-8")
    run_git(data, "add", "-A")
    run_git(data, "commit", "-m", "x")
    repo = GitRepo(data)
    with pytest.raises(GitError):
        repo.push()
