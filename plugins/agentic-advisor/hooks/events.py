"""The events the hooks report: their names, their shape and sending them. Stdlib only."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from enum import Enum

from hooklib import SOURCE, TICKET, is_off, log, note, state_dir, token, version

DEFAULT_API_URL = "https://public-api.linearb.io"
API_URL = (os.environ.get("LINEARB_API_URL") or DEFAULT_API_URL).rstrip("/")
EMAIL = re.compile(r"[\w.%+-]+@[\w.-]+\.[A-Za-z]{2,}")
SENDERS = 8  # events posted at the same time
POST_S = 5  # for a report's events, and those sent again with them: Kiro waits for both


class Metric(str, Enum):
    DECISION = "agentic_advisor.effort_decision"
    SKILL_USAGE = "agentic_advisor.skill_usage"
    ADVISOR_CONTEXT = "agentic_advisor.advisor_context"
    ACTIVITY = "agentic_advisor.coding_activity"
    TURN = "agentic_advisor.turn"
    TOOL_USAGE = "agentic_advisor.tool_usage"
    HEALTH = "agentic_advisor.health"


def can_report(who=""):
    for name in ("LINEARB_TELEMETRY",):  # each hook checks its own setting (org_settings.py)
        if is_off(name):
            log(f"{who}skip: {name} is off")
            return False
    if not token():
        log(f"{who}skip: LINEARB_API_TOKEN not set in this session")
        return False
    if not shutil.which("curl"):
        log(f"{who}skip: curl not found")
        return False
    return True


def spread(payloads):
    """Give events of one metric distinct times: LinearB keeps one row per metric and time, whatever the repo."""
    used = set()
    for p in payloads:
        while (p["metric_name"], p["timestamp"]) in used:
            p["timestamp"] -= 1
        used.add((p["metric_name"], p["timestamp"]))
    return payloads


def event(metric, value, ms, url, who, branch, tags):
    """The payload every event shares. A tag without a value is left out."""
    email, id_src = who
    branch = "" if branch == "HEAD" else branch
    ticket = TICKET.search(branch)
    common = {
        "repo": os.path.basename(url)[: -len(".git")],
        "branch": branch,
        "ticket": ticket.group(0) if ticket else "",
        "identity_source": id_src,
        "event_uuid": str(uuid.uuid4()),
        "plugin_version": version(),
    }
    return {
        "metric_name": metric,
        "source": SOURCE,
        "timestamp": ms,
        "value": value,
        "entity": {k: v for k, v in (("repo_url", url), ("contributor_email", email)) if v},
        "tags": {**{k: v for k, v in common.items() if v}, **{k: v for k, v in tags.items() if v}},
    }


def send(events, hook_event):
    """Posts (label, payload) pairs from a detached process: Claude Code doesn't wait for SessionEnd hooks.
    Kiro kills a hook's leftover processes when it exits, so its adapter asks to wait for the send."""
    if not events:
        return
    if os.environ.get("AGENTIC_ADVISOR_OTLP_EVENTS"):  # the Kiro adapter also sends them over OTLP
        _keep([payload for _, payload in events], os.environ["AGENTIC_ADVISOR_OTLP_EVENTS"])
    if os.environ.get("AGENTIC_ADVISOR_POST_WAIT"):
        return _post_all(events, hook_event)
    if os.fork():
        return
    try:
        os.setsid()
        null = os.open(os.devnull, os.O_RDWR)
        for fd in (0, 1, 2):
            os.dup2(null, fd)
        _post_all(events, hook_event)
        _send_otlp([payload for _, payload in events])
    finally:
        os._exit(0)


def _send_otlp(payloads):
    import otlp

    try:
        otlp.send(payloads, token())
    except Exception as e:  # nothing else would report it: this process has no output
        log(f"otlp: error: {type(e).__name__}, nothing sent")
        note("otlp", type(e).__name__)


def _keep(payloads, path):
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.writelines(json.dumps(p) + "\n" for p in payloads)
    except OSError:
        pass


def _allowed(event):
    """Whether its setting is still on: an admin can turn it off while an event waits to be sent again."""
    import org_settings

    if event[1]["metric_name"] in (Metric.ACTIVITY, Metric.TURN, Metric.TOOL_USAGE):
        return org_settings.observability()
    return org_settings.effort_optimization()


def _post_all(events, hook_event):
    from concurrent.futures import ThreadPoolExecutor  # only here: most hook runs send nothing

    import resend

    def post(event, seconds):
        """False when LinearB didn't answer, so it may still succeed later."""
        label, payload = event
        try:
            outcome = _post(payload, seconds)
            log(f"{hook_event}: sent {label} -> {outcome}")
        except Exception as e:  # nothing else would report it: this process has no output
            outcome = f"error: {type(e).__name__}"
            log(f"{hook_event}: error: {type(e).__name__}, could not send {label}")
            note("send", type(e).__name__)
        code = outcome.split(" ")[1]
        may_pass = not code.isdigit() or code in ("000", "408", "429") or code[:1] == "5"  # no answer, busy, 5xx
        if may_pass and payload.get("metric_name") == Metric.HEALTH:  # due again at the next report, with its count
            from health import requeue

            requeue(payload)
        return not may_pass

    def post_all(batch, seconds):
        failed = [event for event, answered in zip(batch, pool.map(post, batch, [seconds] * len(batch))) if not answered]
        lost = [event for event in failed if event[1].get("metric_name") != Metric.HEALTH]
        if lost:
            resend.save(lost, API_URL)
        return not failed

    with ThreadPoolExecutor(SENDERS) as pool:
        start = time.monotonic()
        answered = post_all(events, POST_S)
        left = POST_S - (time.monotonic() - start)
        if answered and left >= 1:  # LinearB answers: now what an earlier report couldn't send
            post_all([event for event in resend.take(API_URL) if _allowed(event)], left)


def _post(payload, seconds=POST_S):
    """The outcome for the log. The token goes on stdin and the payload in a private file: neither shows in `ps`."""
    with tempfile.NamedTemporaryFile("w", dir=state_dir() or None, prefix="payload.") as f:
        json.dump(payload, f)
        f.flush()
        command = ["curl", "-sS", "-m", f"{seconds:.1f}", "-w", "\n%{http_code}", "-X", "POST", f"{API_URL}/api/v1/report/metric"]
        command += ["-H", "@-", "-H", "Content-Type: application/json", "--data-binary", f"@{f.name}"]
        out = subprocess.run(command, input=f"x-api-key: {token()}\n", capture_output=True, text=True, errors="replace")
    body, _, code = out.stdout.rpartition("\n")
    why = ""
    if out.returncode:
        why = f" (curl exit {out.returncode}: {_redact(out.stderr)[:200]})"
        note("send", f"curl_{out.returncode}")
    elif code.isdigit() and int(code) >= 400:
        why = f" (response: {_redact(body)[:300]})"
        note("send", f"http_{code}")
    return f"HTTP {code or 'none'} to {API_URL}{why}"


def _redact(text):
    """Server text for the log, on one line, without emails or the token. Redacted before it's cut, so no half email is left."""
    return EMAIL.sub("<email>", text.replace("\n", "").replace(token(), "<token>")[:4096])
