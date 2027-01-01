"""Podcast RSS feed and the small web page that opens it in Apple Podcasts on an iPhone or AntennaPod on Android."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from email.utils import format_datetime
from html import escape
from urllib.parse import quote

ITUNES_NS = "http://www.itunes.com/dtds/podcast-1.0.dtd"
ATOM_NS = "http://www.w3.org/2005/Atom"
ET.register_namespace("itunes", ITUNES_NS)
ET.register_namespace("atom", ATOM_NS)


@dataclass(frozen=True)
class Episode:
    number: int  # 1-based position in the show
    title: str
    url: str
    size_bytes: int
    duration_seconds: int
    guid: str
    published: datetime  # timezone-aware


@dataclass(frozen=True)
class Show:
    title: str
    author: str
    description: str
    feed_url: str
    page_url: str
    image_url: str | None = None
    language: str = "tr"


def _itunes(tag: str) -> str:
    return f"{{{ITUNES_NS}}}{tag}"


def _text(parent: ET.Element, tag: str, text: str, **attrs: str) -> ET.Element:
    element = ET.SubElement(parent, tag, attrs)
    element.text = text
    return element


def build_feed(show: Show, episodes: list[Episode]) -> bytes:
    """RSS 2.0 with iTunes tags. 'serial' makes podcast apps play episodes in order, from number 1."""
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    _text(channel, "title", show.title)
    _text(channel, "link", show.page_url)
    _text(channel, "description", show.description)
    _text(channel, "language", show.language)
    ET.SubElement(channel, f"{{{ATOM_NS}}}link", {"href": show.feed_url, "rel": "self", "type": "application/rss+xml"})
    _text(channel, _itunes("author"), show.author or show.title)
    _text(channel, _itunes("type"), "serial")
    _text(channel, _itunes("explicit"), "false")
    if show.image_url:
        ET.SubElement(channel, _itunes("image"), {"href": show.image_url})
        image = ET.SubElement(channel, "image")
        _text(image, "url", show.image_url)
        _text(image, "title", show.title)
        _text(image, "link", show.page_url)

    for episode in sorted(episodes, key=lambda e: e.number):
        item = ET.SubElement(channel, "item")
        _text(item, "title", episode.title)
        _text(item, "description", f"{show.title}: {episode.title}")
        ET.SubElement(
            item,
            "enclosure",
            {"url": episode.url, "length": str(episode.size_bytes), "type": "audio/mpeg"},
        )
        _text(item, "guid", episode.guid, isPermaLink="false")
        _text(item, "pubDate", format_datetime(episode.published))
        _text(item, _itunes("title"), episode.title)
        _text(item, _itunes("episode"), str(episode.number))
        _text(item, _itunes("episodeType"), "full")
        _text(item, _itunes("duration"), str(episode.duration_seconds))
        if show.image_url:
            ET.SubElement(item, _itunes("image"), {"href": show.image_url})

    ET.indent(rss)
    return ET.tostring(rss, encoding="utf-8", xml_declaration=True)


def podcast_scheme_url(https_url: str) -> str:
    """The 'podcast://' form of a feed address opens Apple Podcasts directly on an iPhone."""
    return "podcast://" + https_url.split("://", 1)[-1]


ANTENNAPOD_PLAY_STORE = "https://play.google.com/store/apps/details?id=de.danoeh.antennapod"


def antennapod_url(https_url: str, title: str = "") -> str:
    """The link that opens AntennaPod, a free podcast app for Android, with this feed ready to follow.

    It is AntennaPod's own link. The phone hands it straight to the app when the app is installed. The feed address
    is percent-encoded inside it, so it arrives as https. The shorter 'antennapod-subscribe://https://...' form does
    not survive a browser: Chrome turns it into 'antennapod-subscribe://https//...', AntennaPod then adds 'http://'
    in front and looks for a server called 'https'. Without the app, the link opens a page on antennapod.org that
    explains how to install it, and that site then sees the feed address."""
    link = "https://antennapod.org/deeplink/subscribe?url=" + quote(https_url, safe="")
    return link + ("&title=" + quote(title, safe="") if title else "")


def build_page(show: Show) -> bytes:
    """A large-print page with one big button per kind of phone, plus the feed address to copy for any other podcast app."""
    title = escape(show.title)
    author = escape(show.author)
    feed = escape(show.feed_url)
    ios_link = escape(podcast_scheme_url(show.feed_url))
    android_link = escape(antennapod_url(show.feed_url, show.title))
    image = f'<img src="{escape(show.image_url)}" alt="" style="max-width:60%;border-radius:12px">' if show.image_url else ""
    html = f"""<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>{title}</title>
