"""Git operations for the data repo."""

from __future__ import annotations

import subprocess
from pathlib import Path


class GitError(RuntimeError):
    pass


class GitConflictError(GitError):
    pass


class GitRepo:
    def __init__(self, path: Path):
        self.path = Path(path)

    def _run(
        self, *args: str, check: bool = True, input_text: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(self.path),
            capture_output=True,
            text=True,
            input=input_text,
        )
        if check and proc.returncode != 0:
            message = (proc.stderr or proc.stdout or "").strip()
            raise GitError(f"git {' '.join(args)} failed: {message}")
        return proc

    def is_repo(self) -> bool:
        return (self.path / ".git").exists()

    def has_remote(self, name: str = "origin") -> bool:
        proc = self._run("remote", "get-url", name, check=False)
        return proc.returncode == 0 and bool((proc.stdout or "").strip())

    def reset_hard(self, ref: str = "HEAD~1") -> None:
        self._run("reset", "--hard", ref, check=False)

    def pull_rebase(self) -> str:
        proc = self._run("pull", "--rebase", check=False)
        if proc.returncode == 0:
            return (proc.stdout or "").strip()

        unmerged = self._run(
            "diff", "--name-only", "--diff-filter=U", check=False
        ).stdout.strip()
        rebase_in_progress = any(
            (self.path / ".git" / name).exists()
            for name in ("rebase-merge", "rebase-apply")
        )
        if unmerged or rebase_in_progress:
            self._run("rebase", "--abort", check=False)
            files = ", ".join(unmerged.splitlines()) or "(unknown)"
            raise GitConflictError(
                f"git pull --rebase conflict in: {files}; rebase aborted"
            )
        message = (proc.stderr or proc.stdout or "").strip()
        raise GitError(f"git pull --rebase failed: {message}")

    def commit_paths(self, paths: list[Path | str], message: str) -> bool:
        rel_paths = []
        for p in paths:
            path = Path(p)
            if path.is_absolute():
                try:
                    rel_paths.append(path.resolve().relative_to(self.path.resolve()).as_posix())
                except ValueError:
                    rel_paths.append(p.as_posix() if isinstance(p, Path) else str(p))
            else:
                rel_paths.append(path.as_posix())
        if not rel_paths:
            return False
        self._run("add", "-A", "--", *rel_paths)
        staged = self._run("diff", "--cached", "--quiet", check=False)
        if staged.returncode == 0:
            return False

        identity_args: list[str] = []
        if not self._run("config", "--get", "user.email", check=False).stdout.strip():
            identity_args += ["-c", "user.name=Nepatrix Studio", "-c", "user.email=studio@nepatrix.local"]
        proc = self._run(*identity_args, "commit", "-m", message, check=False)
        if proc.returncode != 0:
            # The commit may still have succeeded if the identity was unset; retry with fallback once.
            if not identity_args:
                proc = self._run(
                    "-c", "user.name=Nepatrix Studio", "-c", "user.email=studio@nepatrix.local",
                    "commit", "-m", message, check=False,
                )
            if proc.returncode != 0:
                raise GitError(f"git commit failed: {(proc.stderr or proc.stdout).strip()}")
        return True

    def push(self) -> str:
        proc = self._run("push", check=False)
        if proc.returncode != 0:
            message = (proc.stderr or proc.stdout or "").strip()
            raise GitError(f"git push failed: {message}")
        return (proc.stderr or proc.stdout or "").strip()

    def unpushed_count(self) -> int:
        proc = self._run("rev-list", "--count", "@{u}..HEAD", check=False)
        if proc.returncode == 0:
            try:
                return int(proc.stdout.strip() or "0")
            except ValueError:
                return 0
        # No upstream: count all commits on HEAD.
        proc = self._run("rev-list", "--count", "HEAD", check=False)
        if proc.returncode == 0:
            try:
                return int(proc.stdout.strip() or "0")
            except ValueError:
                return 0
        return 0

    def dirty_count(self) -> int:
        proc = self._run("status", "--porcelain", check=False)
        if proc.returncode != 0:
            return 0
        return len([line for line in proc.stdout.splitlines() if line.strip()])
