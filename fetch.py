#!/usr/bin/env python3
"""arXiv weekly monitor — fetch + local semantic ranking (SPECTER2).

Pulls one week of astro-ph (incl. cross-lists) from arXiv OAI-PMH, embeds every
title+abstract locally with SPECTER2, scores each paper by cosine similarity to
the natural-language topic descriptions in topics.md, and writes shortlist.json
for the scheduled agent to summarize. Fully local, no API key. Embeddings are
cached by arXiv id so re-runs (e.g. tuning thresholds) don't re-embed.

Usage:
    fetch.py                                    # previous Mon-Fri; shortlist + STAGED state
    fetch.py --dry-run                          # writes nothing to state; prints calibration report
    fetch.py --dry-run --start D --end D        # target a specific window (YYYY-MM-DD)
    fetch.py --top 30 --summary-floor 0.62 --overflow-floor 0.50
    fetch.py --commit-state                     # promote staged state after a digest is written

Dedup state is two-phase: an automatic run STAGES it in state.pending.json, and run.sh
promotes it to state.json with --commit-state only once the digest actually exists. A
failed digest therefore leaves state.json untouched and that week gets retried, rather
than being silently marked "already summarized". See commit_state().
"""

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import ssl
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

import config

HERE = os.path.dirname(os.path.abspath(__file__))
TOPICS_FILE = os.path.join(HERE, "topics.md")
STATE_FILE = os.path.join(HERE, "state.json")
# Cross-week dedup state is staged here first and only promoted to STATE_FILE once the
# digest has actually been written (`fetch.py --commit-state`, run by run.sh). Committing
# it at fetch time instead would mean a later digest failure silently marked that week's
# papers as "already summarized", dropping them from every future digest.
STATE_PENDING_FILE = os.path.join(HERE, "state.pending.json")
SHORTLIST_FILE = os.path.join(HERE, "shortlist.json")
SHORTLIST_DRYRUN = os.path.join(HERE, "shortlist.dryrun.json")
CACHE_FILE = os.path.join(HERE, "embeddings_cache.npz")

OAI_ENDPOINT = config.get("arxiv", "oai_endpoint")
OAI_SET = config.get("arxiv", "oai_set")
OAI_PREFIX = config.get("arxiv", "oai_prefix")


def _arxiv_user_agent():
    """arXiv asks harvesting clients to identify themselves with a contact email so
    they can reach you about excessive use instead of silently IP-blocking. Sourced,
    in order, from the ARXIV_CONTACT_EMAIL env var, then [arxiv].contact_email in
    config.toml, then a local (gitignored) contact_email.txt.
    """
    email = os.environ.get("ARXIV_CONTACT_EMAIL", "").strip()
    if not email:
        email = str(config.get("arxiv", "contact_email") or "").strip()
    if not email:
        path = os.path.join(HERE, "contact_email.txt")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                email = fh.read().strip()
    if email:
        return f"arxiv-monitor/1.0 (mailto:{email})"
    sys.stderr.write("NOTE: no arXiv contact email set (ARXIV_CONTACT_EMAIL env var, "
                     "config.toml, or contact_email.txt) — see README. Proceeding without one.\n")
    return "arxiv-monitor/1.0"


USER_AGENT = _arxiv_user_agent()

# Tunables — edit these in config.toml, not here (these just read the loaded values).
TOP_N = config.get("scoring", "top_n")
GROUP_Z = config.get("scoring", "group_z")                 # min per-topic z-score to file a paper under a topic
ASSIGN_FLOOR = config.get("scoring", "assign_floor")       # min centered-cosine for a SECONDARY topic to attach
PRIORITY_K = config.get("priority", "k")                   # guaranteed summaries per '*'-marked priority topic
PRIORITY_FLOOR = config.get("priority", "floor")           # min centered-cosine for a priority-topic paper to be guaranteed
SUMMARY_FLOOR = config.get("scoring", "summary_floor")     # min centered-cosine to earn a full summary
OVERFLOW_FLOOR = config.get("scoring", "overflow_floor")   # min centered-cosine to appear in overflow at all
PAGE_SLEEP = config.get("arxiv", "page_sleep")
OAI_TIMEOUT = config.get("arxiv", "oai_timeout")           # per-request read timeout; a week's OAI page can be slow
MAX_RETRIES = config.get("arxiv", "max_retries")           # retries for HTTP 503 and transient network timeouts

