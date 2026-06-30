#!/usr/bin/env python3
"""Model-agnostic digest backend (alternative to the headless `claude -p` step).

Reads shortlist.json, asks an OpenAI-compatible chat model for a one-paragraph summary
of each top paper (and, by caption, which figure to embed), then assembles the grouped
Markdown digest in Python and writes digests/<window>.md. The digest STRUCTURE (grouping,
cross-references, overflow) is deterministic code here, so it works with weaker models too.

Stdlib only. Works with any /v1/chat/completions endpoint — OpenAI, Anthropic's compat
endpoint, or a local server (Ollama http://localhost:11434/v1, vLLM, LM Studio, llama.cpp).

Config: edit the [digest] section of config.toml (model, base_url, api_key, timeout,
max_retries, temperature, max_tokens). The env vars DIGEST_MODEL / DIGEST_BASE_URL /
DIGEST_API_KEY still override the file if set, so existing setups keep working.
"""

import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

import config

HERE = os.path.dirname(os.path.abspath(__file__))
SHORTLIST_FILE = os.environ.get("DIGEST_SHORTLIST") or os.path.join(HERE, "shortlist.json")
DIGEST_DIR = os.environ.get("DIGEST_OUT_DIR") or os.path.join(HERE, "digests")

# env var (if set) overrides config.toml; see config.get_str.
MODEL = config.get_str("digest", "model", env="DIGEST_MODEL")
BASE_URL = config.get_str("digest", "base_url", env="DIGEST_BASE_URL").rstrip("/")
API_KEY = config.get_str("digest", "api_key", env="DIGEST_API_KEY")
TIMEOUT = config.get("digest", "timeout")
MAX_RETRIES = config.get("digest", "max_retries")
TEMPERATURE = config.get("digest", "temperature")
MAX_TOKENS = config.get("digest", "max_tokens")

SYSTEM = (
    "You write a one-paragraph summary of an arXiv high-energy-astrophysics paper for a "
    "weekly research digest aimed at an X-ray astronomer. 3-5 sentences: the key result, "
    "the method in brief, and why it matters. Be concise, technical, and faithful to the "
    "abstract -- do not invent or infer findings beyond it. No filler, no hype."
)


def chat(messages, max_tokens=None):
    """One OpenAI-compatible chat completion -> assistant text. Retries transient errors."""
    url = BASE_URL + "/chat/completions"
    body = json.dumps({
        "model": MODEL, "messages": messages,
        "temperature": TEMPERATURE, "max_tokens": max_tokens or MAX_TOKENS,
    }).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if API_KEY:
        headers["Authorization"] = f"Bearer {API_KEY}"
    last = None
    for attempt in range(MAX_RETRIES):
        try:
            req = urllib.request.Request(url, data=body, headers=headers)
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                data = json.loads(r.read())
            return data["choices"][0]["message"]["content"]
        except (urllib.error.URLError, TimeoutError, OSError, KeyError, ValueError) as e:
            last = e
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"chat call failed after {MAX_RETRIES} tries: {last}")


# --------------------------------------------------------------------------- #
# Per-paper summary + figure choice
# --------------------------------------------------------------------------- #
def summarize(paper):
    figs = paper.get("figures", [])
    lines = [
        f"Title: {paper['title']}",
        f"Authors: {', '.join(paper.get('authors', []))}",
        f"Primary topic: {paper['primary_topic']}",
        f"Abstract: {paper['abstract']}",
    ]
    if figs:
        lines.append("\nCandidate figures (pick at most ONE that best illustrates the key "
                     "result; tables, instrument/calibration diagrams and near-empty sky "
                     "maps are poor choices):")
        for f in figs:
            lines.append(f"  {f['embed_path']} -- {f['caption']}")
    lines.append("\nRespond EXACTLY in this format (FIGURE must be one of the embed paths "
                 "above, or NONE):\nSUMMARY: <paragraph>\nFIGURE: <embed_path or NONE>")
    user = "\n".join(lines)

    try:
        content = chat([{"role": "system", "content": SYSTEM},
                        {"role": "user", "content": user}])
    except RuntimeError as e:
        sys.stderr.write(f"  {paper['id']}: {e}; falling back to abstract\n")
        return trim(paper["abstract"], 600), None

    m_sum = re.search(r"SUMMARY:\s*(.+?)(?:\nFIGURE:|\Z)", content, re.S)
    summary = (m_sum.group(1) if m_sum else content).strip()
    m_fig = re.search(r"FIGURE:\s*(\S+)", content)
    chosen = m_fig.group(1).strip() if m_fig else "NONE"
    valid = {f["embed_path"]: f for f in figs}
    fig = valid.get(chosen) if chosen.upper() != "NONE" else None
    return summary, fig


