import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

import pytest
from typer.testing import CliRunner

from audiobook.cli import app
from audiobook.errors import ConfigError
from audiobook.publish.feed import ITUNES_NS, Episode, Show, antennapod_url, build_feed, build_page, podcast_scheme_url
from audiobook.publish.publisher import PublishError, publish, unpublish
from audiobook.publish.storage import MemoryStorage, S3Config
from test_pipeline import make_book, make_pipeline

BASE = "https://files.example.com"
JPEG = b"\xff\xd8\xff\xe0" + b"fake jpeg bytes" * 20
NS = {"itunes": ITUNES_NS}


def built(tmp_path, texts=None, cover=JPEG, selected=None, **settings):
    book = make_book(texts)
    book.cover = cover
    pipeline, _ = make_pipeline(tmp_path, **settings)
    pipeline.build(book, selected)
    return book


def feed_of(storage, show_id):
    return ET.fromstring(storage.objects[f"{show_id}/feed.xml"])


def items_of(storage, show_id):
    return feed_of(storage, show_id).findall("./channel/item")


# --- feed ----------------------------------------------------------------------------------------


def test_feed_structure_and_escaping():
    show = Show("Küçük & <Prens>", "Yazar Adı", "Açıklama", f"{BASE}/x/feed.xml", f"{BASE}/x/index.html", f"{BASE}/x/c.jpg")
    when = datetime(2026, 1, 1, tzinfo=timezone.utc)
    episodes = [
        Episode(2, "İkinci Bölüm", f"{BASE}/x/002.mp3", 2000, 61, "g2", when),
        Episode(1, "Giriş & Önsöz", f"{BASE}/x/001.mp3", 1000, 30, "g1", when),
    ]
    root = ET.fromstring(build_feed(show, episodes))
    channel = root.find("channel")
    assert channel.findtext("title") == "Küçük & <Prens>"
    assert channel.findtext("itunes:type", namespaces=NS) == "serial"
    assert channel.find("itunes:image", NS).get("href") == f"{BASE}/x/c.jpg"
    items = channel.findall("item")
    assert [i.findtext("title") for i in items] == ["Giriş & Önsöz", "İkinci Bölüm"]  # ordered by number
    first = items[0]
    assert first.find("enclosure").attrib == {"url": f"{BASE}/x/001.mp3", "length": "1000", "type": "audio/mpeg"}
    assert first.find("guid").get("isPermaLink") == "false"
    assert first.findtext("itunes:episode", namespaces=NS) == "1"
    assert first.findtext("itunes:duration", namespaces=NS) == "30"


def test_feed_without_cover_has_no_image():
    show = Show("T", "A", "D", f"{BASE}/f.xml", f"{BASE}/i.html")
    root = ET.fromstring(build_feed(show, []))
    assert root.find("channel/itunes:image", NS) is None and root.find("channel/image") is None


def test_page_has_big_button_and_fallback_address():
    show = Show("Cesur Yeni Dünya", "Aldous Huxley", "D", f"{BASE}/x/feed.xml", f"{BASE}/x/index.html")
    html = build_page(show).decode("utf-8")
    assert 'href="podcast://files.example.com/x/feed.xml"' in html
    assert f"{BASE}/x/feed.xml" in html and "Follow a Show by URL" in html and "noindex" in html
    assert podcast_scheme_url("https://a.b/c.xml") == "podcast://a.b/c.xml"


def test_page_has_an_android_button_the_app_store_link_and_a_copy_button():
    show = Show("Cesur Yeni Dünya", "Aldous Huxley", "D", f"{BASE}/x/feed.xml", f"{BASE}/x/index.html")
    html = build_page(show).decode("utf-8")
    # AntennaPod's own link, with the feed address encoded so it arrives as https (the shorter custom-scheme link is
    # mangled by Chrome into 'https//', and AntennaPod then looks for a server called 'https')
    assert antennapod_url("https://a.b/c.xml") == "https://antennapod.org/deeplink/subscribe?url=https%3A%2F%2Fa.b%2Fc.xml"
    assert antennapod_url("https://a.b/c.xml", "Kitap & Yazar").endswith("&title=Kitap%20%26%20Yazar")
    assert "antennapod-subscribe://" not in html
    assert "https://antennapod.org/deeplink/subscribe?url=https%3A%2F%2Ffiles.example.com%2Fx%2Ffeed.xml&amp;title=" in html
    assert 'href="https://play.google.com/store/apps/details?id=de.danoeh.antennapod"' in html
    assert 'id="copy"' in html and f'<code id="feed">{BASE}/x/feed.xml</code>' in html
    assert 'id="iphone"' in html and 'id="android"' in html  # both are in the page; a script hides the other kind of phone