OAI_NS = "{http://www.openarchives.org/OAI/2.0/}"
ARX_NS = "{http://arxiv.org/OAI/arXiv/}"


def _ssl_context():
    """Build an SSL context with a real CA bundle.

    On macOS, a python.org-installed Python ships its own OpenSSL but doesn't
    point it at any root certificates until you run that build's "Install
    Certificates.command" — until then, every HTTPS request fails with
    CERTIFICATE_VERIFY_FAILED, regardless of this script. Prefer certifi's
    bundle if it's installed (pip install certifi) so this works out of the
    box on any Python; fall back to the interpreter's default context
    otherwise (fine on Homebrew/Linux Python, which use the system store).
    """
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


SSL_CONTEXT = _ssl_context()


# --------------------------------------------------------------------------- #
# Date window
# --------------------------------------------------------------------------- #
def previous_week(ref):
    this_monday = ref - dt.timedelta(days=ref.weekday())
    prev_monday = this_monday - dt.timedelta(days=7)
    return prev_monday, prev_monday + dt.timedelta(days=4)


# --------------------------------------------------------------------------- #
# Topic descriptions (semantic anchors)
# --------------------------------------------------------------------------- #
def load_topics(path):
    """Parse 'Name: description' (indented continuation lines allowed) -> [(name, desc, priority)].

    A leading '*' on the topic name marks a PRIORITY topic; the '*' is stripped from the
    name used for the anchor and grouping.
    """
    topics = []
    cur_name, cur_desc, cur_prio = None, [], False

    def commit():
        nonlocal cur_name, cur_desc, cur_prio
        if cur_name and cur_desc:
            topics.append((cur_name, " ".join(cur_desc).strip(), cur_prio))
        cur_name, cur_desc, cur_prio = None, [], False

    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            stripped = raw.strip()
            if not stripped or stripped.startswith("#"):
                commit()
                continue
            if raw[:1].isspace() and cur_name:          # continuation line
                cur_desc.append(stripped)
            elif ":" in raw:
                commit()
                name, desc = raw.split(":", 1)
                name = name.strip()
                cur_prio = name.startswith("*")
                cur_name, cur_desc = name.lstrip("*").strip(), [desc.strip()]
    commit()
    if not topics:
        sys.exit(f"No topics parsed from {path}")
    return topics


# --------------------------------------------------------------------------- #
# OAI-PMH harvest
# --------------------------------------------------------------------------- #
def oai_request(params):
    url = OAI_ENDPOINT + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    last = None
    for attempt in range(MAX_RETRIES):
        try:
            with urllib.request.urlopen(req, timeout=OAI_TIMEOUT, context=SSL_CONTEXT) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 503:
                wait = int(e.headers.get("Retry-After", 20))
                sys.stderr.write(f"  arXiv 503; sleeping {wait}s "
                                 f"(retry {attempt + 1}/{MAX_RETRIES})\n")
                time.sleep(wait)
                continue
            raise
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            # SSL cert verification failures arrive here wrapped in URLError (or, on
            # some platforms, as a bare SSLCertVerificationError) — they're not
            # transient, so fail fast instead of burning all the retries on them.
            reason = getattr(e, "reason", e)
            if isinstance(reason, ssl.SSLCertVerificationError) or \
                    "CERTIFICATE_VERIFY_FAILED" in str(e):
                raise RuntimeError(
                    "SSL certificate verification failed and certifi isn't installed "
                    "to work around it. Run: pip install certifi   (or, if this is a "
                    "python.org-installed Python, run its 'Install Certificates.command' "
                    f"in /Applications/Python */). Original error: {e}"
                )
            # transient network error or read timeout — back off and retry
            last = e
            wait = min(45, 8 * (attempt + 1))
            sys.stderr.write(f"  network error ({e}); sleeping {wait}s "
                             f"(retry {attempt + 1}/{MAX_RETRIES})\n")
            time.sleep(wait)
            continue
    raise RuntimeError(f"arXiv OAI: exhausted retries ({last})")


