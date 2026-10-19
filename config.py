#!/usr/bin/env python3
"""Central configuration loader for the arXiv monitor.

All tunable settings live in config.toml (gitignored — copy it from the tracked
config.example.toml and edit). This module reads that file once at import and
exposes get(section, key). Anything the file omits falls back to the built-in
DEFAULTS below, so a missing or partial config.toml is non-fatal and reproduces
the original hard-coded behaviour — nothing breaks if config.toml isn't there.

Precedence, highest first, is enforced by the *callers* (not here):
    CLI flag  >  environment variable  >  config.toml  >  DEFAULTS
so e.g. `fetch.py --top 40` still wins over config, and DIGEST_API_KEY in the
environment still wins over [digest].api_key in the file.

TOML is read with the stdlib tomllib (Python 3.11+); no third-party dependency.

Shell helper: `python config.py --sh` prints the few shell-relevant settings as
`CFG_*` assignments for run.sh to `eval` (digest backend, PDF toggle, retry wait,
failure notification).
"""

import os
import sys

try:
    import tomllib
except ModuleNotFoundError:                      # Python < 3.11
    import tomli as tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.environ.get("ARXIV_MONITOR_CONFIG") or os.path.join(HERE, "config.toml")

# Built-in fallbacks — mirror config.example.toml. These are the safety net (used
# for any key the user's config.toml doesn't set), NOT the place to tune: edit
# config.toml instead.
DEFAULTS = {
    "arxiv": {
        "oai_endpoint": "https://oaipmh.arxiv.org/oai",
        "oai_set": "physics:astro-ph",
        "oai_prefix": "arXiv",
        "contact_email": "",
        "page_sleep": 3.0,
        "oai_timeout": 120,
        "max_retries": 5,
    },
    "scoring": {
        "top_n": 25,
        "group_z": 1.5,
        "assign_floor": 0.30,
        "summary_floor": 0.40,
        "overflow_floor": 0.33,
    },
    "priority": {
        "k": 3,
        "floor": 0.35,
    },
    "run": {
        "digest_backend": "claude",
        "pdf": False,
        "pdf_dest": "",
        "retry_wait_seconds": 600,
    },
    "notify": {
        "on_failure": True,
        "command": "",
    },
    "digest": {
        "model": "",
        "base_url": "",
        "api_key": "",
        "timeout": 90,
        "max_retries": 3,
        "temperature": 0.3,
        "max_tokens": 600,
    },
}


def _load():
    try:
        with open(CONFIG_PATH, "rb") as fh:
            return tomllib.load(fh)
    except FileNotFoundError:
        return {}                                # no file → pure DEFAULTS (non-breaking)
    except tomllib.TOMLDecodeError as e:
        sys.exit(f"config: {CONFIG_PATH} is not valid TOML: {e}")


CONFIG = _load()


def get(section, key):
    """config.toml value if present, else the built-in DEFAULT. Raises KeyError only
    for a section/key that isn't a known setting (i.e. a typo in the calling code)."""
    sec = CONFIG.get(section)
    if isinstance(sec, dict) and key in sec:
        return sec[key]
    try:
        return DEFAULTS[section][key]
    except KeyError:
        raise KeyError(f"unknown config key [{section}].{key}")


def get_str(section, key, env=None):
    """String setting with an optional environment-variable override (env wins if set
    and non-empty). Used for the digest backend's model/base_url/api_key, where an
    env var should still trump the file."""
    if env:
        v = os.environ.get(env, "").strip()
        if v:
            return v
    return str(get(section, key) or "").strip()


def _emit_shell():
    """Print the shell-relevant settings as CFG_* assignments for run.sh to eval.
    Kept deliberately tiny; run.sh layers env-var overrides on top.

    Values go through shlex.quote because [notify].command is arbitrary user shell
    (it can legitimately contain quotes, $, and spaces) and this output is eval'd."""
    import shlex
    emit = {
        "CFG_DIGEST_BACKEND": str(get("run", "digest_backend") or "claude"),
        "CFG_PDF": "1" if get("run", "pdf") else "0",
        "CFG_PDF_DEST": os.path.expanduser(str(get("run", "pdf_dest") or "")),
        "CFG_RETRY_WAIT": str(int(get("run", "retry_wait_seconds") or 600)),
        "CFG_NOTIFY_ON_FAILURE": "1" if get("notify", "on_failure") else "0",
        "CFG_NOTIFY_COMMAND": str(get("notify", "command") or ""),
    }
    for k, v in emit.items():
        print(f"{k}={shlex.quote(v)}")


if __name__ == "__main__":
    if "--sh" in sys.argv:
        _emit_shell()
    else:
        # Quick human check: dump the effective (merged) config.
        for section in DEFAULTS:
            print(f"[{section}]")
            for key in DEFAULTS[section]:
                print(f"  {key} = {get(section, key)!r}")
