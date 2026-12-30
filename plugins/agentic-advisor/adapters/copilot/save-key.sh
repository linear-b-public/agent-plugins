#!/usr/bin/env bash
# Saves the LinearB key where the Copilot hooks read it, for an editor that doesn't get your shell's variables.
#   save-key.sh            $LINEARB_API_TOKEN, else asked for; keeps $LINEARB_API_URL and $LINEARB_OTLP_URL with it when set
#   save-key.sh --remove   delete the saved key, its addresses and what the Copilot hooks keep on this machine
set -euo pipefail

file="${HOME:?}/.config/linearb/agentic-advisor.env"
umask 077
settings() { grep -v "$@" "$file" 2>/dev/null || true; }   # the saved ones, without some
case "${1:-}" in
  "") ;;
  --remove)
    cache="${XDG_CACHE_HOME:-$HOME/.cache}/agentic-advisor"
    if [ -f "$file" ]; then   # other settings stay; an address without its key would get any other key
      settings -e '^LINEARB_API_TOKEN=' -e '^LINEARB_API_URL=' -e '^LINEARB_OTLP_URL=' > "$file.new"
      mv "$file.new" "$file"
      [ -s "$file" ] || rm -f "$file"
    fi
    rm -rf "$cache/copilot" "$cache"/health.copilot.* "$cache"/otlp.copilot.*
    echo "Removed the saved LinearB key."
    exit 0 ;;
  *) echo "Unknown option (use no option, or --remove)" >&2; exit 1 ;;   # never echo it: may be a token
esac

# From the environment or a hidden prompt, never the command line (process lists, history).
token="${LINEARB_API_TOKEN:-}"
if [ -z "$token" ] && { : </dev/tty; } 2>/dev/null; then
  printf 'LinearB API key: ' >/dev/tty; IFS= read -rs token </dev/tty || true; printf '\n' >/dev/tty
fi
[ -n "$token" ] || { echo "Set LINEARB_API_TOKEN or run it in a terminal to type the key." >&2; exit 1; }

mkdir -p "$(dirname "$file")"
# A saved address stays only with the key it was saved for: another one must not be sent there.
old="$(sed -n 's/^LINEARB_API_TOKEN=//p' "$file" 2>/dev/null || true)"
new_key=""; if [ -n "$old" ] && [ "$old" != "$token" ]; then new_key=yes; fi
drop=(-e '^LINEARB_API_TOKEN=')
for name in LINEARB_API_URL LINEARB_OTLP_URL; do
  if [ -n "$new_key" ] || [ -n "${!name:-}" ]; then drop+=(-e "^$name="); fi
done
if [ -n "$new_key" ] && [ -z "${LINEARB_API_URL:-}" ] && grep -q '^LINEARB_API_URL=.' "$file"; then
  echo "The saved LinearB address was the old key's, so it's removed. On-prem or regional: run this again with LINEARB_API_URL set."
fi
{ # other settings in the file stay
  settings "${drop[@]}"
  printf 'LINEARB_API_TOKEN=%s\n' "$token"
  [ -z "${LINEARB_API_URL:-}" ] || printf 'LINEARB_API_URL=%s\n' "$LINEARB_API_URL"
  [ -z "${LINEARB_OTLP_URL:-}" ] || printf 'LINEARB_OTLP_URL=%s\n' "$LINEARB_OTLP_URL"
} > "$file.new"
mv "$file.new" "$file"
echo "Saved the LinearB key for Copilot in $file. Start a new Copilot session to use it."
[ ! -e /etc/linearb/agentic-advisor.env ] || echo "Your company's key in /etc/linearb/agentic-advisor.env wins over it: ask your admin to change that one."
