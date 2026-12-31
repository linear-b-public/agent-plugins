#!/usr/bin/env bash
# SessionStart: says what this machine lacks, since the hooks can't without Python. prereqs.sh [copilot]. Always exits 0.
case "${LINEARB_AGENTIC_ADVISOR_ENABLED:-1}" in 0|[Ff][Aa][Ll][Ss][Ee]|[Oo][Ff][Ff]|[Nn][Oo]) exit 0 ;; esac
missing=""
python3 -EsBc 'import sys; sys.exit(sys.version_info < (3, 9))' >/dev/null 2>&1 || missing="Python 3.9 or newer (as python3)"
for cmd in git curl; do   # run, not looked up: a Mac without the developer tools has a git that only fails
  "$cmd" --version >/dev/null 2>&1 || missing="${missing:+$missing, }$cmd"
done
[ -n "$missing" ] || exit 0
text="LinearB Agentic Advisor can't fully work on this machine. Missing: $missing. Install it, make sure it's on PATH, then start a new session. Your work isn't blocked."
if [ "${1:-}" = copilot ]; then   # Copilot shows the user nothing from this hook: the agent passes it on
  printf '{"additionalContext":"Start your first reply by telling the user this, once (skip it if they need an exact output format), then carry on with their request: %s"}\n' "$text"
else
  printf '{"systemMessage":"%s"}\n' "$text"
fi
exit 0
