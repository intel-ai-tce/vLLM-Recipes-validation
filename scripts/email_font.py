#!/usr/bin/env python3
"""Apply Outlook-friendly Aptos typography to generated Xeon 6 HTML email."""
from __future__ import annotations

import re

FONT = "Aptos,Calibri,Arial,sans-serif"
TEXT_TAGS = re.compile(r"<(?:h[1-6]|p|td|th|span|div|a|strong|b)\b[^>]*>", re.I)
STYLE_ATTR = re.compile(r'\bstyle\s*=\s*(["\'])', re.I)


def apply_aptos(document: str) -> str:
    """Specify Aptos on the body and text elements (Outlook inheritance varies)."""
    document = re.sub(r"font-family\s*:\s*Arial\s*,\s*sans-serif",
                      f"font-family:{FONT}", document, flags=re.I)

    def style_tag(match: re.Match[str]) -> str:
        tag = match.group(0)
        if STYLE_ATTR.search(tag):
            return STYLE_ATTR.sub(lambda m: m.group(0) + f"font-family:{FONT};", tag,
                                  count=1)
        return tag[:-1] + f' style="font-family:{FONT};">'

    return TEXT_TAGS.sub(style_tag, document)
