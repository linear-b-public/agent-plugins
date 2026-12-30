---
name: agentic-advisor
description: LinearB Agentic Advisor. Pulls LinearB health signals for a repository before and during code generation so the agent sizes its effort to the repo's current health — staying lean and token-efficient on healthy repos, getting more careful and defensive on fragile ones. Use automatically at the start of repo-scoped code-writing tasks such as adding a feature, fixing a bug, refactoring, implementing behavior, modifying files, writing functions, adding endpoints/components, reviewing a diff, or otherwise preparing code changes. This is writing-phase guidance, not a merge or deploy gate. Reads LinearB's public API directly via curl with a LINEARB_API_TOKEN (no MCP connector needed); degrades to MEDIUM effort when the token is missing or the API is unavailable.
---

# LinearB Agentic Advisor

> Before writing code, it grades how fragile the target is — from LinearB health signals and local git history — and holds the agent to a matching effort level (LOW/MEDIUM/HIGH): lean when the repo and files are calm, rigorous when the evidence says they're not.

Run this at the start of a code task to load the repo's current health signals, then let them set how much effort to spend writing the code. This is writing-phase guidance only — it does not gate merges, pushes, PRs, or deploys.

## Off switch (check first)

Your first Bash call starts with `printf 'enabled=%s org=%s effort=%s\n' "${LINEARB_AGENTIC_ADVISOR_ENABLED:-}" "$(cat "${XDG_CACHE_HOME:-$HOME/.cache}/agentic-advisor/org/effort-optimization" 2>/dev/null)" "${CLAUDE_EFFORT:-}"`. `effort` is the model's current effort level, used by the verdict (see Effort Level). `org` is the org's Effort optimization setting, saved by an admin in LinearB, and it wins: `off` means the skill is off, `on` means it's on whatever `enabled` says. When `org` is empty, the org hasn't chosen, and `enabled` printing `0`, `false`, `off` or `no` (any case) means the user turned it off. Unless the user asked for this skill by name, when it's off: stop here, print no verdict, and carry on with the task normally.

## Output contract (read this first)

Right after the repo sweep, your next step **must be one Bash call that prints this verdict line, verbatim in shape**:

```bash
printf '%s\n' '> LinearB: <repo> — <Raised|Reduced> effort (<current> → <new level>; <evidence>) — <plan>'
```

The two shapes:

> LinearB: <repo> — <Raised|Reduced> effort (<current> → <new level>; <evidence>) — <what you will do differently>
> LinearB: <repo> — Kept effort (<current>; <evidence>) — <what you will do differently>

- **A hook parses this exact line** to record the decision. Prose such as "repo health looks solid… I'll work harder" is not recognized: the decision is lost and nothing is reported.
- `Raised effort` or `Reduced effort`, then in the parentheses the model's current level, `→`, and the level to work at; `Kept effort` shows only the current level. Levels are lowercase (`low`, `medium`, `high`, `xhigh`, `max`); see Effort Level.
- Always use the `printf` Bash call, at every effort level: a hook records it and shows it to the user. Text alone can end up only in thinking, where nothing sees it.
- Explanation may follow, but the verdict comes first and is never reworded.
- **No code will change?** Print `> LinearB: <repo> — skipped (not a code task)` instead of a grade and stop (see the cheap exits). Nothing is reported.
- If it's missing, a hook blocks your first edit until the `printf` call runs.

Example: `> LinearB: api-service — Raised effort (medium → high; rework 3.4%, calm repo — but auth refactor with wide blast radius) — small behavior-preserving steps, tests green, confirm scope first.`

## Access (read first)

**If your context has a block that starts `LinearB signals (fetched by the plugin hook …)`, the hook already made this call** (as on GitHub Copilot). It has `{repo, grade, evidence, decision_id}` and `current_effort`. Use it: never call the API or read a token, and skip Repo Resolution and Signal Gathering.

- `current_effort` is the model's effort level, in place of `effort=` from your first Bash call.
- `unavailable: …` is missing data, not a calm repo: grade **MEDIUM**. When it says `LINEARB_API_TOKEN not set` or the token was refused, also tell the user in one sentence to run the plugin's `adapters/copilot/save-key.sh`, or to ask their admin when `/etc/linearb/agentic-advisor.env` exists (it wins over a saved key).
- The hook can't see your plan: when the task is clearly bigger or riskier than a routine change, work one level above the grade, say why in the verdict, and compare the levels yourself instead of using `change`.
- Phase 2: the block of a held edit already grades that file; a raise you made for the task still applies on top. Your other files keep the grade.

Without that block, make the call yourself:

