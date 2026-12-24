from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

import studio.cli as cli_module
from studio.cli import app
from studio.sync.manifest import load_entry

runner = CliRunner()


def invoke(workspace, *args: str):
    return runner.invoke(app, ["--config", str(workspace.config_path), *args])


def make_source(workspace, name: str = "clip.mp4", content: bytes = b"cli clip") -> Path:
    path = workspace.tmp / "incoming" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def enable_auto_push(workspace) -> None:
    text = workspace.config_path.read_text(encoding="utf-8")
    workspace.config_path.write_text(
        text.replace("ingest_auto_push = false", "ingest_auto_push = true"),
        encoding="utf-8",
    )


def test_help_lists_all_t0_2_commands():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0, result.output
    for command in (
        "add",
        "push",
        "pull",
        "offload",
        "pin",
        "unpin",
        "lock",
        "unlock",
        "status",
        "sync",
        "reindex",
    ):
        assert command in result.output


def test_add_and_status(workspace):
    source = make_source(workspace)
    res = invoke(workspace, "add", str(source), "--dest", "stories/s1/raw/clip.mp4")
    assert res.exit_code == 0, res.output
    assert "added:" in res.output
    assert (workspace.media / "stories" / "s1" / "raw" / "clip.mp4").is_file()
    db_path = workspace.root / ".studio" / "index.sqlite"
    assert not db_path.exists()

    res = invoke(workspace, "status")
    assert res.exit_code == 0, res.output
    assert "stories/s1/raw/clip.mp4" in res.output
    assert "local" in res.output
    assert "Entries: 1" in res.output
    assert "local-only: 1" in res.output
    assert "unpushed commits: 0" in res.output
    assert db_path.is_file()


def test_reindex_invalid_data_exits_nonzero(workspace):
    source = make_source(workspace)
    assert invoke(workspace, "add", str(source)).exit_code == 0
    bad = workspace.data / "stories" / "broken" / "story.json"
    bad.parent.mkdir(parents=True)
    bad.write_text("{not json", encoding="utf-8")

    res = invoke(workspace, "reindex")
    assert res.exit_code == 1
    assert "Error:" in res.output
    assert not (workspace.root / ".studio" / "index.sqlite").exists()


def test_add_same_file_again_reports_already_tracked(workspace):
    source = make_source(workspace)
    assert invoke(workspace, "add", str(source)).exit_code == 0
    res = invoke(workspace, "add", str(source))
    assert res.exit_code == 0
    assert "already tracked:" in res.output


def test_add_auto_push_only_ingest_auto_push_true(workspace, fake_hf, monkeypatch):
    enable_auto_push(workspace)
    monkeypatch.setattr(cli_module, "_make_hf", lambda config: fake_hf)
    source = make_source(workspace)
    res = invoke(workspace, "add", str(source))
    assert res.exit_code == 0, res.output
    assert "pushed:" in res.output
    assert len(fake_hf.upload_calls) == 1
    entries = list((workspace.data / "manifest").glob("*/*.json"))
    assert len(entries) == 1
    entry = load_entry(workspace.data, entries[0].stem)
    assert entry["state"] == "warm"


def test_add_no_push_flag_overrides_auto_push(workspace, fake_hf, monkeypatch):
    enable_auto_push(workspace)
    monkeypatch.setattr(cli_module, "_make_hf", lambda config: fake_hf)
    source = make_source(workspace)
    res = invoke(workspace, "add", str(source), "--no-push")
    assert res.exit_code == 0, res.output
    assert fake_hf.upload_calls == []


def test_add_auto_push_dry_run_skips_upload(workspace, fake_hf, monkeypatch):
    enable_auto_push(workspace)
    monkeypatch.setattr(cli_module, "_make_hf", lambda config: fake_hf)
    monkeypatch.setenv("RUN_MODE", "dry_run")
    source = make_source(workspace)
    res = invoke(workspace, "add", str(source))
    assert res.exit_code == 0, res.output
    assert "dry_run" in res.output
    assert fake_hf.upload_calls == []


def test_add_auto_push_failure_keeps_local_file(workspace, fake_hf, monkeypatch):
    enable_auto_push(workspace)
    fake_hf.fail_upload = True
    monkeypatch.setattr(cli_module, "_make_hf", lambda config: fake_hf)
    source = make_source(workspace)
    res = invoke(workspace, "add", str(source))
    assert res.exit_code == 1
    entries = list((workspace.data / "manifest").glob("*/*.json"))
    entry = load_entry(workspace.data, entries[0].stem)
    assert entry["state"] == "local"
    assert (workspace.media / entry["path"]).is_file()


