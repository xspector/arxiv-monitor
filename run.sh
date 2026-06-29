#!/bin/zsh
# arXiv weekly monitor — fetch + semantic rank, then headless-Claude digest.
# Invoked by launchd every Monday 08:00 (com.user.arxiv-monitor). Fully local; the
# digest step uses the logged-in Claude Code auth, so NO ANTHROPIC_API_KEY is needed.

# Override these with environment variables if your layout differs (e.g. in the plist's
# EnvironmentVariables, or your shell): ARXIV_MONITOR_DIR / _PY / _CLAUDE.
MON="${ARXIV_MONITOR_DIR:-$HOME/arxiv-monitor}"
PY="${ARXIV_MONITOR_PY:-/opt/miniconda3/bin/python}"
CLAUDE="${ARXIV_MONITOR_CLAUDE:-$HOME/.local/bin/claude}"
export PATH="/opt/homebrew/bin:$HOME/.local/bin:/opt/miniconda3/bin:/usr/bin:/bin:/usr/sbin:/sbin"
# Defensive: allow the headless digest step even if invoked from a Claude session.
unset CLAUDECODE

mkdir -p "$MON/logs" "$MON/digests"
cd "$MON" || exit 1
TS="$(date +%Y%m%dT%H%M%S)"
echo "=== run $TS ===" >> "$MON/logs/run.log"

# 1) Deterministic fetch + local SPECTER2 ranking -> shortlist.json (+ state.json).
#    Optional arg: a date in the target week (e.g. `run.sh 2026-06-08`); default = previous week.
#    On failure (e.g. a longer arXiv outage), wait and retry the fetch once.
typeset -a WEEK_ARG
WEEK_ARG=()
[ -n "$1" ] && WEEK_ARG=(--week "$1")
RETRY_WAIT=${ARXIV_MONITOR_RETRY_WAIT:-600}
rc=1
for attempt in 1 2; do
  "$PY" "$MON/fetch.py" "${WEEK_ARG[@]}" >> "$MON/logs/fetch_$TS.log" 2>&1
  rc=$?
  [ $rc -eq 0 ] && break
  if [ $attempt -eq 1 ]; then
    echo "$(date): fetch.py failed (rc=$rc); retrying in ${RETRY_WAIT}s" >> "$MON/logs/run.log"
    sleep "$RETRY_WAIT"
  fi
done
if [ $rc -ne 0 ]; then
  echo "$(date): fetch.py failed after retry (rc=$rc); see logs/fetch_$TS.log — skipping digest" \
    >> "$MON/logs/run.log"
  exit $rc
fi

# 1b) Best-effort: fetch candidate figures for the shortlisted papers (non-fatal).
"$PY" "$MON/figures.py" >> "$MON/logs/figures_$TS.log" 2>&1 \
  || echo "$(date): figures.py failed (non-fatal); see logs/figures_$TS.log" >> "$MON/logs/run.log"

# 2) Digest step. Default = headless Claude (no API key). Set DIGEST_BACKEND=api to use
#    digest.py with any OpenAI-compatible model (DIGEST_MODEL/DIGEST_BASE_URL/DIGEST_API_KEY).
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
exit $rc