def harvest(start, end):
    params = {
        "verb": "ListRecords", "set": OAI_SET, "metadataPrefix": OAI_PREFIX,
        "from": start.isoformat(), "until": end.isoformat(),
    }
    page = 0
    while True:
        page += 1
        sys.stderr.write(f"  fetching OAI page {page}...\n")
        root = ET.fromstring(oai_request(params))

        err = root.find(f"{OAI_NS}error")
        if err is not None:
            if err.get("code", "") == "noRecordsMatch":
                return
            raise RuntimeError(f"OAI error [{err.get('code')}]: {err.text}")

        lr = root.find(f"{OAI_NS}ListRecords")
        if lr is None:
            return
        for rec in lr.findall(f"{OAI_NS}record"):
            parsed = parse_record(rec)
            if parsed:
                yield parsed

        token_el = lr.find(f"{OAI_NS}resumptionToken")
        token = token_el.text.strip() if token_el is not None and token_el.text else ""
        if not token:
            return
        params = {"verb": "ListRecords", "resumptionToken": token}
        time.sleep(PAGE_SLEEP)


def parse_record(rec):
    header = rec.find(f"{OAI_NS}header")
    if header is not None and header.get("status") == "deleted":
        return None
    datestamp = header.findtext(f"{OAI_NS}datestamp", "") if header is not None else ""

    md = rec.find(f"{OAI_NS}metadata")
    arx = md.find(f"{ARX_NS}arXiv") if md is not None else None
    if arx is None:
        return None

    arxiv_id = arx.findtext(f"{ARX_NS}id", "").strip()
    authors = []
    authors_el = arx.find(f"{ARX_NS}authors")
    if authors_el is not None:
        for a in authors_el.findall(f"{ARX_NS}author"):
            full = (a.findtext(f"{ARX_NS}forenames", "").strip() + " "
                    + a.findtext(f"{ARX_NS}keyname", "").strip()).strip()
            if full:
                authors.append(full)

    return {
        "id": arxiv_id,
        "title": norm_ws(arx.findtext(f"{ARX_NS}title", "")),
        "abstract": norm_ws(arx.findtext(f"{ARX_NS}abstract", "")),
        "authors": authors,
        "categories": arx.findtext(f"{ARX_NS}categories", "").split(),
        "created": arx.findtext(f"{ARX_NS}created", "").strip(),
        "updated": arx.findtext(f"{ARX_NS}updated", "").strip(),
        "datestamp": datestamp,
        "link": f"https://arxiv.org/abs/{arxiv_id}",
    }


def norm_ws(text):
    return re.sub(r"\s+", " ", text or "").strip()


# --------------------------------------------------------------------------- #
# Embedding cache (by arXiv id)
# --------------------------------------------------------------------------- #
def load_cache(path):
    import numpy as np
    if not os.path.exists(path):
        return {}
    try:
        npz = np.load(path, allow_pickle=False)
        return dict(zip(npz["ids"].tolist(), npz["vecs"]))
    except Exception:
        return {}


def save_cache(path, cache):
    import numpy as np
    if not cache:
        return
    ids = list(cache.keys())
    np.savez(path, ids=np.array(ids), vecs=np.vstack([cache[i] for i in ids]))


def format_paper(rec, sep):
    return f"{rec['title']}{sep}{rec['abstract']}"


