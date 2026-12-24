"""`studio` CLI (Typer)."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer

from .core.config import Config, ConfigError
from .core.index import IndexBuildError
from .core.schemas import SchemaValidationError
from .sync import engine
from .sync.hf import HFClient, HFError
from .sync.manifest import ManifestError
from .sync.git import GitConflictError, GitError

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Nepatrix Studio CLI — local-first content studio commands.",
)

ERRORS = (
    ConfigError,
    IndexBuildError,
    ManifestError,
    SchemaValidationError,
    GitConflictError,
    GitError,
    HFError,
    engine.SyncError,
)


def _fail(exc: Exception) -> None:
    typer.echo(f"Error: {exc}", err=True)
    raise typer.Exit(code=1)


def _load_config(ctx: typer.Context) -> Config:
    try:
        return Config.load(ctx.obj)
    except ConfigError as exc:
        _fail(exc)
        raise  # unreachable


def _make_hf(config: Config):
    if not config.hf_media:
        raise engine.SyncError("repos.hf_media is not configured in studio.toml")
    return HFClient(config.hf_media, config.hf_token, config.cache_dir)


def _human_bytes(n: int) -> str:
    value = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{n} B"


def _print_push(result: engine.PushResult) -> None:
    for sha in result.uploaded:
        typer.echo(f"pushed: {sha}")
    for sha in result.skipped_warm:
        typer.echo(f"already warm: {sha}")
    for sha in result.skipped_cold:
        typer.echo(f"already cold: {sha}")
    for sha, message in sorted(result.failed.items()):
        typer.echo(f"failed: {sha}: {message}", err=True)


def _print_offload(result: engine.OffloadResult) -> None:
    for sha in result.offloaded:
        typer.echo(f"offloaded: {sha}")
    for sha in result.already_cold:
        typer.echo(f"already cold: {sha}")
    for sha, message in sorted(result.failed.items()):
        typer.echo(f"failed: {sha}: {message}", err=True)


def _print_pull(result: engine.PullResult) -> None:
    for sha in result.restored:
        typer.echo(f"restored: {sha}")
    for sha in result.already_warm:
        typer.echo(f"already warm: {sha}")
    for sha in result.corrupt:
        typer.echo(f"corrupt: {sha}", err=True)
    for sha, message in sorted(result.failed.items()):
        if sha not in result.corrupt:
            typer.echo(f"failed: {sha}: {message}", err=True)


@app.callback()
def _callback(
    ctx: typer.Context,
    config: Optional[Path] = typer.Option(
        None,
        "--config",
        "-c",
        envvar="NEPATRIX_STUDIO_CONFIG",
        help="Path to studio.toml (default: ~/Nepatrix/studio.toml).",
    ),
) -> None:
    ctx.obj = config


@app.command()
def add(
    ctx: typer.Context,
    files: list[Path] = typer.Argument(
        ..., exists=True, dir_okay=False, readable=True, help="File(s) to add."
    ),
    dest: Optional[str] = typer.Option(
        None,
        "--dest",
        help="Destination path relative to media/ (single file only).",
    ),
    permission: str = typer.Option("own", "--permission", help="Rights permission."),
    licence: Optional[str] = typer.Option(None, "--licence", help="Licence."),
    ai_generated: bool = typer.Option(
        False, "--ai-generated", help="Mark as AI-generated."
    ),
    source_url: Optional[str] = typer.Option(None, "--source-url", help="Source URL."),
    no_push: bool = typer.Option(
        False, "--no-push", help="Skip auto-push even if ingest_auto_push=true."
    ),
) -> None:
    """Hash, probe and add file(s) to the local media manifest."""
    try:
        config = _load_config(ctx)
        if dest and len(files) > 1:
            raise engine.SyncError("--dest can only be used with a single file")
        rights = {
            "permission": permission or None,
            "licence": licence or None,
            "ai_generated": ai_generated,
            "source_url": source_url or None,
        }
        new_entries = []
        for source in files:
            result = engine.add_file(
                config,
                source,
                dest=dest if len(files) == 1 else None,
                rights=rights,
            )
            sha = result.entry["sha256"]
            if result.created:
                typer.echo(f"added: {result.entry['path']} ({sha[:12]}…)")
                new_entries.append(result.entry)
            else:
                typer.echo(
                    f"already tracked: {result.entry['path']} ({sha[:12]}…, state={result.entry['state']})"
                )

        if (
            new_entries
            and config.sync.ingest_auto_push
            and not no_push
            and not config.dry_run
        ):
            hf = _make_hf(config)
            push_result = engine.push_entries(config, new_entries, hf)
            _print_push(push_result)
            if push_result.failed:
                raise typer.Exit(code=1)
        elif new_entries and config.dry_run:
            typer.echo("RUN_MODE=dry_run: skipped auto-push")
    except typer.Exit:
        raise
    except ERRORS as exc:
        _fail(exc)


@app.command()
def push(ctx: typer.Context, target: str = typer.Argument(...)) -> None:
    """Push local blob(s) to Hugging Face, verify, and mark warm."""
    try:
        config = _load_config(ctx)
        hf = _make_hf(config)
        entries = engine.resolve_entries(config, target)
        result = engine.push_entries(config, entries, hf)
        _print_push(result)
        if result.failed:
            raise typer.Exit(code=1)
    except typer.Exit:
        raise
    except ERRORS as exc:
        _fail(exc)


@app.command()
def pull(ctx: typer.Context, target: str = typer.Argument(...)) -> None:
    """Download blob(s) from Hugging Face, verify sha256, and restore locally."""
    try:
        config = _load_config(ctx)
        hf = _make_hf(config)
        entries = engine.resolve_entries(config, target)
        result = engine.pull_entries(config, entries, hf)
        _print_pull(result)
        if result.failed:
            raise typer.Exit(code=1)
    except typer.Exit:
        raise
    except ERRORS as exc:
        _fail(exc)


@app.command()
def offload(ctx: typer.Context, target: str = typer.Argument(...)) -> None:
    """Push/verify then delete local copy and mark cold (refuses pinned/locked)."""
    try:
        config = _load_config(ctx)
        hf = _make_hf(config)
        entries = engine.resolve_entries(config, target)
        result = engine.offload_entries(config, entries, hf)
        _print_offload(result)
        if result.failed:
            raise typer.Exit(code=1)
    except typer.Exit:
        raise
    except ERRORS as exc:
        _fail(exc)


@app.command()
def pin(ctx: typer.Context, target: str = typer.Argument(...)) -> None:
    """Pin blob(s) so offload/auto-offload excludes them."""
    try:
        config = _load_config(ctx)
        entries = engine.resolve_entries(config, target)
        result = engine.pin_entries(config, entries, True)
        typer.echo(f"pinned {len(result.changed)} blob(s)")
    except typer.Exit:
        raise
    except ERRORS as exc:
        _fail(exc)


@app.command()
def unpin(ctx: typer.Context, target: str = typer.Argument(...)) -> None:
    """Remove pin from blob(s)."""
    try:
        config = _load_config(ctx)
        entries = engine.resolve_entries(config, target)
        result = engine.pin_entries(config, entries, False)
        typer.echo(f"unpinned {len(result.changed)} blob(s)")
    except typer.Exit:
        raise
    except ERRORS as exc:
        _fail(exc)


@app.command()
def lock(
    ctx: typer.Context,
    target: str = typer.Argument(...),
    by: Optional[str] = typer.Option(None, "--by", help="Lock owner label."),
) -> None:
    """Mark blob path(s) as being edited."""
    try:
        config = _load_config(ctx)
        entries = engine.resolve_entries(config, target)
        result = engine.lock_entries(config, entries, True, owner=by)
        typer.echo(f"locked {len(result.changed)} blob(s)")
    except typer.Exit:
        raise
    except ERRORS as exc:
        _fail(exc)


@app.command()
def unlock(ctx: typer.Context, target: str = typer.Argument(...)) -> None:
    """Clear lock on blob path(s)."""
    try:
        config = _load_config(ctx)
        entries = engine.resolve_entries(config, target)
        result = engine.lock_entries(config, entries, False)
        typer.echo(f"unlocked {len(result.changed)} blob(s)")
    except typer.Exit:
        raise
    except ERRORS as exc:
        _fail(exc)


@app.command()
def status(ctx: typer.Context) -> None:
    """Show storage states, local changes, disk usage, and unpushed commits."""
    try:
        config = _load_config(ctx)
        report = engine.status_report(config)
        rows = report["entries"]
        headers = ("PATH", "STATE", "LOCAL", "PIN", "LOCK", "SIZE")
        table_rows = []
        for row in rows:
            if row["changed"]:
                local = "changed"
            elif row["local_exists"]:
                local = "ok"
            elif row["missing_local"]:
                local = "MISSING"
            else:
                local = "-"
            table_rows.append(
                (
                    row["path"],
                    row["state"],
                    local,
                    "yes" if row["pinned"] else "-",
                    row["locked_by"] or "-",
                    _human_bytes(int(row["size"])),
                )
            )
        widths = [len(h) for h in headers]
        for r in table_rows:
            for i, cell in enumerate(r):
                widths[i] = max(widths[i], len(str(cell)))
        typer.echo("  ".join(h.ljust(widths[i]) for i, h in enumerate(headers)))
        typer.echo("  ".join("-" * widths[i] for i in range(len(headers))))
        for r in table_rows:
            typer.echo("  ".join(str(cell).ljust(widths[i]) for i, cell in enumerate(r)))

        s = report["summary"]
        typer.echo("")
        typer.echo(
            f"Entries: {s['entries']} | local-only: {s['local_only']} | warm: {s['warm']} "
            f"| cold: {s['cold']} | changed: {s['changed']} | missing-local: {s['missing_local']} "
            f"| corrupt: {s['corrupt']}"
        )
        typer.echo(
            f"Disk: {_human_bytes(s['disk_usage_bytes'])} media, "
            f"{_human_bytes(s['cache_usage_bytes'])} cache | "
            f"unpushed commits: {s['unpushed_commits']} | dirty files: {s['dirty_files']}"
        )
    except typer.Exit:
        raise
    except ERRORS as exc:
        _fail(exc)


@app.command()
def sync(ctx: typer.Context) -> None:
    """Pull --rebase data repo, reindex, then push."""
    try:
        config = _load_config(ctx)
        result = engine.sync_data(config)
        if result.pulled_output:
            typer.echo(result.pulled_output)
        typer.echo(
            f"synced: {result.entries} manifest entr(ies), "
            f"{result.results} result(s) present"
        )
    except typer.Exit:
        raise
    except ERRORS as exc:
        _fail(exc)


@app.command()
def reindex(ctx: typer.Context) -> None:
    """Rebuild the SQLite index from data-repo files."""
    try:
        config = _load_config(ctx)
        info = engine.reindex(config)
        typer.echo(
            f"indexed: {info['entries']} asset(s), {info['stories']} story(ies), "
            f"{info['jobs']} job(s), {info['results']} result(s)"
        )
        if info["by_state"]:
            states = ", ".join(
                f"{k}={v}" for k, v in sorted(info["by_state"].items())
            )
            typer.echo(f"states: {states}")
        typer.echo(f"SQLite index: {info['index_path']}")
    except typer.Exit:
        raise
    except ERRORS as exc:
        _fail(exc)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
