# Note: no "from __future__ import annotations" here. Typer reads the option types from the real annotations.
"""The `publish` and `unpublish` commands. Registered from audiobook/cli.py with one call."""

import os
from pathlib import Path
from typing import Annotated

import typer

from ..errors import ConfigError
from ..readers import load_book
from .publisher import current_show_id, publish as publish_book, unpublish as unpublish_book
from .storage import S3Config, S3Storage


def register(app: typer.Typer, shared) -> None:
    """`shared` carries the helpers and option types that every command of the tool uses."""

    @app.command()
    @shared.handle_errors
    def publish(
        book: shared.BookArg,
        label: Annotated[
            str, typer.Option(help="Text added to the show title, e.g. v2. Use it together with --new-feed.")
        ] = "",
        new_feed: Annotated[
            bool,
            typer.Option("--new-feed", help="Create a second show with a new address instead of updating the current one."),
        ] = False,
        dry_run: Annotated[
            bool, typer.Option("--dry-run", help="Only write the feed files to output/<book>/podcast/. Upload nothing.")
        ] = False,
        output: shared.OutputOpt = Path("output"),
        config: shared.ConfigOpt = None,
        verbose: shared.VerboseOpt = False,
    ) -> None:
        """Publish a built book as a private podcast that Apple Podcasts can follow."""
        settings, _entries, _signature, out_dir = shared.context(book, output, config, None, {})
        shared.setup_logging(out_dir / "build.log", verbose)
        loaded = load_book(book, settings, out_dir / "text")

        if dry_run:
            storage = None
            base_url = os.environ.get("PUBLIC_BASE_URL", "").strip() or "https://example.invalid"
        else:
            storage_config = S3Config.from_env()
            storage = S3Storage(storage_config)
            base_url = storage_config.public_base_url
            if base_url.startswith("http://"):
                typer.secho("Warning: PUBLIC_BASE_URL is not https. Apple Podcasts on an iPhone expects https.", fg=typer.colors.YELLOW)

        def on_upload(done: int, total: int, name: str) -> None:
            typer.echo(f"  uploading {done}/{total}: {name}")

        result = publish_book(
            loaded, out_dir, book.stem, base_url, storage, label=label, new_feed=new_feed, dry_run=dry_run, on_upload=on_upload
        )

        if result.not_built:
            numbers = ", ".join(str(n) for n in result.not_built)
            typer.secho(f"Chapters not built yet, so not included: {numbers}. Run 'build' first to add them.", fg=typer.colors.YELLOW)
        if result.dry_run:
            typer.echo(f"\nDry run: {result.episodes} episodes. Nothing was uploaded.")
            typer.echo(f"Feed files written to {result.local_dir} (the address below is only a preview).")
        else:
            typer.echo(
                f"\nPublished {result.episodes} episodes: {len(result.uploaded)} uploaded, "
                f"{result.already_there} already there."
            )
            if result.deleted:
                typer.echo(f"Removed {len(result.deleted)} outdated file(s) from the storage.")
        typer.echo("\nLink to send (open it on the phone, then tap the big button for that phone):")
        typer.echo(f"  {result.page_url}")
        typer.echo("\nFeed address (for a podcast app that asks for one, e.g. on an iPhone: Podcasts > Library > ... > Follow a Show by URL):")
        typer.echo(f"  {result.feed_url}")
        typer.echo("\nKeep these addresses private: anyone who has them can listen.")

    @app.command()
    @shared.handle_errors
    def unpublish(
        book: shared.BookArg,
        all_feeds: Annotated[
            bool, typer.Option("--all", help="Remove every published show of this book, not only the latest.")
        ] = False,
        yes: Annotated[bool, typer.Option("--yes", help="Do not ask for confirmation.")] = False,
        output: shared.OutputOpt = Path("output"),
        config: shared.ConfigOpt = None,
        verbose: shared.VerboseOpt = False,
    ) -> None:
        """Delete a published show from the storage service. Your local MP3 files are not touched."""
        _settings, _entries, _signature, out_dir = shared.context(book, output, config, None, {})
        shared.setup_logging(out_dir / "build.log", verbose)
        show_id = current_show_id(out_dir)
        if show_id is None:
            raise ConfigError("This book has not been published from this computer.")
        scope = "ALL published shows" if all_feeds else f"the show '{show_id}'"
        if not yes and not typer.confirm(f"Delete {scope} of this book from the storage? Her app will lose it."):
            typer.echo("Nothing deleted.")
            raise typer.Exit()
        deleted = unpublish_book(out_dir, S3Storage(S3Config.from_env()), all_feeds=all_feeds)
        typer.echo(f"Deleted {len(deleted)} file(s) from the storage.")
