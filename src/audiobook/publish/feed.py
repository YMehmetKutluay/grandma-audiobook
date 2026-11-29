"""Podcast RSS feed and the small web page that opens it in Apple Podcasts."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from email.utils import format_datetime
from html import escape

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


def build_page(show: Show) -> bytes:
    """A large-print page: one big button that opens the show in Apple Podcasts, plus the manual fallback."""
    title = escape(show.title)
    author = escape(show.author)
    feed = escape(show.feed_url)
    deep_link = escape(podcast_scheme_url(show.feed_url))
    image = f'<img src="{escape(show.image_url)}" alt="" style="max-width:60%;border-radius:12px">' if show.image_url else ""
    html = f"""<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>{title}</title>
<style>
  body {{ font-family: -apple-system, Helvetica, sans-serif; font-size: 24px; line-height: 1.4; margin: 24px; text-align: center; }}
  a.open {{ display: block; margin: 24px 0; padding: 28px; background: #8e44ad; color: #fff; border-radius: 18px;
            text-decoration: none; font-size: 30px; font-weight: bold; }}
  code {{ word-break: break-all; font-size: 18px; background: #eee; padding: 4px 8px; border-radius: 6px; }}
  .small {{ font-size: 19px; text-align: left; }}
</style>
</head>
<body>
{image}
<h1>{title}</h1>
<p>{author}</p>
<a class="open" href="{deep_link}">Podcasts'te aç</a>
<div class="small">
<p>Düğme çalışmazsa / If the button does not work: open the <b>Podcasts</b> app, tap <b>Library</b> (Kitaplık),
tap the <b>&hellip;</b> button, choose <b>Follow a Show by URL</b>, paste this address and tap <b>Follow</b>:</p>
<p><code>{feed}</code></p>
</div>
</body>
</html>
"""
    return html.encode("utf-8")
