import io

import pytest
from PIL import Image

from audiobook.config import Settings
from audiobook.cover import SIZE, find_cover, prepare_cover
from audiobook.errors import BookReadError
from audiobook.readers import load_book


def picture(width, height, fmt="JPEG", color=(200, 30, 30), orientation=None) -> bytes:
    image = Image.new("RGB", (width, height), color)
    out = io.BytesIO()
    if orientation:
        exif = Image.Exif()
        exif[0x0112] = orientation
        image.save(out, format=fmt, exif=exif)
    else:
        image.save(out, format=fmt)
    return out.getvalue()


def test_a_portrait_photo_becomes_a_centered_square_jpeg():
    data = prepare_cover(picture(3000, 4000))
    image = Image.open(io.BytesIO(data))
    assert image.format == "JPEG" and image.size == (SIZE, SIZE)


def test_small_and_png_pictures_are_brought_to_the_same_size():
    for source in (picture(300, 200), picture(5000, 5000, "PNG")):
        image = Image.open(io.BytesIO(prepare_cover(source)))
        assert image.format == "JPEG" and image.size == (SIZE, SIZE)


def test_the_crop_is_taken_from_the_middle():
    image = Image.new("RGB", (400, 1000), (255, 255, 255))
    image.paste((0, 0, 255), (0, 300, 400, 700))  # a blue band in the middle third of a tall picture
    out = io.BytesIO()
    image.save(out, format="PNG")
    result = Image.open(io.BytesIO(prepare_cover(out.getvalue())))
    assert result.getpixel((SIZE // 2, SIZE // 2))[2] > 200 and result.getpixel((SIZE // 2, 5))[0] < 100  # blue, not white


def test_iphone_rotation_is_applied():
    # stored as 400 wide x 200 high with "rotate 90" in the metadata: it is really 200 wide x 400 high
    source = picture(400, 200, orientation=6)
    with_rotation = Image.open(io.BytesIO(prepare_cover(source)))
    assert with_rotation.size == (SIZE, SIZE)
    left_half = Image.new("RGB", (400, 200), (255, 0, 0))
    left_half.paste((0, 0, 255), (200, 0, 400, 200))  # left red, right blue; rotating 90 turns that into top / bottom
    out = io.BytesIO()
    exif = Image.Exif()
    exif[0x0112] = 6
    left_half.save(out, format="JPEG", quality=100, exif=exif)
    result = Image.open(io.BytesIO(prepare_cover(out.getvalue())))
    top, bottom = result.getpixel((SIZE // 2, 100)), result.getpixel((SIZE // 2, SIZE - 100))
    assert top[0] > 150 and bottom[2] > 150  # red on top, blue at the bottom


def test_something_that_is_not_a_picture_is_explained():
    with pytest.raises(BookReadError, match="Cannot read my photo.jpg as a picture"):
        prepare_cover(b"this is not an image", "my photo.jpg")


def test_find_cover_prefers_the_book_name_then_cover(tmp_path):
    book = tmp_path / "Kitap.epub"
    book.write_bytes(b"x")
    assert find_cover(book) is None
    (tmp_path / "cover.png").write_bytes(picture(10, 10, "PNG"))
    assert find_cover(book).name == "cover.png"
    (tmp_path / "Kitap.jpg").write_bytes(picture(10, 10))
    assert find_cover(book).name == "Kitap.jpg"


def test_a_picture_next_to_the_book_replaces_the_cover_inside_it(sample_epub, tmp_path):
    before = load_book(sample_epub, Settings(), tmp_path / "text_a")
    (sample_epub.parent / "cover.jpg").write_bytes(picture(1200, 1800, color=(10, 120, 10)))
    after = load_book(sample_epub, Settings(), tmp_path / "text_b")
    assert before.cover != after.cover
    assert Image.open(io.BytesIO(after.cover)).size == (SIZE, SIZE)
