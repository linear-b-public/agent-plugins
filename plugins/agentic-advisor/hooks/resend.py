"""Events that got no answer from LinearB, kept so a later report sends them again. Stdlib only.

Each keeps its time, and LinearB stores one row per metric and time: one that did arrive isn't counted twice.
One file per server and key, so an event never goes to another org.
"""

import fcntl
import json
import os
import time

import hooklib

MAX_SAVED = 200
MAX_AGE_S = 24 * 3600
MAX_AGAIN = 8  # per report: one round of senders, as Kiro waits for it


def save(events, api_url):
    """Keeps (label, payload) pairs, the newest MAX_SAVED."""
    _update(api_url, lambda saved: ([], saved + [list(e) for e in events]))


def take(api_url):
    """The oldest saved (label, payload) pairs, no longer saved: the caller saves again what fails."""
    if not os.path.exists(_path(api_url)):
        return []
    return _update(api_url, lambda saved: (saved[:MAX_AGAIN], saved[MAX_AGAIN:]))


def _path(api_url):
    folder = hooklib.state_dir()
    return os.path.join(folder, f"resend.{hooklib.sha1(f'{api_url} {hooklib.token()}')[:16]}") if folder else ""


def _update(api_url, change):
    """Rewrites the file under its lock with change(saved) -> (taken, kept). Returns taken."""
    path = _path(api_url)
    if not path:
        return []
    try:
        if os.path.lexists(path) and not hooklib.is_own_file(path):
            return []
        with open(path, "a+", encoding="utf-8", errors="replace") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.seek(0)
            taken, kept = change(_fresh(f.read()))
            f.seek(0)
            f.truncate()
            f.writelines(json.dumps(e) + "\n" for e in kept[-MAX_SAVED:])
        return taken
    except OSError as e:
        hooklib.log(f"resend: error: {type(e).__name__}")
        return []


def _fresh(text):
    oldest, events = (time.time() - MAX_AGE_S) * 1000, []
    for line in text.split("\n"):
        try:
            label, payload = json.loads(line)
            if payload["timestamp"] > oldest:
                events.append([label, payload])
        except (ValueError, TypeError, KeyError):  # a line cut short by a full disk
            continue
    return events
