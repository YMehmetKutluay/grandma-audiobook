"""A cover photo of your own, for the podcast app and the MP3 files.

Put an image next to the book, with the same name as the book or called "cover":

    books/Aldous Huxley - Cesur Yeni Dünya.jpg      (or .jpeg / .png)
    books/cover.jpg

It replaces the cover found inside the book (if any). The image is turned into what Apple Podcasts asks for:
a square JPEG between 1400 and 3000 pixels. Photos from an iPhone are rotated the right way up first.
"""
from __future__ import annotations

import io
from pathlib import Path

from .errors import BookReadError

SUFFIXES = (".jpg", ".jpeg", ".png")
SIZE = 2000  # pixels per side. Apple asks for 1400 to 3000; this stays sharp on a big screen and downloads quickly.


def find_cover(book_path: Path) -> Path | None:
    """The cover image next to the book: '<book name>.jpg' first, then 'cover.jpg' (also .jpeg and .png)."""
    for stem in (book_path.stem, "cover"):
        for suffix in SUFFIXES:
            for candidate in (book_path.with_name(stem + suffix), book_path.with_name(stem + suffix.upper())):
                if candidate.is_file():
                    return candidate
    return None


def prepare_cover(data: bytes, name: str = "the cover image") -> bytes:
    """Crop to a centered square, resize to SIZE pixels and return JPEG bytes."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        image = Image.open(io.BytesIO(data))
        image = ImageOps.exif_transpose(image)  # an iPhone photo stores "rotate me" instead of rotating the pixels
        image = image.convert("RGB")
    except (UnidentifiedImageError, OSError) as exc:
        raise BookReadError(f"Cannot read {name} as a picture. Use a JPEG or PNG file. ({exc})") from exc
    width, height = image.size
    side = min(width, height)
    left, top = (width - side) // 2, (height - side) // 2
    image = image.crop((left, top, left + side, top + side))
    if side != SIZE:
        image = image.resize((SIZE, SIZE), Image.LANCZOS)
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=88, optimize=True)
    return out.getvalue()


def load_cover(book_path: Path) -> bytes | None:
    """The prepared cover image for this book, or None when there is no image next to it."""
    path = find_cover(book_path)
    if path is None:
        return None
    return prepare_cover(path.read_bytes(), path.name)
