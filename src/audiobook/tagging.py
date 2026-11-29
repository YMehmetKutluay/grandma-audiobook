"""ID3 tags for the generated MP3 files."""

from __future__ import annotations

from pathlib import Path

from mutagen.id3 import APIC, ID3, TALB, TIT2, TPE1, TPE2, TRCK, ID3NoHeaderError


def image_mime(image: bytes) -> str:
    if image.startswith(b"\x89PNG"):
        return "image/png"
    if image.startswith(b"GIF8"):
        return "image/gif"
    return "image/jpeg"


def tag_mp3(
    path: Path,
    title: str,
    album: str,
    artist: str,
    track: int,
    total_tracks: int,
    cover: bytes | None = None,
) -> None:
    try:
        tags = ID3(path)
    except ID3NoHeaderError:
        tags = ID3()
    tags.delall("APIC")
    tags.add(TIT2(encoding=3, text=title))
    tags.add(TALB(encoding=3, text=album))
    if artist:
        tags.add(TPE1(encoding=3, text=artist))
        tags.add(TPE2(encoding=3, text=artist))
    tags.add(TRCK(encoding=3, text=f"{track}/{total_tracks}"))
    if cover:
        tags.add(APIC(encoding=3, mime=image_mime(cover), type=3, desc="Cover", data=cover))
    tags.save(path, v2_version=3)
