#!/usr/bin/env python3
"""Fetch candidate figures for the shortlisted papers from arXiv HTML.

For each paper in shortlist.json["top"], grab the first few <figure> images and their
captions from the paper's arXiv HTML build (falling back to the ar5iv mirror), save the
images under digests/figures/<id>/, and record the candidates back into shortlist.json.
The digest agent then views these and picks the best one to embed (or none).

Best-effort and non-fatal: papers without an HTML build, or without figures, simply get an
empty "figures" list. Stdlib only.
"""

import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

HERE = os.path.dirname(os.path.abspath(__file__))
SHORTLIST_FILE = os.path.join(HERE, "shortlist.json")
FIG_ROOT = os.path.join(HERE, "digests", "figures")

USER_AGENT = "arxiv-monitor-figures/1.0 (+https://github.com/xspector/arxiv-monitor)"
HTML_BASES = ["https://arxiv.org/html/{id}", "https://ar5iv.labs.arxiv.org/html/{id}"]
N_CANDIDATES = 3                 # figures offered to the agent per paper (raise = slower run)
MAX_IMG_BYTES = 6_000_000
IMG_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg")
REQUEST_PAUSE = 1.0              # politeness between papers


def _ssl_context():
    """Same rationale as fetch.py's _ssl_context(): prefer certifi's CA bundle so
    this works out of the box on a python.org-installed Python on macOS, which
    doesn't wire up root certificates on its own."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


SSL_CONTEXT = _ssl_context()


class FigureParser(HTMLParser):
    """Collect (src, caption) for each top-level <figure>, in document order. Uses the
    first <img> inside the figure as the graphic and the last <figcaption> as the caption
    (the outer/main caption follows any sub-panel captions)."""

    def __init__(self):
        super().__init__()
        self.figs = []
        self._depth = 0
        self._cur = None
        self._in_cap = False
        self._cap = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "figure":
            if self._depth == 0:
                self._cur = {"src": None, "caption": ""}
            self._depth += 1
        elif self._depth and tag == "img" and self._cur and not self._cur["src"]:
            if a.get("src"):
                self._cur["src"] = a["src"]
        elif self._depth and tag == "figcaption":
            self._in_cap = True
            self._cap = []

    def handle_endtag(self, tag):
        if tag == "figcaption" and self._in_cap:
            self._in_cap = False
            if self._cur is not None:
                self._cur["caption"] = re.sub(r"\s+", " ", "".join(self._cap)).strip()
        elif tag == "figure" and self._depth:
            self._depth -= 1
            if self._depth == 0 and self._cur is not None:
                if self._cur["src"]:
                    self.figs.append(self._cur)
                self._cur = None

    def handle_data(self, data):
        if self._in_cap:
            self._cap.append(data)


def _get(url, decode=False, limit=None):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30, context=SSL_CONTEXT) as r:
        data = r.read(limit) if limit else r.read()
        return (data.decode("utf-8", "replace") if decode else data), r.geturl()


def fetch_html(arxiv_id):
    for base in HTML_BASES:
        try:
            doc, final = _get(base.format(id=arxiv_id), decode=True)
            if doc and "<figure" in doc:
                return doc, final
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError):
            continue
    return None, None


def download(url, dest):
    try:
        data, _ = _get(url, limit=MAX_IMG_BYTES + 1)
        if not data or len(data) > MAX_IMG_BYTES:
            return False
        with open(dest, "wb") as fh:
            fh.write(data)
        return True
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError):
        return False


def candidates_for(paper):
    aid = paper["id"]
    doc, final = fetch_html(aid)
    if not doc:
        return []
    parser = FigureParser()
    parser.feed(doc)

    safe = aid.replace("/", "_")
    out_dir = os.path.join(FIG_ROOT, safe)
    cands = []
    for i, fig in enumerate(parser.figs):
        if len(cands) >= N_CANDIDATES:
            break
        src = fig["src"]
        ext = os.path.splitext(urllib.parse.urlparse(src).path)[1].lower()
        if ext not in IMG_EXTS:
            continue
        # arXiv-HTML img srcs include the version dir and resolve against /html/;
        # ar5iv srcs resolve against the page dir. Try both, use whichever downloads.
        if src.startswith(("http://", "https://")):
            urls = [src]
        else:
            urls = list(dict.fromkeys([
                urllib.parse.urljoin(final, src),
                urllib.parse.urljoin(final.rstrip("/") + "/", src),
            ]))
        os.makedirs(out_dir, exist_ok=True)
        fname = f"fig{i + 1}{ext}"
        dest = os.path.join(out_dir, fname)
        if not any(download(u, dest) for u in urls):
            continue
        cands.append({
            # read_path: relative to project root (the agent's cwd) — for viewing.
            "read_path": f"digests/figures/{safe}/{fname}",
            # embed_path: relative to the digest .md (which lives in digests/) — for the link.
            "embed_path": f"figures/{safe}/{fname}",
            "caption": fig["caption"][:500],
        })
    return cands


def main():
    if not os.path.exists(SHORTLIST_FILE):
        sys.exit(f"no {SHORTLIST_FILE}; run fetch.py first")
    sl = json.load(open(SHORTLIST_FILE, encoding="utf-8"))
    os.makedirs(FIG_ROOT, exist_ok=True)

    total = 0
    for paper in sl.get("top", []):
        try:
            cands = candidates_for(paper)
        except Exception as e:                       # never let a figure failure break the run
            sys.stderr.write(f"  {paper['id']}: figure error: {e}\n")
            cands = []
        paper["figures"] = cands
        total += len(cands)
        sys.stderr.write(f"  {paper['id']}: {len(cands)} candidate(s)\n")
        time.sleep(REQUEST_PAUSE)

    with open(SHORTLIST_FILE, "w", encoding="utf-8") as fh:
        json.dump(sl, fh, indent=2, ensure_ascii=False)
    sys.stderr.write(f"Recorded {total} figure candidates across "
                     f"{len(sl.get('top', []))} papers.\n")


if __name__ == "__main__":
    main()
