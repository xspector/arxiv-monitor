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
# backend, PDF output, the fetch-retry wait and failure notification. The env vars
# DIGEST_BACKEND, ARXIV_MONITOR_PDF, ARXIV_MONITOR_RETRY_WAIT, ARXIV_MONITOR_NOTIFY and
# ARXIV_MONITOR_NOTIFY_CMD still override those config values.
#
# Verify the alert path without waiting for a real failure:  ./run.sh --test-notify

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
PDF_DEST=${ARXIV_MONITOR_PDF_DEST:-${CFG_PDF_DEST:-}}
PDF_DEST="${PDF_DEST/#\~/$HOME}"   # config.py already expands ~; this covers the env override
RETRY_WAIT=${ARXIV_MONITOR_RETRY_WAIT:-${CFG_RETRY_WAIT:-600}}
NOTIFY_ON_FAILURE=${ARXIV_MONITOR_NOTIFY:-${CFG_NOTIFY_ON_FAILURE:-1}}
NOTIFY_CMD=${ARXIV_MONITOR_NOTIFY_CMD:-${CFG_NOTIFY_COMMAND:-}}

# Alert on a run that produced no digest, which is otherwise only noticed days later by
# the absence of a digest. Always leaves a persistent marker (logs/LAST_FAILURE) plus a
# run.log line; [notify].on_failure controls the active alert. A headless server has no
# desktop notifier, so set [notify].command there (mail/curl) — see config.example.toml.
# Never fatal: a broken notifier must not mask the failure it is reporting.
notify_failure() {
  msg="$1"
  printf '%s\n%s\n' "$(date)" "$msg" > "$MON/logs/LAST_FAILURE"
  echo "$(date): FAILURE — $msg" >> "$MON/logs/run.log"
  send_alert "$msg"
}

# Deliver an alert only — no marker file, no FAILURE line. Shared by notify_failure
# and the token-age warning below.
send_alert() {
  msg="$1"
  [ "$NOTIFY_ON_FAILURE" = "1" ] || return 0
  if [ -n "$NOTIFY_CMD" ]; then
    ARXIV_MONITOR_MESSAGE="$msg" sh -c "$NOTIFY_CMD" >> "$MON/logs/run.log" 2>&1 \
      || echo "$(date): notify command failed" >> "$MON/logs/run.log"
  elif command -v notify-send >/dev/null 2>&1; then
    notify-send "arXiv monitor" "$msg" >> "$MON/logs/run.log" 2>&1 \
      || echo "$(date): notify-send failed" >> "$MON/logs/run.log"
  else
    echo "$(date): no desktop notifier; set [notify].command in config.toml" \
      >> "$MON/logs/run.log"
  fi
}

# `run.sh --test-notify` fires the notifier and exits, so the alert path can be verified
# without waiting for a real failure.
if [ "${1:-}" = "--test-notify" ]; then
  notify_failure "Test notification from arxiv-monitor — not a real failure."
  rm -f "$MON/logs/LAST_FAILURE"
  echo "Sent test notification (see logs/run.log)."
  exit 0
fi

# Unattended auth. The interactive `claude login` credential has a fixed lifetime and
# lapses every 4-5 weeks; a `claude setup-token` token lasts a year and is billed to the
# same Claude subscription. Put it in claude_oauth_token.txt (gitignored) and it is used
# here; with no file, the Keychain login is used as before. A CLAUDE_CODE_OAUTH_TOKEN
# already in the environment wins. (ANTHROPIC_API_KEY, if set, outranks both — keep it unset.)
TOKEN_FILE="$MON/claude_oauth_token.txt"
if [ -z "${CLAUDE_CODE_OAUTH_TOKEN:-}" ] && [ -s "$TOKEN_FILE" ]; then
  chmod go-rwx "$TOKEN_FILE" 2>/dev/null
  CLAUDE_CODE_OAUTH_TOKEN="$(tr -d '[:space:]' < "$TOKEN_FILE")"
  export CLAUDE_CODE_OAUTH_TOKEN
  # The token can't be renewed, only replaced. Warn every run from day 335 (file mtime =
  # when it was written) so the yearly expiry doesn't become a missed Monday.
  if [ -n "$(find "$TOKEN_FILE" -mtime +335 2>/dev/null)" ]; then
    echo "$(date): WARNING — claude_oauth_token.txt is over 335 days old; it expires at one year" \
      >> "$MON/logs/run.log"
    send_alert "Claude token for arxiv-monitor expires soon: run 'claude setup-token' and replace claude_oauth_token.txt"
  fi
fi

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
  notify_failure "Fetch failed (rc=$rc) after retry — no digest this week. See logs/fetch_$TS.log"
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
  notify_failure "Digest failed (rc=$rc) — papers fetched but no digest written. See logs/digest_$TS.log"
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
      # Hand the PDF off to a synced folder so it can be read on other devices. Moved,
      # not copied, so digests/ doesn't accumulate a second copy. Non-fatal: if the
      # destination is offline the PDF simply stays in digests/ and the run still passes.
      if [ -n "$PDF_DEST" ]; then
        if mkdir -p "$PDF_DEST" && mv -f "$MON/digests/$WIN.pdf" "$PDF_DEST/"; then
          echo "$(date): moved $WIN.pdf -> $PDF_DEST" >> "$MON/logs/run.log"
        else
          echo "$(date): could not move $WIN.pdf to $PDF_DEST — left in digests/" \
            >> "$MON/logs/run.log"
        fi
      fi
    else
      echo "$(date): make_pdf.py failed (non-fatal); see logs/digest_$TS.log" >> "$MON/logs/run.log"
    fi
  else
    echo "$(date): PDF requested but digests/$WIN.md not found; skipping" >> "$MON/logs/run.log"
  fi
fi

# A clean run clears any marker left by a previous failure.
[ "$rc" -eq 0 ] && rm -f "$MON/logs/LAST_FAILURE"

exit "$rc"
