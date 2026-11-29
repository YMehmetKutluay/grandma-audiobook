"""Turn a built book into a podcast show on the storage service.

Reads output/<book>/state.json (written by `build`) to know which MP3 belongs to which chapter and whether a chapter
changed. Everything is addressed under a secret folder name, so only people who have the link can find it.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from mutagen.mp3 import MP3

from ..errors import AudiobookError
from ..model import Book
from ..naming import chapter_title
from ..tagging import image_mime
from .feed import Episode, Show, build_feed, build_page
from .storage import Storage

_LONG_CACHE = "public, max-age=31536000, immutable"  # file names contain a content fingerprint, so they never change
_NO_CACHE = "no-cache"
_BACKDATE_DAYS = 90  # episodes are dated in the past so apps never hide them as "future" releases


class PublishError(AudiobookError):
    pass


@dataclass
class PublishResult:
    show_id: str
    feed_url: str
    page_url: str
    episodes: int
    uploaded: list[str] = field(default_factory=list)
    already_there: int = 0
    deleted: list[str] = field(default_factory=list)
    not_built: list[int] = field(default_factory=list)
    dry_run: bool = False
    local_dir: Path | None = None


# --- local record of what has been published --------------------------------------------------


def _publish_file(out_dir: Path) -> Path:
    return out_dir / "publish.json"


def _load_feeds(out_dir: Path) -> list[dict]:
    try:
        return json.loads(_publish_file(out_dir).read_text(encoding="utf-8")).get("feeds", [])
    except (OSError, json.JSONDecodeError):
        return []


def _save_feeds(out_dir: Path, feeds: list[dict]) -> None:
    path = _publish_file(out_dir)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"feeds": feeds}, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _ascii_slug(text: str, limit: int = 30) -> str:
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", folded.lower()).strip("-")[:limit].strip("-")
    return slug or "book"


def _new_feed(book_name: str, label: str) -> dict:
    return {
        "show_id": f"{_ascii_slug(book_name)}-{secrets.token_urlsafe(12)}",  # the unguessable part of the address
        "created": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "label": label,
    }


# --- building the episodes ---------------------------------------------------------------------


def _episodes(
    book: Book, out_dir: Path, show_id: str, base_url: str, created: datetime
) -> tuple[list[Episode], dict[str, Path], list[int]]:
    """Return (episodes, {remote key: local file}, chapters that have not been built yet)."""
    try:
        state = json.loads((out_dir / "state.json").read_text(encoding="utf-8")).get("chapters", {})
    except (OSError, json.JSONDecodeError):
        state = {}
    base_date = created - timedelta(days=_BACKDATE_DAYS)

    episodes: list[Episode] = []
    files: dict[str, Path] = {}
    not_built: list[int] = []
    for chapter in book.chapters:
        entry = state.get(str(chapter.index))
        names = entry["files"] if entry else []
        paths = [out_dir / "mp3" / name for name in names]
        if not entry or not names or not all(p.is_file() for p in paths):
            not_built.append(chapter.index)
            continue
        fingerprint = entry["fingerprint"][:8]
        title = chapter_title(chapter.index, chapter.title)
        for part_no, path in enumerate(paths, start=1):
            part_suffix = f"-p{part_no}" if len(paths) > 1 else ""
            remote_name = f"{chapter.index:03d}-{fingerprint}{part_suffix}.mp3"
            key = f"{show_id}/{remote_name}"
            number = len(episodes) + 1
            episodes.append(
                Episode(
                    number=number,
                    title=title if len(paths) == 1 else f"{title} ({part_no}/{len(paths)})",
                    url=f"{base_url}/{key}",
                    size_bytes=path.stat().st_size,
                    duration_seconds=round(MP3(path).info.length),
                    # A changed chapter gets a new fingerprint, so apps see it as a new episode.
                    guid=f"{show_id}-{chapter.index:03d}-{fingerprint}{part_suffix}",
                    published=base_date + timedelta(hours=number),
                )
            )
            files[key] = path
    return episodes, files, not_built


# --- publish / unpublish ---------------------------------------------------------------------------


def publish(
    book: Book,
    out_dir: Path,
    book_name: str,
    base_url: str,
    storage: Storage | None,
    label: str = "",
    new_feed: bool = False,
    dry_run: bool = False,
    on_upload: Callable[[int, int, str], None] | None = None,
) -> PublishResult:
    """Upload new files and the feed. With dry_run=True nothing is sent; the feed is only written locally."""
    if storage is None and not dry_run:
        raise PublishError("No storage configured.")
    base_url = base_url.rstrip("/")

    feeds = _load_feeds(out_dir)
    if new_feed or not feeds:
        feeds.append(_new_feed(book_name, label))
    elif label:
        feeds[-1]["label"] = label
    current = feeds[-1]
    show_id = current["show_id"]
    created = datetime.fromisoformat(current["created"])

    episodes, files, not_built = _episodes(book, out_dir, show_id, base_url, created)
    if not episodes:
        raise PublishError("There is no finished audio to publish yet. Run 'build' for this book first.")

    local_dir = out_dir / "podcast"
    local_dir.mkdir(parents=True, exist_ok=True)

    image_url = None
    cover_key = None
    if book.cover:
        ext = {"image/png": "png", "image/gif": "gif"}.get(image_mime(book.cover), "jpg")
        cover_name = f"cover-{hashlib.sha256(book.cover).hexdigest()[:8]}.{ext}"
        cover_key = f"{show_id}/{cover_name}"
        image_url = f"{base_url}/{cover_key}"
        (local_dir / cover_name).write_bytes(book.cover)

    title = book.title + (f" ({current['label']})" if current.get("label") else "")
    show = Show(
        title=title,
        author=book.author,
        description=f"{title}" + (f" - {book.author}" if book.author else "") + ". Private audiobook for personal listening.",
        feed_url=f"{base_url}/{show_id}/feed.xml",
        page_url=f"{base_url}/{show_id}/index.html",
        image_url=image_url,
    )
    feed_xml = build_feed(show, episodes)
    page_html = build_page(show)
    (local_dir / "feed.xml").write_bytes(feed_xml)
    (local_dir / "index.html").write_bytes(page_html)

    result = PublishResult(
        show_id=show_id,
        feed_url=show.feed_url,
        page_url=show.page_url,
        episodes=len(episodes),
        not_built=not_built,
        dry_run=dry_run,
        local_dir=local_dir,
    )
    if dry_run:
        # Nothing is sent and publish.json is not written, so a dry run never "uses up" the secret address.
        return result

    assert storage is not None
    pending = [(key, path) for key, path in files.items() if not storage.exists(key, path.stat().st_size)]
    result.already_there = len(files) - len(pending)
    for done, (key, path) in enumerate(pending, start=1):
        if on_upload:
            on_upload(done, len(pending), key.split("/", 1)[1])
        storage.upload_file(path, key, "audio/mpeg", _LONG_CACHE)
        result.uploaded.append(key)
    if cover_key and not storage.exists(cover_key, len(book.cover or b"")):
        storage.put_bytes(book.cover or b"", cover_key, image_mime(book.cover or b""), _LONG_CACHE)

    # The feed goes last, so it never points at a file that is not there yet.
    storage.put_bytes(feed_xml, f"{show_id}/feed.xml", "application/rss+xml; charset=utf-8", _NO_CACHE)
    storage.put_bytes(page_html, f"{show_id}/index.html", "text/html; charset=utf-8", _NO_CACHE)
    _save_feeds(out_dir, feeds)

    wanted = set(files) | {f"{show_id}/feed.xml", f"{show_id}/index.html"} | ({cover_key} if cover_key else set())
    stale = [key for key in storage.list_keys(f"{show_id}/") if key not in wanted]
    if stale:
        storage.delete_keys(stale)
        result.deleted = stale
    return result


def unpublish(out_dir: Path, storage: Storage, all_feeds: bool = False) -> list[str]:
    """Delete the current show (or every show of this book) from the storage service. Returns the deleted keys."""
    feeds = _load_feeds(out_dir)
    if not feeds:
        raise PublishError("This book has not been published from this computer.")
    targets = feeds if all_feeds else feeds[-1:]
    deleted: list[str] = []
    for feed in targets:
        keys = storage.list_keys(f"{feed['show_id']}/")
        storage.delete_keys(keys)
        deleted.extend(keys)
    _save_feeds(out_dir, feeds[: len(feeds) - len(targets)])
    return deleted


def current_show_id(out_dir: Path) -> str | None:
    feeds = _load_feeds(out_dir)
    return feeds[-1]["show_id"] if feeds else None
