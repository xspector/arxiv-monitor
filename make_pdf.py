#!/usr/bin/env python3
"""Convert a digest.py markdown digest into a formatted PDF with figures embedded.

This is NOT a general markdown-to-PDF converter. digest.py emits a small, stable
set of line shapes (headings, the "author · arXiv · relevance" byline, image
embeds, italic asides, bold labels, bullet lists), and this script knows exactly
those shapes and renders each as a matching reportlab flowable. If digest.py's
output format changes, update the patterns below to match.

Requires: pip install reportlab pillow

Usage:
    make_pdf.py digests/2026-06-22_to_2026-06-26.md
    make_pdf.py digests/2026-06-22_to_2026-06-26.md -o digests/custom_name.pdf
"""

import argparse
import os
import re
import sys

from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Image, HRFlowable, KeepTogether,
)

IMG_RE = re.compile(r"^!\[(.*?)\]\((.*?)\)$")
BOLD_LABEL_RE = re.compile(r"^\*\*(.+)\*\*$")
ITALIC_RE = re.compile(r"^_(.+)_$")
BULLET_RE = re.compile(r"^- (.+)$")

MAX_IMG_W = 4.6 * inch
MAX_IMG_H = 3.6 * inch

# Helvetica (the base-14 PDF font reportlab uses by default here) only covers the
# WinAnsi/Latin-1 glyph range. Unicode superscript/subscript characters -- the kind
# Claude's summaries use for things like "10⁻³ erg s⁻¹ cm⁻²" -- fall outside that
# range and render as a missing-glyph black box ("tofu"). Fix: map each Unicode
# superscript/subscript character to its plain-ASCII equivalent wrapped in
# reportlab's own <super>/<sub> markup, which raises/lowers and shrinks ordinary
# text in any font rather than depending on the font having that exact glyph.
_SUPERSCRIPT_MAP = {
    "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4", "⁵": "5",
    "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9",
    "⁺": "+", "⁻": "-", "⁼": "=", "⁽": "(", "⁾": ")", "ⁿ": "n", "ⁱ": "i",
}
_SUBSCRIPT_MAP = {
    "₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4", "₅": "5",
    "₆": "6", "₇": "7", "₈": "8", "₉": "9",
    "₊": "+", "₋": "-", "₌": "=", "₍": "(", "₎": ")",
}
_SUPER_RE = re.compile("[" + "".join(_SUPERSCRIPT_MAP) + "]+")
_SUB_RE = re.compile("[" + "".join(_SUBSCRIPT_MAP) + "]+")


def _fix_unicode_super_sub(s):
    s = _SUPER_RE.sub(
        lambda m: "<super>" + "".join(_SUPERSCRIPT_MAP[c] for c in m.group(0)) + "</super>", s
    )
    s = _SUB_RE.sub(
        lambda m: "<sub>" + "".join(_SUBSCRIPT_MAP[c] for c in m.group(0)) + "</sub>", s
    )
    return s


def _styles():
    ss = getSampleStyleSheet()
    ss.add(ParagraphStyle("DigestTitle", parent=ss["Title"], fontSize=19, spaceAfter=2))
    ss.add(ParagraphStyle("DigestSubtitle", parent=ss["Italic"], fontSize=9.5,
                           textColor=colors.HexColor("#666666"), spaceAfter=16))
    ss.add(ParagraphStyle("TopicHeading", fontName="Helvetica-Bold", fontSize=15,
                           textColor=colors.HexColor("#1a3c6e"), spaceBefore=4, spaceAfter=8))
    ss.add(ParagraphStyle("PaperTitle", fontName="Helvetica-Bold", fontSize=12.5,
                           spaceBefore=10, spaceAfter=2))
    ss.add(ParagraphStyle("ByLine", fontName="Helvetica", fontSize=8.5,
                           textColor=colors.HexColor("#777777"), spaceAfter=6))
    ss.add(ParagraphStyle("Body", fontName="Helvetica", fontSize=10, leading=14, spaceAfter=6))
    ss.add(ParagraphStyle("Caption", parent=ss["Italic"], fontSize=8,
                           textColor=colors.HexColor("#888888"), leftIndent=8, spaceAfter=8))
    ss.add(ParagraphStyle("Aside", parent=ss["Italic"], fontSize=9,
                           textColor=colors.HexColor("#555555"), spaceAfter=6))
    ss.add(ParagraphStyle("BoldLabel", fontName="Helvetica-Bold", fontSize=9.5,
                           spaceBefore=6, spaceAfter=3))
    ss.add(ParagraphStyle("DigestBullet", fontName="Helvetica", fontSize=9, leading=12.5,
                           leftIndent=14, spaceAfter=2))
    ss.add(ParagraphStyle("Plain", fontName="Helvetica", fontSize=10, spaceAfter=6))
    return ss