def commit_state():
    """Promote state.pending.json -> state.json atomically. Returns a process exit code.

    Called via `fetch.py --commit-state` once the digest for the fetched week has actually
    been written. Splitting the write from the commit makes the failure mode safe: if the
    digest step dies (auth failure, crash, machine sleeping), the pending file is simply
    never promoted, so next week's run still sees those papers as unsummarized and they get
    another chance — instead of being silently deduped away forever.

    A no-op (exit 0) when nothing is pending, so it's safe to call unconditionally and to
    re-run."""
    if not os.path.exists(STATE_PENDING_FILE):
        sys.stderr.write("No pending state to commit.\n")
        return 0
    try:                                          # validate before overwriting real state
        with open(STATE_PENDING_FILE, encoding="utf-8") as fh:
            pending = json.load(fh)
        if not isinstance(pending.get("processed_ids"), list):
            raise ValueError("missing processed_ids")
    except (json.JSONDecodeError, OSError, ValueError, AttributeError) as e:
        sys.stderr.write(f"Refusing to commit malformed {STATE_PENDING_FILE}: {e}\n")
        return 1
    os.replace(STATE_PENDING_FILE, STATE_FILE)    # atomic on POSIX
    sys.stderr.write(f"Committed {len(pending['processed_ids'])} processed ids "
                     f"to {STATE_FILE}\n")
    return 0


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--week", metavar="YYYY-MM-DD",
                    help="cover the Mon-Fri week containing this date (snaps to its "
                         "Monday); default is the previous week")
    ap.add_argument("--start", help="explicit window start (overrides --week)")
    ap.add_argument("--end", help="explicit window end (overrides --week)")
    ap.add_argument("--top", type=int, default=TOP_N,
                    help=f"max papers to fully summarize (default {TOP_N})")
    ap.add_argument("--group-threshold", type=float, default=GROUP_Z,
                    help="min per-topic z-score to file a paper under a topic")
    ap.add_argument("--summary-floor", type=float, default=SUMMARY_FLOOR,
                    help="min centered-cosine score to be eligible for a full summary")
    ap.add_argument("--overflow-floor", type=float, default=OVERFLOW_FLOOR,
                    help="min centered-cosine score to appear in the overflow list at all")
    ap.add_argument("--commit-state", action="store_true",
                    help="promote state.pending.json to state.json and exit; run this only "
                         "after the digest has been written successfully (run.sh does it "
                         "for you). No-op if nothing is pending.")
    args = ap.parse_args()
    if args.commit_state:
        sys.exit(commit_state())
    if args.top < 1:
        ap.error("--top must be >= 1")

    if args.start and args.end:
        start, end = dt.date.fromisoformat(args.start), dt.date.fromisoformat(args.end)
    elif args.week:
        d = dt.date.fromisoformat(args.week)
        start = d - dt.timedelta(days=d.weekday())          # snap to that week's Monday
        end = start + dt.timedelta(days=4)
        if d.weekday() != 0:
            sys.stderr.write(f"--week {args.week} is not a Monday; using its week "
                             f"{start}..{end}\n")
    else:
        start, end = previous_week(dt.date.today())

    # An explicit window (--week / --start+--end) is an ad-hoc/back-fill request: skip the
    # cross-week dedup against state.json and don't update it, so manual re-runs are
    # repeatable. Only the automatic previous-week run participates in dedup.
    manual = bool(args.week or (args.start and args.end))
    sys.stderr.write(f"Window (announcement datestamp): {start} .. {end}\n")
    if manual and not args.dry_run:
        sys.stderr.write("Explicit window: ignoring state.json dedup, not updating it.\n")
    topics = load_topics(TOPICS_FILE)
    sys.stderr.write(f"Loaded {len(topics)} topic descriptions\n")

    processed = set()
    if not args.dry_run and not manual and os.path.exists(STATE_FILE):
        try:
            processed = set(json.load(open(STATE_FILE)).get("processed_ids", []))
        except (json.JSONDecodeError, OSError):
            pass

    # Harvest
    records = {}
    try:
        for rec in harvest(start, end):
            if rec["id"]:
                records[rec["id"]] = rec
    except Exception as e:
        sys.stderr.write(f"FETCH FAILED: {e}\n")
        sys.exit(2)
    recs = list(records.values())
    n_fetched = len(recs)
    sys.stderr.write(f"Fetched {n_fetched} unique records\n")
    if n_fetched == 0:
        sys.exit("No records in window.")

    # Embed (papers via cache, anchors fresh)
    import numpy as np
    import embed as emb
    cache = load_cache(CACHE_FILE)
    missing = [r for r in recs if r["id"] not in cache]
    if missing:
        sys.stderr.write(f"Embedding {len(missing)} new papers "
                         f"({n_fetched - len(missing)} cached)...\n")
        sep = emb.sep_token()
        vecs = emb.embed([format_paper(r, sep) for r in missing])
        for r, v in zip(missing, vecs):
            cache[r["id"]] = v
        save_cache(CACHE_FILE, cache)
    paper_mat = np.vstack([cache[r["id"]] for r in recs])

    sys.stderr.write("Embedding topic anchors...\n")
    anchor_mat = emb.embed([f"{name}. {desc}" for name, desc, _ in topics])

    # Mean-center to counter embedding anisotropy. Raw SPECTER2 cosine is ~0.9 for
    # everything (no discrimination) and lets abstract "methods" anchors pull in
    # off-domain cosmology/GW papers. Centering on the week's corpus mean makes
    # cosine discriminative; per-topic z-scores then balance anchors so no single
    # topic dominates topic assignment. (Verified: off-domain top-15 7/15 -> 0/15.)
    mu = paper_mat.mean(axis=0, keepdims=True)
    Pc = paper_mat - mu
    Pc /= (np.linalg.norm(Pc, axis=1, keepdims=True) + 1e-9)
    Ac = anchor_mat - mu
    Ac /= (np.linalg.norm(Ac, axis=1, keepdims=True) + 1e-9)
    cen = Pc @ Ac.T                                       # (N, T) centered cosine
    zc = (cen - cen.mean(axis=0, keepdims=True)) / (cen.std(axis=0, keepdims=True) + 1e-9)

    # Score = best centered-cosine over topics; assignment = topics where the
    # paper is a per-topic z-score outlier (>= group-threshold).
    results = []
    for i, r in enumerate(recs):
        order = np.argsort(-cen[i])
        best = int(order[0])
        # Primary is always kept; a secondary topic attaches only if the paper is a
        # per-topic z-outlier AND absolutely related (>= ASSIGN_FLOOR). Without the
        # absolute floor, broad "name-dropping" abstracts attach to ~everything.
        assigned = [(topics[best][0], round(float(cen[i, best]), 4))]
        for j in order[1:]:
            if zc[i, j] >= args.group_threshold and cen[i, j] >= ASSIGN_FLOOR:
                assigned.append((topics[j][0], round(float(cen[i, j]), 4)))
        results.append(dict(
            r, score=round(float(cen[i, best]), 4),
            primary_topic=topics[best][0], assigned_topics=assigned,
        ))

    fresh = [r for r in results if r["id"] not in processed]
    ranked = sorted(fresh, key=lambda r: r["score"], reverse=True)

    above_s = [r for r in ranked
               if args.summary_floor is None or r["score"] >= args.summary_floor]
    top = above_s[:args.top]
    base_n = len(top)

    # Priority topics (marked '*' in topics.md): guarantee up to PRIORITY_K papers whose
    # primary topic is a priority topic and which clear PRIORITY_FLOOR, even if the global
    # cap would drop them. Added on top of the global selection.
    priority_names = {name for name, _, prio in topics if prio}
    if priority_names:
        chosen = {r["id"] for r in top}
        have = {n: sum(1 for x in top if x["primary_topic"] == n) for n in priority_names}
        for r in ranked:
            n = r["primary_topic"]
            if (n in priority_names and r["id"] not in chosen
                    and r["score"] >= PRIORITY_FLOOR and have[n] < PRIORITY_K):
                top.append(r)
                chosen.add(r["id"])
                have[n] += 1
        top.sort(key=lambda r: r["score"], reverse=True)
    if len(top) > base_n:
        sys.stderr.write(f"Priority: guaranteed {len(top) - base_n} extra paper(s) for "
                         f"{', '.join(sorted(priority_names))}.\n")

    top_ids = {r["id"] for r in top}
    overflow = [r for r in ranked if r["id"] not in top_ids
                and (args.overflow_floor is None or r["score"] >= args.overflow_floor)]

    shortlist = {
        "generated": dt.datetime.now().isoformat(timespec="seconds"),
        "window": {"start": start.isoformat(), "end": end.isoformat()},
        "model": emb.MODEL,
        "n_fetched": n_fetched,
        "n_matched": len(top) + len(overflow),
        "top": [project_top(m) for m in top],
        "overflow": [project_overflow(m) for m in overflow],
    }

    out_file = SHORTLIST_DRYRUN if args.dry_run else SHORTLIST_FILE
    with open(out_file, "w", encoding="utf-8") as fh:
        json.dump(shortlist, fh, indent=2, ensure_ascii=False)
    sys.stderr.write(f"Wrote {out_file}\n")

    if not args.dry_run and not manual:
        state = {
            "last_run": shortlist["generated"],
            "last_window": shortlist["window"],
            "processed_ids": sorted(processed | top_ids | {m["id"] for m in overflow}),
        }
        # Staged, NOT committed: `fetch.py --commit-state` promotes this to state.json
        # after the digest is written. See commit_state() for why.
        json.dump(state, open(STATE_PENDING_FILE, "w"), indent=2)
        sys.stderr.write(f"Staged dedup state in {STATE_PENDING_FILE} "
                         f"(commit with --commit-state after the digest succeeds)\n")

    report(shortlist, topics, ranked, args)