<style>
  body {{ font-family: -apple-system, Roboto, Helvetica, sans-serif; font-size: 24px; line-height: 1.4; margin: 24px; text-align: center; }}
  a.open {{ display: block; margin: 24px 0; padding: 28px; background: #8e44ad; color: #fff; border-radius: 18px;
            text-decoration: none; font-size: 30px; font-weight: bold; }}
  a.get {{ display: block; margin: 16px 0; padding: 20px; border: 3px solid #8e44ad; color: #8e44ad; border-radius: 18px;
           text-decoration: none; font-size: 26px; font-weight: bold; }}
  button {{ font-size: 24px; padding: 18px 24px; border-radius: 14px; border: 3px solid #555; background: #fff; }}
  code {{ word-break: break-all; font-size: 18px; background: #eee; padding: 4px 8px; border-radius: 6px; }}
  .small {{ font-size: 19px; text-align: left; }}
  .platform {{ margin-bottom: 36px; }}
</style>
</head>
<body>
{image}
<h1>{title}</h1>
<p>{author}</p>
<div id="iphone" class="platform">
<a class="open" href="{ios_link}">iPhone: Podcasts'te aç</a>
<div class="small">
<p>Düğme çalışmazsa / If the button does not work: open the <b>Podcasts</b> app, tap <b>Library</b> (Kitaplık),
tap the <b>&hellip;</b> button, choose <b>Follow a Show by URL</b>, paste the address below and tap <b>Follow</b>.</p>
</div>
</div>
<div id="android" class="platform">
<p><b>Android</b></p>
<p class="small">1. Ücretsiz AntennaPod uygulamasını yükleyin / Install the free AntennaPod app:</p>
<a class="get" href="{ANTENNAPOD_PLAY_STORE}">AntennaPod'u yükle (Google Play)</a>
<p class="small">2. Sonra bu düğmeye basın / Then tap this button:</p>
<a class="open" href="{android_link}">AntennaPod'da aç</a>
<div class="small">
<p>Düğme çalışmazsa ya da başka bir podcast uygulaması kullanıyorsanız (Pocket Casts, Podcast Addict, ...) / If the
button does not work, or with another podcast app: in AntennaPod tap <b>+</b>, <b>Add Podcast</b>, <b>Add podcast by RSS
address</b>; in other apps choose <b>add by RSS / URL</b>. Paste the address below.</p>
</div>
</div>
<div class="small">
<p><b>Adres / Address:</b></p>
<p><code id="feed">{feed}</code></p>
<p style="text-align:center"><button id="copy" type="button">Adresi kopyala / Copy the address</button></p>
</div>
<script>
  var agent = navigator.userAgent || "";
  if (/Android/i.test(agent)) {{ document.getElementById("iphone").style.display = "none"; }}
  else if (/iPhone|iPad|iPod/i.test(agent)) {{ document.getElementById("android").style.display = "none"; }}
  document.getElementById("copy").onclick = function () {{
    var text = document.getElementById("feed").textContent;
    var done = function () {{ document.getElementById("copy").textContent = "Kopyalandı / Copied"; }};
    if (navigator.clipboard && navigator.clipboard.writeText) {{ navigator.clipboard.writeText(text).then(done); return; }}
    var range = document.createRange(); range.selectNodeContents(document.getElementById("feed"));
    var selection = window.getSelection(); selection.removeAllRanges(); selection.addRange(range);
    try {{ document.execCommand("copy"); done(); }} catch (e) {{}}
  }};
</script>
</body>
</html>
"""
    return html.encode("utf-8")