# --------------------------------------------------------------------------- #
# Markdown assembly (deterministic)
# --------------------------------------------------------------------------- #
def authors_str(authors):
    if len(authors) <= 3:
        return ", ".join(authors)
    return ", ".join(authors[:3]) + " et al."


def secondaries(paper):
    return [name for name, _ in paper.get("assigned_topics", [])[1:4]]


def trim(s, n):
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def build_markdown(sl, summaries):
    w = sl["window"]
    top, overflow = sl["top"], sl["overflow"]
    gen_date = sl.get("generated", "")[:10]
    out = [
        f"# arXiv high-energy weekly — {w['start']} to {w['end']}",
        f"_Generated {gen_date}. Scanned {sl['n_fetched']} astro-ph papers; "
        f"{len(top)} summarized, {len(overflow)} in overflow. "
        f"Local semantic selection (SPECTER2); summaries via {MODEL}._",
        "",
    ]

    # Group top papers by primary topic; sections ordered by paper count, papers by score.
    by_topic = {}
    for p in top:
        by_topic.setdefault(p["primary_topic"], []).append(p)
    for ps in by_topic.values():
        ps.sort(key=lambda p: p["score"], reverse=True)
    section_order = sorted(by_topic, key=lambda t: (-len(by_topic[t]), t))
    sections = set(section_order)

    for topic in section_order:
        out.append(f"## {topic}\n")
        for p in by_topic[topic]:
            summary, fig = summaries[p["id"]]
            out.append(f"### {p['title']}")
            out.append(f"{authors_str(p.get('authors', []))} · "
                       f"[arXiv:{p['id']}]({p['link']}) · relevance {p['score']}")
            out.append("")
            out.append(summary)
            if fig:
                out.append(f"![{trim(fig['caption'], 160)}]({fig['embed_path']})")
            secs = secondaries(p)
            if secs:
                out.append(f"_Also relevant to: {', '.join(secs)}._")
            out.append("")
        # Cross-references: papers summarized elsewhere whose secondaries include this topic.
        xrefs = [p for p in top if p["primary_topic"] != topic and topic in secondaries(p)]
        if xrefs:
            out.append("**Also matched:**")
            for p in xrefs:
                out.append(f"- {p['title']} — summarized under *{p['primary_topic']}* · "
                           f"[arXiv:{p['id']}]({p['link']})")
            out.append("")

    if not top:
        out.append("_No papers cleared the relevance floor this week._\n")

    out.append("## Overflow (not summarized)")
    if overflow:
        ov_by_topic = {}
        for p in overflow:
            ov_by_topic.setdefault(p["primary_topic"], []).append(p)
        for topic in sorted(ov_by_topic, key=lambda t: (-len(ov_by_topic[t]), t)):
            out.append(f"\n**{topic}**")
            for p in sorted(ov_by_topic[topic], key=lambda p: p["score"], reverse=True):
                out.append(f"- {p['title']} · [arXiv:{p['id']}]({p['link']}) · {p['score']}")
    else:
        out.append("None this week.")
    return "\n".join(out) + "\n"


def main():
    if not MODEL or not BASE_URL:
        sys.exit("Set DIGEST_MODEL and DIGEST_BASE_URL (and DIGEST_API_KEY if needed). "
                 "See the header of digest.py.")
    if not os.path.exists(SHORTLIST_FILE):
        sys.exit(f"no {SHORTLIST_FILE}; run fetch.py first")
    sl = json.load(open(SHORTLIST_FILE, encoding="utf-8"))

    sys.stderr.write(f"Summarizing {len(sl['top'])} papers via {MODEL} at {BASE_URL}\n")
    summaries = {}
    for i, p in enumerate(sl["top"], 1):
        summaries[p["id"]] = summarize(p)
        sys.stderr.write(f"  [{i}/{len(sl['top'])}] {p['id']}\n")

    md = build_markdown(sl, summaries)
    os.makedirs(DIGEST_DIR, exist_ok=True)
    path = os.path.join(DIGEST_DIR, f"{sl['window']['start']}_to_{sl['window']['end']}.md")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(md)
    print(path)


if __name__ == "__main__":
    main()