def project_top(m):
    return {
        "id": m["id"], "title": m["title"], "authors": m["authors"],
        "abstract": m["abstract"], "link": m["link"], "categories": m["categories"],
        "created": m["created"], "score": m["score"],
        "primary_topic": m["primary_topic"], "assigned_topics": m["assigned_topics"],
    }


def project_overflow(m):
    return {
        "id": m["id"], "title": m["title"], "link": m["link"],
        "score": m["score"], "primary_topic": m["primary_topic"],
        "assigned_topics": m["assigned_topics"],
    }


def report(sl, topics, ranked, args):
    import numpy as np
    w = sl["window"]
    scores = np.array([r["score"] for r in ranked]) if ranked else np.array([0.0])
    line = "=" * 66
    print(line)
    print(f" SEMANTIC {'DRY-RUN' if args.dry_run else 'RUN'}  window "
          f"{w['start']} .. {w['end']}  model {sl['model']}")
    print(line)
    print(f" Fetched: {sl['n_fetched']}   group-threshold: {args.group_threshold}")
    extra = " +priority" if len(sl["top"]) > args.top else ""
    print(f" Summarized: {len(sl['top'])} (cap {args.top}{extra})   "
          f"overflow: {len(sl['overflow'])}")
    print(f" summary-floor: {args.summary_floor}   overflow-floor: {args.overflow_floor}")

    print("\n Similarity-score distribution (max-topic score per paper):")
    for p in (50, 75, 90, 95, 99):
        print(f"   p{p:<2} = {np.percentile(scores, p):.3f}")
    print(f"   max = {scores.max():.3f}   min = {scores.min():.3f}")

    print(f"\n Papers filed per topic (sim >= {args.group_threshold}):")
    counts = {name: 0 for name, _, _ in topics}
    for r in ranked:
        for name, _ in r["assigned_topics"]:
            counts[name] += 1
    for name, c in sorted(counts.items(), key=lambda kv: kv[1], reverse=True):
        print(f"   {c:4d}  {name:<32} {'#' * min(c, 50)}")

    print(f"\n Top {len(sl['top'])} by similarity:")
    for i, m in enumerate(sl["top"], 1):
        tops = ", ".join(f"{n}:{s}" for n, s in m["assigned_topics"][:3]) \
            or f"(none>={args.group_threshold}; best {m['primary_topic']})"
        print(f"  {i:2d}. {m['score']:.3f}  {trunc(m['title'], 66)}")
        print(f"       {tops}")

    if len(ranked) > len(sl["top"]):
        print("\n Just below the cap (calibration aid):")
        for m in ranked[len(sl["top"]):len(sl["top"]) + 5]:
            print(f"   {m['score']:.3f}  {trunc(m['title'], 70)}")
    print(line)


def trunc(s, n):
    return s if len(s) <= n else s[: n - 1] + "…"


if __name__ == "__main__":
    main()