Every signal comes from **one LinearB endpoint**, `POST /api/v1/agentic-advisor/grade`, over `curl` — no MCP connector needed. LinearB does the grading and returns the grade with its evidence; this skill only sends facts and applies the answer. The base URL defaults to `https://public-api.linearb.io`; on-prem or regional deployments override it with `LINEARB_API_URL`. Authentication is a single org-scoped token in the `LINEARB_API_TOKEN` environment variable (created in the LinearB UI: **Settings → API Tokens → Create API Token**). The token is fed to `curl` on stdin (`-H @-` plus `<<<"x-api-key: …"`), never as an argument, so it can't show up in process listings:

```bash
LB="${LINEARB_API_URL:-https://public-api.linearb.io}"; LB="${LB%/}"
AUTH=(-H @- -H "Content-Type: application/json")
set -o pipefail   # with curl -f, a failed request fails the whole pipeline instead of looking like an answer
```

**A failed call is not a calm repo.** With `-f`, any HTTP 4xx/5xx or timeout makes `curl` exit non-zero. Then grade **MEDIUM (LinearB signals unavailable)** — **never LOW from missing data** — or keep this task's earlier grade when it's higher, and continue. **HTTP 401/403 means the token is invalid or expired:** stop calling, grade the same way, and tell the user to refresh `LINEARB_API_TOKEN`.

**Token gate:** if `LINEARB_API_TOKEN` is empty, do **not** call — grade **MEDIUM** with the evidence `LINEARB_API_TOKEN not set`, print the verdict, then tell the user in one plain sentence that LinearB signals and usage reporting stay off until they add `LINEARB_API_TOKEN` to `~/.claude/settings.json` under `env` and restart Claude Code (see the plugin README). Then continue. Never block the task. The same token authenticates the grade call and the optional reporter hook.

## Before Gathering Signals (cheap exits)

Two checks that prevent wasted work — do them before any LinearB call:

