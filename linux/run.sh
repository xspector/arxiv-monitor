#!/usr/bin/env bash
# arXiv weekly monitor — fetch + semantic rank, then headless-Claude digest (Linux).
# Run by cron or a systemd user timer (see arxiv-monitor.{service,timer} in this dir).
#
# Override these with environment variables if your layout differs:
#   ARXIV_MONITOR_DIR     project root            (default: ~/arxiv-monitor)
#   ARXIV_MONITOR_PY      python interpreter      (default: python3 on PATH)
#   ARXIV_MONITOR_CLAUDE  claude CLI              (default: claude on PATH)
#   ARXIV_MONITOR_RETRY_WAIT  seconds before the one fetch retry on failure (default: 600)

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

# Optional arg: a date in the target week (e.g. `run.sh 2026-06-08`); default = previous week.
# On failure (e.g. a longer arXiv outage), wait and retry the fetch once.
WEEK_ARG=()
[ -n "${1:-}" ] && WEEK_ARG=(--week "$1")
RETRY_WAIT=${ARXIV_MONITOR_RETRY_WAIT:-600}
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

# Digest step. Default = headless Claude (no API key). Set DIGEST_BACKEND=api to use
# digest.py with any OpenAI-compatible model (DIGEST_MODEL/DIGEST_BASE_URL/DIGEST_API_KEY).
if [ "${DIGEST_BACKEND:-claude}" = "api" ]; then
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

exit "$rc"
