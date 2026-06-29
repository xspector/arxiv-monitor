# arXiv weekly monitor

Automated weekly digest of new arXiv high-energy-astrophysics papers, ranked by
**local semantic similarity** to your research interests. Runs every Monday morning
on your Mac — **no API key**. A Linux port (cron / systemd) is included but **untested**.

## What it does

Each Monday at 08:00 it:

1. Harvests one week (previous Mon–Fri) of `astro-ph` submissions (incl. cross-lists)
   from the arXiv OAI-PMH interface.
2. Embeds every title+abstract locally with **SPECTER2** and ranks them by similarity
   to the natural-language topic descriptions in `topics.md`.
3. Writes a Markdown digest grouped by topic — the top matches get a one-paragraph
   summary (written by a headless Claude Code run) and an illustrative figure where one
   fits; the rest form an overflow list. Priority topics are guaranteed a slot.

Everything runs locally and deterministically. The only call that leaves your machine
is the digest-writing step, which uses your logged-in Claude Code CLI — swappable for any
OpenAI-compatible model (see [Alternative model backend](#alternative-model-backend)).

## How it works

```
launchd (Mon 08:00)
  └─ run.sh
       ├─ fetch.py    → OAI-PMH harvest → SPECTER2 embed + centered-cosine rank → shortlist.json
       ├─ figures.py  → candidate figures+captions from each paper's arXiv HTML → shortlist.json
       └─ claude -p   → reads shortlist.json + digest_prompt.md, picks/embeds a figure → digests/<week>.md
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

- macOS (uses `launchd`); a Linux port via cron/systemd is included but untested — see
  [Running on Linux](#running-on-linux)
- Python 3 with `torch` + `transformers` (built against miniconda at `/opt/miniconda3`;
  `numpy` present, SPECTER2 weights ~440 MB download on first run). Apple-Silicon MPS used
  if available.
- Claude Code CLI (`claude`) logged in via `claude login` — used for the digest step; or
  swap in any OpenAI-compatible model (see [Alternative model backend](#alternative-model-backend)).

## Setup

1. Clone into `~/arxiv-monitor`. The plist uses `$HOME`, so it needs no per-user editing.
   `run.sh` defaults to miniconda Python at `/opt/miniconda3` and `claude` at
   `~/.local/bin/claude`; override with `ARXIV_MONITOR_PY` / `ARXIV_MONITOR_CLAUDE` /
   `ARXIV_MONITOR_DIR` (e.g. in your shell, or the plist's `EnvironmentVariables`) if your
   layout differs.
2. `pip install transformers`
3. Edit `topics.md` with your interests (format below).
4. Set an arXiv contact email — either `export ARXIV_CONTACT_EMAIL=you@example.com`
   or create a `contact_email.txt` file in the project dir with your address on one
   line. arXiv asks harvesting clients to identify themselves with a contact so they
   can email you about excessive use rather than IP-blocking; it's a courtesy, not
   authentication, and the script still runs without one. `contact_email.txt` is
   gitignored so your address never leaves your machine.
5. **Log in to Claude** so the digest step can run unattended — see
   [Authentication](#authentication) below. The short version: run `claude login`
   from a **plain terminal** (not inside a Claude session), then verify it persists.
   (Prefer a different model? Skip this and use the
   [Alternative model backend](#alternative-model-backend) instead.)
6. Install the schedule:
   ```sh
   cp ~/arxiv-monitor/com.user.arxiv-monitor.plist ~/Library/LaunchAgents/
   launchctl bootstrap gui/`id -u` ~/Library/LaunchAgents/com.user.arxiv-monitor.plist
   launchctl kickstart -k gui/`id -u`/com.user.arxiv-monitor   # test-run now
   ```

## Authentication

The digest step runs `claude` non-interactively (`claude -p`). There is **no API key**:
it uses your logged-in Claude Code credentials, stored in the macOS **Keychain**. You do
**not** need to keep any terminal open — a scheduled launchd process reads the Keychain on
its own.

The one subtlety that causes nearly all the confusion: **log in from a plain shell.** A
login performed *inside* a running Claude Code session — or in any terminal whose
environment has been redirected (e.g. a managed/staging setup) — is per-process and will
**not** persist for an unattended launchd job, even though it appears to work in that
session.

1. **Open a plain Terminal** (Terminal.app or iTerm). You should see an ordinary shell
   prompt where typing `whoami` just prints your username. If instead you see the Claude
   chat interface (boxes, `⏺` blocks), you're inside a Claude session — exit it first with
   `/exit` (or Ctrl-C twice).

2. **Run the login command.** This is a *shell command*, not text typed into a Claude chat
   (typing "login" into a chat just makes the assistant ask what you mean):
   ```sh
   claude login
   ```
   Complete the browser sign-in with your Claude account.

3. **Verify it persists for an unattended process.** Open a *second*, separate plain
   terminal and run:
   ```sh
   claude -p 'say hi'
   ```
   It must reply (e.g. "Hi!"), not "Not logged in". Because the credential lives in the
   Keychain, every new process — including the Monday launchd job — shares it. If this
   second-terminal check works, you're set; the `launchctl kickstart` above is the final
   end-to-end confirmation (it should write a digest into `digests/`).

**Runtime requirement:** the credential is in your *login* Keychain, which is unlocked only
while you are logged in to macOS. So on Monday morning the Mac must be **awake (or wake)
and logged in** — a locked screen is fine, a logged-out machine is not.

**Troubleshooting — "Not logged in" from a clean second terminal:**

- Confirm the terminal really is plain: `env | grep -iE 'STAGING|ANTHROPIC_BASE_URL'`
  should print **nothing**. If it prints something, that terminal is redirected to a
  different backend; the login won't match. Log in from a terminal where this is empty.
- A login done inside a Claude session won't persist — redo it from a plain shell.
- If a clean terminal still fails after a fresh `claude login`, your environment may not
  support non-interactive Keychain access. Fall back to an API key for the digest step:
  set `ANTHROPIC_API_KEY` and have `run.sh` `export` it before the `claude -p` call.

## Running on Linux

The Python pipeline is cross-platform; only the scheduler, the wrapper shell, and the
credential model differ. Ready-to-use files are in [`linux/`](linux/). **These are provided
untested on Linux** — verify the schedule fires and the digest writes on your machine.

1. **Wrapper:** use `linux/run.sh` (bash) instead of the macOS zsh `run.sh`. It reads the
   same `--week`/no-arg interface. Override `ARXIV_MONITOR_PY` (e.g. your conda `python3`),
   `ARXIV_MONITOR_CLAUDE`, or `ARXIV_MONITOR_DIR` if your layout differs.

2. **Schedule** — two options:
   - **systemd user timer (recommended)** — recovers a run missed while the machine was off
     (`Persistent=true`), the closest equivalent to launchd:
     ```sh
     mkdir -p ~/.config/systemd/user
     cp linux/arxiv-monitor.{service,timer} ~/.config/systemd/user/
     systemctl --user daemon-reload
     systemctl --user enable --now arxiv-monitor.timer
     loginctl enable-linger "$USER"                 # run without an active login session (servers)
     systemctl --user start arxiv-monitor.service   # test-run now
     ```
   - **cron** — simplest, but does *not* recover missed runs. See `linux/crontab.example`.

3. **GPU:** `embed.py` auto-selects CUDA if available, else CPU (CPU handles a week in a
   minute or two; no GPU required).

4. **Auth** — the part that differs most from macOS:
   - **Linux desktop** (browser + keyring): `claude login` works as on macOS; the same
     "log in from a plain shell" rule and keyring-unlock caveat apply.
   - **Headless server** (no GUI): the OAuth browser flow is awkward and there may be no
     unlocked keyring for an unattended job. Use an **API key** instead — set
     `ANTHROPIC_API_KEY` in the systemd unit (`Environment=...`) or export it in
     `linux/run.sh` — and the keyring question disappears. When Claude stores credentials in
     a plain file (`~/.claude/.credentials.json`), an unattended job can also read them with
     no GUI-login requirement, which is simpler than macOS.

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
(e.g. "…not generic cosmology"). Prefix a topic name with `*` to make it a **priority
topic**: its top papers (up to `PRIORITY_K`, above `PRIORITY_FLOOR`) are guaranteed a full
summary each week, even if the global top-N would otherwise edge them out.

Tuning knobs (constants near the top of `fetch.py`, most also CLI flags):

| Knob | Default | Meaning |
|---|---|---|
| `--top` | 25 | max papers given a full summary |
| `SUMMARY_FLOOR` | 0.40 | min centered-cosine to earn a full summary |
| `OVERFLOW_FLOOR` | 0.33 | min to appear in the overflow list |
| `GROUP_Z` | 1.5 | per-topic z-score to file a paper under a topic |
| `ASSIGN_FLOOR` | 0.30 | min similarity for a secondary topic to attach |
| `PRIORITY_K` | 3 | papers per `*`-priority topic guaranteed a summary |
| `PRIORITY_FLOOR` | 0.35 | min centered-cosine for a priority-topic paper to qualify |

## Figures

The digest embeds up to one figure per paper. `figures.py` (run between `fetch.py` and the
digest step) pulls candidate figures + captions from each shortlisted paper's arXiv HTML
build (with an `ar5iv` fallback) into `digests/figures/<id>/` and records them in
`shortlist.json`. The digest agent then picks the most illustrative candidate by caption,
visually verifies it, and embeds it — or embeds none, so you only get figures worth showing.

- Stdlib only; no extra dependencies.
- Papers without an HTML build (often the very newest, or older pre-LaTeXML papers) get no
  figure — typically ~90% coverage of candidates, fewer actually embedded.
- `N_CANDIDATES` in `figures.py` (default 3) trades quality against runtime: the digest step
  views images, so more candidates = a slower, costlier Monday run.
- Images are stored locally and gitignored. arXiv figures are author-copyrighted under
  arXiv's licence — embedding them in your **personal** digest is fine, but don't publish or
  commit them.

## Alternative model backend

By default the digest is written by the headless Claude CLI (no API key). To use a
**different model**, set `DIGEST_BACKEND=api`: `run.sh` then calls `digest.py`, which talks
to any **OpenAI-compatible** `/v1/chat/completions` endpoint — OpenAI, Anthropic's compat
endpoint, or a local server (Ollama `http://localhost:11434/v1`, vLLM, LM Studio,
llama.cpp). Stdlib only.

```sh
export DIGEST_BACKEND=api
export DIGEST_MODEL=gpt-4o-mini                    # or e.g. llama3.1:70b
export DIGEST_BASE_URL=https://api.openai.com/v1   # or http://localhost:11434/v1
export DIGEST_API_KEY=sk-...                        # omit for keyless local servers
./run.sh
```

Differences from the default Claude backend:

- The digest **structure** (grouping, cross-references, overflow) is assembled in Python, so
  it works with weaker models — the model only writes each paper's summary paragraph.
- Figure selection is by **caption** (no vision) here, vs. visual verification with Claude.
- Summary quality scales with the model you choose.
- A local model (Ollama/llama.cpp) makes the pipeline **fully local — no API key, no
  Keychain/login** at all.

## Files

| File | Purpose |
|---|---|
| `fetch.py` | OAI-PMH harvest, semantic ranking → `shortlist.json` |
| `embed.py` | Local SPECTER2 embedding wrapper |
| `figures.py` | Pulls candidate figures from arXiv HTML for the digest agent to pick from |
| `topics.md` | Topic descriptions (semantic anchors) |
| `digest_prompt.md` | Instructions for the headless Claude digest step |
| `digest.py` | Alternative digest backend for any OpenAI-compatible model (`DIGEST_BACKEND=api`) |
| `run.sh` | Wrapper: fetch then digest (run by launchd) |
| `com.user.arxiv-monitor.plist` | launchd schedule (Mon 08:00) |
| `linux/` | Bash wrapper + systemd/cron files for the (untested) Linux port |

Generated at runtime (gitignored): `shortlist.json`, `state.json`, `embeddings_cache.npz`,
`digests/`, `logs/`.

## Notes

- The job fires only if the Mac is awake (or wakes) Monday morning and you are logged into
  macOS, so the login Keychain is unlocked for the headless `claude` call.
- "Previous week" uses arXiv announcement datestamps (Mon–Fri).
- Fetch resilience: `fetch.py` retries transient OAI timeouts/network errors with backoff;
  if the fetch still fails, `run.sh` waits ~10 min (`ARXIV_MONITOR_RETRY_WAIT`, default 600s)
  and retries the fetch once before skipping the week. Check `logs/run.log` if a week is missing.
- Cross-week dedup: the automatic previous-week run skips papers already summarized
  (tracked in `state.json`), so nothing repeats across consecutive weeks. An explicit week
  (`./run.sh <date>`, or `fetch.py --week`/`--start`/`--end`) ignores and doesn't update
  that history, so back-fills and re-runs are repeatable.
- Recall depends on your topic descriptions: semantic matching forgives phrasing, but a
  topic you never describe won't be found.