def test_push_offload_pull_cli_flow(workspace, fake_hf, monkeypatch):
    monkeypatch.setattr(cli_module, "_make_hf", lambda config: fake_hf)
    source = make_source(workspace)
    assert invoke(workspace, "add", str(source), "--dest", "stories/s1/raw/clip.mp4").exit_code == 0
    target = "stories/s1/raw/clip.mp4"

    res = invoke(workspace, "push", target)
    assert res.exit_code == 0, res.output
    assert "pushed:" in res.output
    assert "already warm" in invoke(workspace, "push", target).output

    res = invoke(workspace, "offload", target)
    assert res.exit_code == 0, res.output
    assert "offloaded:" in res.output
    assert not (workspace.media / target).exists()

    res = invoke(workspace, "pull", target)
    assert res.exit_code == 0, res.output
    assert "restored:" in res.output
    assert (workspace.media / target).read_bytes() == b"cli clip"

    res = invoke(workspace, "offload", target)
    assert res.exit_code == 0
    res = invoke(workspace, "offload", target)
    assert res.exit_code == 0
    assert "already cold" in res.output


def test_push_failure_exit_code(workspace, fake_hf, monkeypatch):
    monkeypatch.setattr(cli_module, "_make_hf", lambda config: fake_hf)
    source = make_source(workspace)
    assert invoke(workspace, "add", str(source)).exit_code == 0
    fake_hf.fail_upload = True
    res = invoke(workspace, "push", source.name)
    assert res.exit_code == 1
    assert "Error:" in res.output or "failed:" in res.output


def test_pin_unpin_lock_unlock_cli(workspace):
    source = make_source(workspace)
    assert invoke(workspace, "add", str(source)).exit_code == 0
    target = source.name

    res = invoke(workspace, "pin", target)
    assert res.exit_code == 0, res.output
    assert "pinned 1 blob(s)" in res.output
    res = invoke(workspace, "unpin", target)
    assert res.exit_code == 0
    assert "unpinned 1 blob(s)" in res.output

    res = invoke(workspace, "lock", target, "--by", "rohan")
    assert res.exit_code == 0, res.output
    assert "locked 1 blob(s)" in res.output
    res = invoke(workspace, "lock", target, "--by", "someone-else")
    assert res.exit_code == 1
    res = invoke(workspace, "unlock", target)
    assert res.exit_code == 0
    assert "unlocked 1 blob(s)" in res.output
    res = invoke(workspace, "unlock", target)
    assert res.exit_code == 0


def test_offload_refusal_exit_code(workspace, fake_hf, monkeypatch):
    monkeypatch.setattr(cli_module, "_make_hf", lambda config: fake_hf)
    source = make_source(workspace)
    assert invoke(workspace, "add", str(source)).exit_code == 0
    assert invoke(workspace, "pin", source.name).exit_code == 0
    res = invoke(workspace, "offload", source.name)
    assert res.exit_code == 1
    assert "Refusing" in res.output
    assert (workspace.media / source.name).is_file()


def test_sync_and_reindex_cli(workspace, fake_hf, monkeypatch):
    monkeypatch.setattr(cli_module, "_make_hf", lambda config: fake_hf)
    source = make_source(workspace)
    assert invoke(workspace, "add", str(source)).exit_code == 0
    assert invoke(workspace, "push", source.name).exit_code == 0

    res = invoke(workspace, "reindex")
    assert res.exit_code == 0, res.output
    assert "indexed: 1 asset(s), 0 story(ies), 0 job(s), 0 result(s)" in res.output
    assert "SQLite index:" in res.output

    res = invoke(workspace, "sync")
    assert res.exit_code == 0, res.output
    assert "synced: 1 manifest entr(ies)" in res.output
    assert workspace.git.unpushed_count() == 0
    assert (workspace.root / ".studio" / "index.sqlite").is_file()


def test_missing_config_returns_error(tmp_path):
    res = runner.invoke(app, ["--config", str(tmp_path / "nope.toml"), "status"])
    assert res.exit_code == 1
    assert "Config file not found" in res.output
