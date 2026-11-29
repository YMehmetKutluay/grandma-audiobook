"""Render a Markdown document to a PDF next to it, using Google Chrome (so Turkish letters come out right).

    uv run --no-project --with markdown python tools/render_pdf.py docs/voice-sample.md
    uv run --no-project --with markdown python tools/render_pdf.py docs/voice-sample-tr.md --reading-own-page

The section called "Text" or "Okunacak metin" is the text to be read aloud. It is set in large type inside a frame and
is never split across pages. With --reading-own-page it starts on a fresh page.
"""

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import markdown

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
READING_HEADINGS = {"text", "okunacak metin"}

CSS = """
  @page { size: A4; margin: 20mm 18mm; }
  body { font-family: -apple-system, "Helvetica Neue", Arial, sans-serif; font-size: 13pt; line-height: 1.5; color: #111; }
  h1 { font-size: 24pt; margin: 0 0 6mm; }
  h2 { break-after: avoid; font-size: 16pt; margin: 8mm 0 3mm; border-bottom: 1px solid #bbb; padding-bottom: 1mm; }
  code { background: #eee; padding: 0 3px; border-radius: 3px; font-size: 11pt; }
  li { margin-bottom: 2.5mm; }
  .reading { font-size: 15.5pt; line-height: 1.6; margin: 4mm 0; padding: 5mm 7mm; border: 2px solid #8e44ad;
             border-radius: 4mm; background: #faf6fc; break-inside: avoid; }
  .reading p { margin: 0 0 5mm; }
  .reading p:last-child { margin-bottom: 0; }
  .own-page { break-before: page; margin-top: 0; }
  .own-page h2 { margin-top: 0; }
  .own-page .reading { font-size: 18pt; line-height: 1.7; }
"""


def to_html(text: str, own_page: bool) -> str:
    # Split at "## " headings so the reading section can be styled on its own.
    parts = re.split(r"(?m)^## ", text)
    html = markdown.markdown(parts[0], extensions=["sane_lists"])
    for section in parts[1:]:
        title, _, body = section.partition("\n")
        body_html = markdown.markdown(body, extensions=["sane_lists"])
        if title.strip().lower() in READING_HEADINGS:
            wrapper = "own-page" if own_page else "reading-section"
            html += f'<div class="{wrapper}"><h2>{title}</h2><div class="reading">{body_html}</div></div>'
        else:
            html += f"<h2>{title}</h2>{body_html}"
    return f'<!doctype html><html lang="tr"><head><meta charset="utf-8"><style>{CSS}</style></head><body>{html}</body></html>'


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("markdown_file", type=Path)
    parser.add_argument("--reading-own-page", action="store_true", help="start the reading text on a new page")
    args = parser.parse_args()

    if not Path(CHROME).exists():
        print("Google Chrome was not found in /Applications.", file=sys.stderr)
        return 1
    source = args.markdown_file.resolve()
    pdf = source.with_suffix(".pdf")
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "page.html"
        page.write_text(to_html(source.read_text(encoding="utf-8"), args.reading_own_page), encoding="utf-8")
        subprocess.run(
            [CHROME, "--headless", "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={pdf}", page.as_uri()],
            check=True, capture_output=True, timeout=120,
        )
    print(f"{pdf} ({pdf.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
