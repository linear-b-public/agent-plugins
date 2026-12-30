#!/usr/bin/env bash
# Events that got no answer are sent again with a later report, with a stubbed curl.
exec python3 -EsB "$(dirname "$0")/resend_cases.py"