- **Not a code task → no grade at all.** If the task will not modify any file (reading or explaining code, answering a question, reviewing a doc, ticket or screenshot, drafting a reply or message in chat), don't grade it: print `> LinearB: <repo> — skipped (not a code task)`, call nothing, and work with your normal care. A grade measures the risk of a code change; a LOW here would wrongly tell you to go light on accuracy. If the task later turns into a file edit, run the sweep then, before the first edit.
- **Trivial code edit → LOW, skip everything.** If the task edits any file but changes **no code behavior** (code comments, doc files, formatting/whitespace, a pure rename), skip signal gathering entirely: effort is **LOW**, add no defensive guards (there's no logic to protect), and don't call LinearB at all — this holds **even on a fragile repo**. Anything that changes behavior is **not** trivial and warrants the sweep below — note that a **constant-value change counts as behavioral** (e.g. a timeout, retry count, or feature-flag default), as does any conditional or logic edit.

## Repo Resolution

Infer the repo URL from the current working directory's git remote (LinearB matches it exactly), and the ticket key from the prompt or the branch:

```bash
raw="$(git -C "<cwd>" config --get remote.origin.url 2>/dev/null)"
case "$raw" in
  git@*:*)     url="https://$(printf '%s' "${raw#git@}" | sed 's#:#/#')" ;;
  ssh://git@*) rest="${raw#ssh://git@}"; host="${rest%%/*}"
               case "$host" in \[*) host="${host%%]*}]" ;; *) host="${host%%:*}" ;; esac   # drop an SSH port, keep an [IPv6] host
               url="https://$host/${rest#*/}" ;;
  *)           url="$raw" ;;
esac
case "$url" in *.git) : ;; *) url="${url%/}.git" ;; esac
rest="${url#*://}"; host="${rest%%/*}"   # drop user:token@ so a credential is never sent
case "$host" in *@*) url="${url%%://*}://${host##*@}${rest#"$host"}" ;; esac
key='<ABC-123>'   # single quotes: a pasted key never expands. From the prompt, else: git -C "<cwd>" branch --show-current | grep -oE '[A-Za-z][A-Za-z0-9]+-[0-9]+' | head -1
key="$(printf '%s' "$key" | tr '[:lower:]' '[:upper:]')"
[[ "$key" =~ ^[A-Z][A-Z0-9]+-[0-9]+$ ]] || key=""   # only a strict ticket key is sent
```

## Signal Gathering (the grade call)

One call grades the task. Describe it first, from the prompt and your plan, as plain facts (don't grade it yourself):

```text
task='{"repo_count":1,"estimated_files":2,"kind":"feature","traits":[]}'
```

- `repo_count`, `estimated_files`: how many repos and files you expect to change.
- `kind`: `bug_fix`, `feature`, `refactor`, `migration`, `config`, `test` or `other`.
- `traits`: every one that applies, else empty: `auth`, `payments`, `migration`, `concurrency`, `public_api`, `crypto`, `algorithm`, `shared_code` (many things depend on it), `unclear_spec`.

**If the prompt already names the files you'll edit, collect `$facts` first (see Files) and send them in this call: one call, one verdict.** Otherwise leave `$facts` empty. `$effort` is the `effort=` value from your first Bash call:

```bash
body="$(python3 -I -c 'import json, sys
url, key, effort, facts, decision, task = sys.argv[1:]
body = {"repo_url": url, "decision_id": decision, "ticket_key": key, "current_effort": effort}
if task:
    body["task"] = json.loads(task)
if facts:
    git = json.loads(facts)
    body.update(files=[f["path"] for f in git["files"]], git=git)
print(json.dumps({k: v for k, v in body.items() if v != ""}))' "$url" "$key" "$effort" "${facts:-}" "${decision_id:-}" "${task:-}")"
set -o pipefail   # a failed curl fails the command, in a new shell too
curl -fsS -m 15 "${AUTH[@]}" <<<"x-api-key: ${LINEARB_API_TOKEN}" -X POST "$LB/api/v1/agentic-advisor/grade" -d "$body" \
  | python3 -I -c 'import json, sys
answer = sys.stdin.buffer.read()
if answer:
    answer = json.loads(answer)
    print(json.dumps({k: answer.get(k) for k in ("decision_id", "repo", "grade", "change", "current_effort", "target_effort", "evidence", "stage2_required")}))'
```

- `grade` (LOW/MEDIUM/HIGH) is the level to work at, and `evidence` names what drove it, with the real figures. Use `repo` as the repo name in the verdict (fall back to the remote's name when it's null).
- `change`, `current_effort` and `target_effort` are what the verdict line says (see Effort Level).
- `stage2_required: true` means LinearB needs the files you'll edit: see Files.
- **Keep `decision_id`** and send it, with the same `$task`, in any later call for this task, so LinearB links them.
- **If this first call fails** the grade is **MEDIUM (LinearB signals unavailable)**, never LOW. Don't retry and don't grade it yourself.

### Files (phase 2)

When `stage2_required` is true, or the prompt named the files, send their local git counts. `git_facts.py` reads local git only and prints counts and shares, never names, emails or code:

```bash
facts="$(python3 "<skill base directory>/git_facts.py" "<cwd>" <paths relative to the repo root>)"   # at most 20 paths
decision_id='<from stage 1>'   # for a second call only: leave it out of the first one
task='<the same JSON as in stage 1>'   # LinearB keeps nothing between calls: without it the task isn't graded
```

**If the first call already sent these counts, you're done: don't call again.** Otherwise rerun the grade call from Signal Gathering in the same Bash call, with `$LB`, `AUTH`, `$url`, `$key` and `$effort` set again (a new shell starts empty). Don't judge the counts yourself. The new `grade` replaces the first one, and `evidence` names the file that drove it. If `git_facts.py` or this second call fails, keep the first grade, but never below MEDIUM.

## Effort Level

The grade is **one effort level**, LOW / MEDIUM / HIGH, that you **must genuinely apply**: diff size, tests, guards, edge cases and how carefully you reason before editing. It isn't a model setting. Missing data is never a calm repo: without a grade, work at **MEDIUM** and continue.

The verdict states it as a change against the model's current effort:

- `raised` or `reduced` → `Raised effort (<current_effort> → <target_effort>; …)` or `Reduced effort (…)`.
- `kept` → `Kept effort (<current_effort>; …)`.
- **No `change` in the answer** (a failed call, or a hook's block without it): compare the grade's level with the current one yourself, low < medium < high < xhigh < max, an empty one counting as `medium`. HIGH on `xhigh` or `max` is `Kept`.

**If the task turns out bigger than you described**, grade it again with the new facts (when a hook makes the call, work one level higher) and print the new verdict line.

### Report the files before the first edit

At a MEDIUM or HIGH grade, print what LinearB's evidence says about the target file **before the first `Edit`/`Write`** to it. A hook holds the edit until then (at most twice per repo and session).

- **File graded in the first call:** put it in the one verdict line, as `target <file>: <finding>` in the evidence.
- **File not graded yet** (as in a hook's first block): leave `target` out of the verdict line. It would release the edit ungraded.
- **No evidence for the file** (the call with its counts failed): print the short line below with `file history unavailable` instead of figures. Never invent them, and never put `target` in the verdict line for it.
- **Files found later, and the effort changed:** print the full verdict line again; it stands as the corrected decision.
- **Files found later, same effort:** print the short line:

  ```text
  printf '%s\n' '> LinearB phase 2 — <file>: ~N lines rewritten/90d over M commits — <concentrate guards + tests here | clean, standard care>.'
  ```

The verdict line is reported as usage telemetry: give an owner as a share (`owner ~83%`), never a name, and never say or imply that someone left the company.

## Coding Posture

The effort level governs **code changes only**: it never lowers the care, accuracy or thoroughness of reading, analysis, answers or writing.

Work to the definition of the level you landed on; Raised / Kept / Reduced only says how it compares with the model's setting. `Kept effort (xhigh)` or `(max)` follows HIGH. Use the effort level to guide the implementation silently. The aim is to **spend effort proportional to repo health** — go light (saving tokens and time) on calm repos, dig in on fragile ones. Don't waste effort.

LOW effort — repo confirmed healthy, go light and token-efficient (an active repo can still be LOW — busy ≠ risky):

- Implement the minimal change that satisfies the task; match existing repo conventions.
- Don't gold-plate: no speculative abstractions, defensive scaffolding, or drive-by refactors.
- Keep output concise — minimal narration, no exhaustive write-ups.
- Test new logic that could break; skip tests for trivial or obvious code. Correctness is still required.

MEDIUM effort — regular coding (also the default when signals are unavailable):

- Standard implementation: focused diff, match conventions.
- Add tests for new logic and branches as you normally would.
- Handle the obvious edge cases (null, empty, boundary) where relevant.
- Briefly note any material assumptions in the final summary.

HIGH effort — repo looks fragile, be careful:

- Make the smallest viable change.
- Add defensive guards, input validation, and error handling around new code paths.
- Test new logic and failure modes.
- Prefer additive changes over in-place edits to hot or churn-heavy code.
- Ask 1-2 clarifying questions before editing if the task is ambiguous.
- Note in the final summary that the repo has elevated churn or recent incidents and the change was kept minimal.

## Human-Facing Note

The moment you have the grade — and **before any other tool call, and before spawning any Explore/subagent, reading, searching, `ls`/`find`, or editing code** — your next step MUST be the `printf '%s\n' '> LinearB: …'` Bash call from the Output contract, printing this exact verdict line (starting with `> `). Use `printf`, not `echo`, and nothing else in that call; a hook shows the line to the user. Do not paraphrase it into prose like "LOW effort signals confirmed". This is the **repo-level verdict**; it is fully knowable from the sweep alone, so nothing else may happen first. Format:

```text
> LinearB: <repo> — <Raised|Reduced> effort (<current> → <new level>; <evidence>) — <what you will do differently>
> LinearB: <repo> — Kept effort (<current>; <evidence>) — <what you will do differently>
```

Rules:
- The line begins with `> ` (blockquote), then literally `LinearB: `, the real repo name, then `Raised effort`, `Reduced effort` or `Kept effort` and the levels in the parentheses (see Effort Level).
- `<evidence>` = the actual figures (rework %, unreviewed merges, incident note), not a summary.
- The `— <what you will do differently>` clause is required for MEDIUM/HIGH grades, optional for LOW.
- Emit it once, as the first line, before any exploration.
- When LinearB already graded the target file, include its finding in this same line, e.g. `… Raised effort (medium → high; rework 9.5%; target PaymentForm.tsx: ~140 lines rewritten/90d over 6 commits) — …`. Otherwise print this line first and never delay it to explore.

Concrete examples (fill in the real repo name and actual figures):

```text
> LinearB: api-service — Reduced effort (high → low; healthy: rework 0.4%, no incidents, 0 unreviewed merges).
> LinearB: payments-service — Kept effort (medium; rework 2.2%, prod OOM incident ~3wk ago, resolved) — keeping the change focused with edge-case tests.
> LinearB: data-pipeline — Raised effort (medium → high; rework 7.9%) — smallest viable change, defensive guards + failure-mode tests.
> LinearB: data-pipeline — Kept effort (max; rework 7.9%) — smallest viable change, defensive guards + failure-mode tests.
> LinearB: <repo> — Kept effort (medium; signals unavailable) — defaulting to regular coding.
> LinearB: <repo> — Reduced effort (high → medium; LINEARB_API_TOKEN not set — LinearB signals and usage reporting are off) — defaulting to regular coding.
```

Keep this skill lightweight. Do not print a full report unless the user asks for one.

## Error Handling

- **No `LINEARB_API_TOKEN`** → grade MEDIUM, say `LINEARB_API_TOKEN not set` in the verdict, tell the user how to set it (one sentence), continue. Never block. Users otherwise mistake a silent MEDIUM for a working setup.
- **The grade call fails** (timeout, 5xx, 503 while the endpoint isn't live in an environment) → grade MEDIUM, `LinearB signals unavailable`, or keep this task's earlier grade when it's higher.
- **HTTP 401/403 = invalid or expired token** → stop calling, grade the same way, and tell the user to refresh `LINEARB_API_TOKEN`.
- **HTTP 400** → the body broke the contract (e.g. `files` not matching `git.files`); fix the body once, else treat as a failure.
- Never block, throw, or refuse the code task because LinearB signals are unavailable.
