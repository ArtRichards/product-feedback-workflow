#!/usr/bin/env python3
"""Strip a Teams meeting-recording HTML transcript to plain text.

Usage: python3 extract_transcript.py <recording.html> <out.txt>

Produces speaker-attributed text with timestamps (as embedded in the HTML),
one utterance fragment per line group. Used as phase 1 of the
product-feedback workflow.
"""
import html.parser
import re
import sys


class TextExtractor(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script"):
            self.skip += 1
        if tag in ("p", "br", "div", "li", "tr"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("style", "script"):
            self.skip = max(0, self.skip - 1)

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        return 1
    src, dst = sys.argv[1], sys.argv[2]
    p = TextExtractor()
    p.feed(open(src, encoding="utf-8", errors="replace").read())
    text = "".join(p.parts)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    open(dst, "w").write(text)
    print(f"{len(text)} chars -> {dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