def test_page_loads_nothing_from_other_sites():
    show = Show("T", "A", "D", f"{BASE}/x/feed.xml", f"{BASE}/x/index.html")
    html = build_page(show).decode("utf-8")
    # the secret address appears only in links the user taps, never in a script, image or stylesheet from elsewhere
    assert "<script src" not in html and "<link " not in html and "@import" not in html
    assert html.count("antennapod.org") == 1  # the one link the user taps on Android


# --- publishing ---------------------------------------------------------------------------------------


def test_publish_uploads_everything_under_a_secret_folder(tmp_path):
    book = built(tmp_path)
    storage = MemoryStorage()
    result = publish(book, tmp_path, "Küçük Kitap", BASE, storage)

    assert result.episodes == 3 and len(result.uploaded) == 3 and result.already_there == 0
    show_id = result.show_id
    assert re.fullmatch(r"kucuk-kitap-[A-Za-z0-9_-]{16}", show_id)  # ASCII slug + unguessable token
    assert all(key.startswith(f"{show_id}/") for key in storage.objects)
    assert result.feed_url == f"{BASE}/{show_id}/feed.xml" and result.page_url == f"{BASE}/{show_id}/index.html"

    keys = sorted(storage.objects)
    assert f"{show_id}/feed.xml" in keys and f"{show_id}/index.html" in keys
    assert sum(k.endswith(".mp3") for k in keys) == 3 and sum("/cover-" in k for k in keys) == 1
    assert storage.content_types[f"{show_id}/feed.xml"].startswith("application/rss+xml")
    assert storage.content_types[[k for k in keys if k.endswith(".mp3")][0]] == "audio/mpeg"
    assert storage.content_types[f"{show_id}/index.html"].startswith("text/html")

    # feed order: the feed is written after all audio exists
    assert storage.uploads.index(f"{show_id}/feed.xml") > max(i for i, k in enumerate(storage.uploads) if k.endswith(".mp3"))

    items = items_of(storage, show_id)
    assert [i.findtext("title") for i in items] == ["Giriş", "Gelişme", "Bölüm 3"]
    for item in items:  # every enclosure points at an uploaded file of exactly that size
        enclosure = item.find("enclosure")
        key = enclosure.get("url").removeprefix(BASE + "/")
        assert len(storage.objects[key]) == int(enclosure.get("length"))
    dates = [datetime.strptime(i.findtext("pubDate"), "%a, %d %b %Y %H:%M:%S %z") for i in items]
    assert dates == sorted(dates) and all(d < datetime.now(timezone.utc) for d in dates)
    assert (tmp_path / "podcast" / "feed.xml").is_file() and (tmp_path / "podcast" / "index.html").is_file()


def test_second_publish_uploads_only_the_feed(tmp_path):
    book = built(tmp_path)
    storage = MemoryStorage()
    first = publish(book, tmp_path, "kitap", BASE, storage)
    storage.uploads.clear()

    second = publish(book, tmp_path, "kitap", BASE, storage)
    assert second.show_id == first.show_id  # same address as before
    assert second.uploaded == [] and second.already_there == 3 and second.deleted == []
    assert sorted(storage.uploads) == [f"{first.show_id}/feed.xml", f"{first.show_id}/index.html"]


def test_changed_chapter_becomes_a_new_episode_and_old_file_is_removed(tmp_path):
    book = built(tmp_path)
    storage = MemoryStorage()
    first = publish(book, tmp_path, "kitap", BASE, storage)
    before = {i.findtext("title"): (i.findtext("guid"), i.find("enclosure").get("url")) for i in items_of(storage, first.show_id)}

    book.chapters[1].text = book.chapters[1].text.replace("İkinci", "Düzeltilmiş", 1)
    pipeline, _ = make_pipeline(tmp_path)
    pipeline.build(book)

    second = publish(book, tmp_path, "kitap", BASE, storage)
    assert len(second.uploaded) == 1 and second.already_there == 2 and len(second.deleted) == 1
    after = {i.findtext("title"): (i.findtext("guid"), i.find("enclosure").get("url")) for i in items_of(storage, first.show_id)}
    assert after["Giriş"] == before["Giriş"] and after["Bölüm 3"] == before["Bölüm 3"]
    assert after["Gelişme"][0] != before["Gelişme"][0]  # new guid: apps treat it as a new episode
    assert before["Gelişme"][1].removeprefix(BASE + "/") in second.deleted
    assert before["Gelişme"][1].removeprefix(BASE + "/") not in storage.objects


def test_split_chapters_become_numbered_episodes(tmp_path):
    texts = ["\n\n".join(f"Paragraf {i}. " + "Uzun bir cümle burada yer alıyor. " * 8 for i in range(1, 9))]
    book = built(tmp_path, texts, intro=False, max_part_minutes=0.2)  # 12 s limit on a ~26 s chapter
    storage = MemoryStorage()
    result = publish(book, tmp_path, "kitap", BASE, storage)
    titles = [i.findtext("title") for i in items_of(storage, result.show_id)]
    assert len(titles) >= 2
    assert titles[0] == f"Giriş (1/{len(titles)})" and titles[-1] == f"Giriş ({len(titles)}/{len(titles)})"
    numbers = [int(i.findtext("itunes:episode", namespaces=NS)) for i in items_of(storage, result.show_id)]
    assert numbers == list(range(1, len(titles) + 1))


