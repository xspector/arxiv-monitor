#!/usr/bin/env bash
# arXiv weekly monitor — fetch + semantic rank, then headless-Claude digest (Linux).
# Run by cron or a systemd user timer (see arxiv-monitor.{service,timer} in this dir).
#
# Override these with environment variables if your layout differs:
#   ARXIV_MONITOR_DIR     project root            (default: ~/arxiv-monitor)
#   ARXIV_MONITOR_PY      python interpreter      (default: python3 on PATH)
#   ARXIV_MONITOR_CLAUDE  claude CLI              (default: claude on PATH)
#
# Everything else is configured in config.toml (see config.example.toml): the digest
# backend, PDF output and the fetch-retry wait. The env vars DIGEST_BACKEND,
# ARXIV_MONITOR_PDF and ARXIV_MONITOR_RETRY_WAIT still override those config values.

MON="${ARXIV_MONITOR_DIR:-$HOME/arxiv-monitor}"
PY="${ARXIV_MONITOR_PY:-python3}"
CLAUDE="${ARXIV_MONITOR_CLAUDE:-claude}"
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin:$PATH"

# Lets the headless digest step run even if launched from a Claude session.
unset CLAUDECODE

# Headless server with no browser/keyring? Authenticate the digest step with an API
# key instead of `claude login` — uncomment and set, or put it in the systemd unit:
# export ANTHROPIC_API_KEY="sk-ant-..."

mkdir -p "$MON/logs" "$MON/digests"
cd "$MON" || exit 1
TS="$(date +%Y%m%dT%H%M%S)"
echo "=== run $TS ===" >> "$MON/logs/run.log"

# Pull shell-relevant settings from config.toml (digest backend, PDF toggle, retry
# wait). Each env var below still overrides the config value, which still overrides
# the hard fallback — so existing env-based setups keep working unchanged.
eval "$("$PY" "$MON/config.py" --sh 2>/dev/null)"
DIGEST_BACKEND_EFF=${DIGEST_BACKEND:-${CFG_DIGEST_BACKEND:-claude}}
PDF_ENABLED=${ARXIV_MONITOR_PDF:-${CFG_PDF:-0}}
RETRY_WAIT=${ARXIV_MONITOR_RETRY_WAIT:-${CFG_RETRY_WAIT:-600}}

# Optional arg: a date in the target week (e.g. `run.sh 2026-06-08`); default = previous week.
# On failure (e.g. a longer arXiv outage), wait and retry the fetch once.
WEEK_ARG=()
[ -n "${1:-}" ] && WEEK_ARG=(--week "$1")
rc=1
for attempt in 1 2; do
  "$PY" "$MON/fetch.py" "${WEEK_ARG[@]}" >> "$MON/logs/fetch_$TS.log" 2>&1
  rc=$?
  [ "$rc" -eq 0 ] && break
  if [ "$attempt" -eq 1 ]; then
    echo "$(date): fetch.py failed (rc=$rc); retrying in ${RETRY_WAIT}s" >> "$MON/logs/run.log"
    sleep "$RETRY_WAIT"
  fi
done
if [ "$rc" -ne 0 ]; then
  echo "$(date): fetch.py failed after retry (rc=$rc); see logs/fetch_$TS.log — skipping digest" \
    >> "$MON/logs/run.log"
  exit "$rc"
fi

# Best-effort: fetch candidate figures for the shortlisted papers (non-fatal).
"$PY" "$MON/figures.py" >> "$MON/logs/figures_$TS.log" 2>&1 \
  || echo "$(date): figures.py failed (non-fatal); see logs/figures_$TS.log" >> "$MON/logs/run.log"

# Digest step. Default = headless Claude (no API key). Set [run].digest_backend = "api"
# in config.toml (or DIGEST_BACKEND=api) to use digest.py with any OpenAI-compatible model.
if [ "$DIGEST_BACKEND_EFF" = "api" ]; then
  "$PY" "$MON/digest.py" >> "$MON/logs/digest_$TS.log" 2>&1
  rc=$?
else
  "$CLAUDE" -p "$(cat "$MON/digest_prompt.md")" \
    --permission-mode acceptEdits \
    --allowedTools "Read Write" \
    --add-dir "$MON" \
    >> "$MON/logs/digest_$TS.log" 2>&1
  rc=$?
fi
echo "$(date): digest step rc=$rc (see logs/digest_$TS.log)" >> "$MON/logs/run.log"

# Commit the cross-week dedup state ONLY now that a digest actually exists. fetch.py merely
# stages it (state.pending.json); promoting it here means a failed digest leaves state.json
# untouched, so those papers stay eligible for next week's run instead of being silently
# deduped away forever.
if [ "$rc" -eq 0 ]; then
  "$PY" "$MON/fetch.py" --commit-state >> "$MON/logs/run.log" 2>&1 \
    || echo "$(date): --commit-state failed (dedup state not advanced)" >> "$MON/logs/run.log"
else
  echo "$(date): digest failed — leaving state.pending.json uncommitted so this week retries" \
    >> "$MON/logs/run.log"
fi

# Optional: render the markdown digest to a formatted PDF (figures embedded). Enable via
# [run].pdf = true in config.toml (or ARXIV_MONITOR_PDF=1), and only if the digest step
# succeeded — so the default weekly output is unchanged. Needs reportlab+pillow
# (pip install -r requirements.txt); non-fatal if missing/fails.
if [ "$PDF_ENABLED" = "1" ] && [ "$rc" -eq 0 ]; then
  WIN="$("$PY" -c 'import json;w=json.load(open("shortlist.json"))["window"];print(w["start"]+"_to_"+w["end"])' 2>>"$MON/logs/run.log")"
  if [ -n "$WIN" ] && [ -f "$MON/digests/$WIN.md" ]; then
    if "$PY" "$MON/make_pdf.py" "$MON/digests/$WIN.md" >> "$MON/logs/digest_$TS.log" 2>&1; then
      echo "$(date): wrote digests/$WIN.pdf" >> "$MON/logs/run.log"
    else
      echo "$(date): make_pdf.py failed (non-fatal); see logs/digest_$TS.log" >> "$MON/logs/run.log"
    fi
  else
    echo "$(date): PDF requested but digests/$WIN.md not found; skipping" >> "$MON/logs/run.log"
  fi
fi

exit "$rc"
