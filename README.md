# arXiv weekly monitor

Automated weekly digest of new arXiv high-energy-astrophysics papers, ranked by
**local semantic similarity** to your research interests. Runs every Monday morning
on your Mac — **no API key**.

## What it does

Each Monday at 08:00 it:

1. Harvests one week (previous Mon–Fri) of `astro-ph` submissions (incl. cross-lists)
   from the arXiv OAI-PMH interface.
2. Embeds every title+abstract locally with **SPECTER2** and ranks them by similarity
   to the natural-language topic descriptions in `topics.md`.
3. Writes a Markdown digest grouped by topic — the top matches get a one-paragraph
   summary (written by a headless Claude Code run), the rest form an overflow list.

Everything runs locally and deterministically. The only call that leaves your machine
is the digest-writing step, which uses your logged-in Claude Code CLI.

## How it works

```
launchd (Mon 08:00)
  └─ run.sh
       ├─ fetch.py   → OAI-PMH harvest → SPECTER2 embed + centered-cosine rank → shortlist.json
       └─ claude -p  → reads shortlist.json + digest_prompt.md → digests/<week>.md
```

Design notes:

- **Semantic, not keyword.** Matching is by meaning, so paraphrases ("stellar tidal
  disruption" ≈ "tidal disruption event") match without curated synonym lists.
- **Mean-centering is essential.** Raw SPECTER2 cosine is anisotropic (everything ~0.9,
  no discrimination) and lets abstract "methods" anchors pull in off-domain cosmology/GW
  papers. `fetch.py` centers embeddings on the week's corpus mean, which makes similarity
  discriminative and keeps the ranking on-topic; per-topic z-scores balance the anchors.
- **Deterministic & cached.** Same inputs → same ranking. Embeddings are cached by arXiv
  id in `embeddings_cache.npz`, so re-runs (e.g. tuning thresholds) don't re-embed.

## Requirements

- macOS (uses `launchd`)
- Python 3 with `torch` + `transformers` (built against miniconda at `/opt/miniconda3`;
  `numpy` present, SPECTER2 weights ~440 MB download on first run). Apple-Silicon MPS used
  if available.
- Claude Code CLI (`claude`) logged in via `claude login` — used for the digest step.

## Setup

1. Clone into `~/arxiv-monitor`. Paths in `run.sh`, the plist, and `digest_prompt.md`
   assume this location and miniconda at `/opt/miniconda3` — adjust if different.
2. `pip install transformers`
3. Edit `topics.md` with your interests (format below).
4. Set an arXiv contact email — either `export ARXIV_CONTACT_EMAIL=you@example.com`
   or create a `contact_email.txt` file in the project dir with your address on one
   line. arXiv asks harvesting clients to identify themselves with a contact so they
   can email you about excessive use rather than IP-blocking; it's a courtesy, not
   authentication, and the script still runs without one. `contact_email.txt` is
   gitignored so your address never leaves your machine.
5. `claude login` (in a normal terminal).
6. Install the schedule:
   ```sh
   cp ~/arxiv-monitor/com.user.arxiv-monitor.plist ~/Library/LaunchAgents/
   launchctl bootstrap gui/`id -u` ~/Library/LaunchAgents/com.user.arxiv-monitor.plist
   launchctl kickstart -k gui/`id -u`/com.user.arxiv-monitor   # test-run now
   ```

## Usage

Run the whole pipeline manually:

```sh
./run.sh                 # previous week
./run.sh 2026-06-08      # the week containing this date (snaps to its Monday)
```

Run just the ranking step (writes `shortlist.json`, prints a report with `--dry-run`):

```sh
python fetch.py --dry-run               # previous week, writes nothing to state
python fetch.py --week 2026-06-08       # a specific week (snaps to its Monday)
python fetch.py --top 30                # summarize more papers
python fetch.py --start 2026-06-01 --end 2026-06-05
```

Then generate the digest from the shortlist:

```sh
claude -p "$(cat digest_prompt.md)" --permission-mode acceptEdits \
  --allowedTools "Read Write" --add-dir .
```

## Configuration

`topics.md` — one topic per line, `Name: natural-language description` (continuation
lines may be indented). Descriptions are embedded as semantic anchors; write them as you'd
describe the topic to a colleague, naming the physics/methods and what to **exclude**
(e.g. "…not generic cosmology").

Tuning knobs (constants near the top of `fetch.py`, most also CLI flags):

| Knob | Default | Meaning |
|---|---|---|
| `--top` | 25 | max papers given a full summary |
| `SUMMARY_FLOOR` | 0.40 | min centered-cosine to earn a full summary |
| `OVERFLOW_FLOOR` | 0.33 | min to appear in the overflow list |
| `GROUP_Z` | 1.5 | per-topic z-score to file a paper under a topic |
| `ASSIGN_FLOOR` | 0.30 | min similarity for a secondary topic to attach |

## Files

| File | Purpose |
|---|---|
| `fetch.py` | OAI-PMH harvest, semantic ranking → `shortlist.json` |
| `embed.py` | Local SPECTER2 embedding wrapper |
| `topics.md` | Topic descriptions (semantic anchors) |
| `digest_prompt.md` | Instructions for the headless Claude digest step |
| `run.sh` | Wrapper: fetch then digest (run by launchd) |
| `com.user.arxiv-monitor.plist` | launchd schedule (Mon 08:00) |

Generated at runtime (gitignored): `shortlist.json`, `state.json`, `embeddings_cache.npz`,
`digests/`, `logs/`.

## Notes

- The job fires only if the Mac is awake (or wakes) Monday morning and you are logged into
  macOS, so the login Keychain is unlocked for the headless `claude` call.
- "Previous week" uses arXiv announcement datestamps (Mon–Fri).
- Recall depends on your topic descriptions: semantic matching forgives phrasing, but a
  topic you never describe won't be found.