def test_chapters_not_built_are_reported_and_skipped(tmp_path):
    book = built(tmp_path, selected={1, 2})
    result = publish(book, tmp_path, "kitap", BASE, MemoryStorage())
    assert result.episodes == 2 and result.not_built == [3]


def test_nothing_built_is_an_error(tmp_path):
    with pytest.raises(PublishError, match="build"):
        publish(make_book(), tmp_path, "kitap", BASE, MemoryStorage())


def test_dry_run_sends_nothing_and_keeps_no_secret(tmp_path):
    book = built(tmp_path)
    result = publish(book, tmp_path, "kitap", BASE, None, dry_run=True)
    assert result.dry_run and result.episodes == 3 and result.uploaded == []
    assert (tmp_path / "podcast" / "feed.xml").is_file()
    assert not (tmp_path / "publish.json").exists()


def test_new_feed_creates_a_separate_show_and_unpublish_removes_one_or_all(tmp_path):
    book = built(tmp_path)
    storage = MemoryStorage()
    v1 = publish(book, tmp_path, "kitap", BASE, storage)
    v2 = publish(book, tmp_path, "kitap", BASE, storage, label="v2", new_feed=True)
    assert v1.show_id != v2.show_id
    assert feed_of(storage, v2.show_id).findtext("channel/title") == "Test Kitabı (v2)"
    assert feed_of(storage, v1.show_id).findtext("channel/title") == "Test Kitabı"

    # a normal publish now updates the newest show
    assert publish(book, tmp_path, "kitap", BASE, storage).show_id == v2.show_id

    deleted = unpublish(tmp_path, storage)
    assert deleted and all(k.startswith(f"{v2.show_id}/") for k in deleted)
    assert storage.list_keys(f"{v1.show_id}/") and not storage.list_keys(f"{v2.show_id}/")

    unpublish(tmp_path, storage, all_feeds=True)
    assert storage.objects == {}
    with pytest.raises(PublishError):
        unpublish(tmp_path, storage)


def test_publish_json_records_only_non_secret_bookkeeping(tmp_path):
    book = built(tmp_path)
    publish(book, tmp_path, "kitap", BASE, MemoryStorage())
    record = json.loads((tmp_path / "publish.json").read_text(encoding="utf-8"))
    assert set(record["feeds"][0]) == {"show_id", "created", "label"}


# --- storage configuration ------------------------------------------------------------------------------


def test_s3_config_reports_every_missing_setting():
    with pytest.raises(ConfigError) as error:
        S3Config.from_env({"S3_BUCKET": "b"})
    message = str(error.value)
    for name in ("S3_ENDPOINT", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY", "PUBLIC_BASE_URL"):
        assert name in message
    assert "S3_BUCKET" not in message


def test_s3_config_cleans_values():
    env = {
        "S3_ENDPOINT": " https://storage.googleapis.com/ ",
        "S3_ACCESS_KEY_ID": "id",
        "S3_SECRET_ACCESS_KEY": "secret",
        "S3_BUCKET": "bucket",
        "PUBLIC_BASE_URL": "https://storage.googleapis.com/bucket-x/",
    }
    config = S3Config.from_env(env)
    assert config.public_base_url == "https://storage.googleapis.com/bucket-x" and config.endpoint == "https://storage.googleapis.com"
    assert config.region == "auto"
    with pytest.raises(ConfigError, match="https://"):
        S3Config.from_env({**env, "PUBLIC_BASE_URL": "storage.googleapis.com/bucket-x"})


# --- command line wiring -------------------------------------------------------------------------------------


def test_cli_publish_dry_run_and_missing_credentials(sample_epub, tmp_path, monkeypatch):
    for name in ("S3_ENDPOINT", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY", "S3_BUCKET", "PUBLIC_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    runner = CliRunner()
    out = str(tmp_path / "out")
    built_result = runner.invoke(app, ["build", str(sample_epub), "--provider", "fake", "--voice", "fake-voice", "-o", out])
    assert built_result.exit_code == 0, built_result.output

    dry = runner.invoke(app, ["publish", str(sample_epub), "--dry-run", "-o", out])
    assert dry.exit_code == 0, dry.output
    assert "Dry run: 3 episodes" in dry.output and "Link to send" in dry.output
    assert list((tmp_path / "out").glob("*/podcast/feed.xml"))

    real = runner.invoke(app, ["publish", str(sample_epub), "-o", out])
    assert real.exit_code == 1 and "S3_ENDPOINT" in real.output

    unpublished = runner.invoke(app, ["unpublish", str(sample_epub), "--yes", "-o", out])
    assert unpublished.exit_code == 1 and "not been published" in unpublished.output