def md_inline(text):
    """Escape XML-special chars, fix Unicode superscript/subscript glyphs Helvetica
    can't render, then re-apply the bit of markdown digest.py actually emits
    inline: **bold** and [text](url) links."""
    s = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    s = _fix_unicode_super_sub(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<link href="\2" color="#1a5fb4"><u>\1</u></link>', s)
    return s


def _make_image_flowable(rel_path, caption, base_dir):
    img_path = os.path.normpath(os.path.join(base_dir, rel_path))
    if not os.path.exists(img_path):
        return None
    try:
        iw, ih = ImageReader(img_path).getSize()
    except Exception:
        return None
    ratio = ih / iw if iw else 1
    w, h = MAX_IMG_W, MAX_IMG_W * ratio
    if h > MAX_IMG_H:
        h = MAX_IMG_H
        w = MAX_IMG_H / ratio if ratio else MAX_IMG_W
    return Image(img_path, width=w, height=h)


def convert(md_path, pdf_path=None):
    md_path = os.path.abspath(md_path)
    base_dir = os.path.dirname(md_path)
    if pdf_path is None:
        pdf_path = os.path.splitext(md_path)[0] + ".pdf"

    with open(md_path, encoding="utf-8") as fh:
        raw_lines = [ln.rstrip("\n") for ln in fh]

    styles = _styles()
    story = []
    seen_title = False
    seen_first_aside = False
    paper_block = []         # accumulates flowables for the paper currently being rendered
    first_topic = True
    # Heading/HR/spacer flowables for a "## Topic" line, held here rather than
    # appended to `story` immediately. If a heading were appended directly, a
    # too-tall-for-the-remaining-page paper block immediately after it could get
    # pushed to the next page while the heading itself stays behind -- leaving a
    # page with just that one heading line on it. Instead the heading rides along
    # in the *first* paper's KeepTogether block (via flush_paper() below), so it's
    # glued to its own first paper and can never be orphaned like that.
    pending_topic_header = []
    group = None             # an active "**Label**" + its following bullet lines,
                              # kept together as one unit (see flush_group()) so the
                              # label can't get separated from its own list either

    def emit_pending_header_standalone():
        """Flush a still-pending topic header straight to `story` with no paper to
        glue it to. Only reachable in the edge case of a heading with no papers
        under it at all (digest.py's own output never does this, but make_pdf.py
        isn't a real markdown parser, so stay defensive)."""
        nonlocal pending_topic_header
        if pending_topic_header:
            story.extend(pending_topic_header)
            pending_topic_header = []

    def flush_paper():
        nonlocal paper_block, pending_topic_header
        if paper_block:
            block = pending_topic_header + paper_block
            story.append(KeepTogether(list(block)))
            paper_block = []
            pending_topic_header = []

    def flush_group():
        nonlocal group
        if group:
            story.append(KeepTogether(list(group)))
            group = None

    for line in raw_lines:
        line = line.strip()
        if not line:
            continue

        if line.startswith("# "):
            flush_group()
            flush_paper()
            emit_pending_header_standalone()
            story.append(Paragraph(md_inline(line[2:]), styles["DigestTitle"]))
            seen_title = True
            continue

        if line.startswith("## "):
            flush_group()
            flush_paper()
            emit_pending_header_standalone()
            new_header = []
            if not first_topic:
                new_header.append(Spacer(1, 6))
                new_header.append(HRFlowable(width="100%", thickness=0.6,
                                              color=colors.HexColor("#cccccc")))
            first_topic = False
            new_header.append(Paragraph(md_inline(line[3:]), styles["TopicHeading"]))
            pending_topic_header = new_header
            continue

        if line.startswith("### "):
            flush_group()
            flush_paper()
            paper_block.append(Paragraph(md_inline(line[4:]), styles["PaperTitle"]))
            continue

        m = IMG_RE.match(line)
        if m:
            flush_group()
            caption, rel_path = m.group(1), m.group(2)
            img = _make_image_flowable(rel_path, caption, base_dir)
            if img is not None:
                paper_block.append(img)
                if caption:
                    paper_block.append(Paragraph(md_inline(caption), styles["Caption"]))
            continue

        m = ITALIC_RE.match(line)
        if m:
            flush_group()
            style = styles["DigestSubtitle"] if (seen_title and not seen_first_aside) else styles["Aside"]
            seen_first_aside = True
            target = paper_block if paper_block else story
            target.append(Paragraph(md_inline(m.group(1)), style))
            continue

        m = BOLD_LABEL_RE.match(line)
        if m:
            flush_group()
            flush_paper()
            emit_pending_header_standalone()
            group = [Paragraph(md_inline(line), styles["BoldLabel"])]
            continue

        m = BULLET_RE.match(line)
        if m:
            # Deliberately does NOT flush_group()/flush_paper() -- a bullet always
            # follows its own "**Label**" line in digest.py's output, and the whole
            # point is to keep them together as one flowable unit.
            bullet = Paragraph("•  " + md_inline(m.group(1)), styles["DigestBullet"])
            if group is not None:
                group.append(bullet)
            else:
                # A bullet with no preceding **label** group — e.g. the Overflow
                # section, where digest_prompt.md emits "## topic" / "### subtopic"
                # headings followed directly by bullets. Flush any buffered topic
                # heading + subheading FIRST so they render before their bullets, not
                # after them (a bullet otherwise never triggers flush_paper()/emit, so
                # the heading stays pending and lands after its own bullets).
                flush_paper()
                emit_pending_header_standalone()
                story.append(bullet)
            continue

        flush_group()

        if " · [arXiv:" in line:
            paper_block.append(Paragraph(md_inline(line), styles["ByLine"]))
            continue

        # plain paragraph (summary text, "None this week.", etc.)
        if paper_block:
            paper_block.append(Paragraph(md_inline(line), styles["Body"]))
        else:
            # Same pending-header guard as the bullet branch above: a paragraph
            # directly under a heading (e.g. "_No papers cleared…_" or the Overflow
            # "None this week." line) must flush that heading first so it doesn't end
            # up rendered after the paragraph it heads.
            emit_pending_header_standalone()
            story.append(Paragraph(md_inline(line), styles["Body"]))

    flush_group()
    flush_paper()
    emit_pending_header_standalone()

    doc = SimpleDocTemplate(
        pdf_path, pagesize=LETTER,
        topMargin=0.7 * inch, bottomMargin=0.7 * inch,
        leftMargin=0.8 * inch, rightMargin=0.8 * inch,
        title="arXiv weekly digest",
    )
    doc.build(story)
    return pdf_path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("md_path")
    ap.add_argument("-o", "--output", default=None, help="output PDF path")
    args = ap.parse_args()
    if not os.path.exists(args.md_path):
        sys.exit(f"no such file: {args.md_path}")
    out = convert(args.md_path, args.output)
    print(out)


if __name__ == "__main__":
    main()
