## Signals on Kiro (read first)

On Kiro the plugin's prompt hook has already asked LinearB to grade this repo and added the answer to your context, in a block that starts `LinearB signals (fetched by the plugin hook …)`: `{repo, grade, evidence, decision_id}`. `grade` (LOW/MEDIUM/HIGH) is LinearB's, for the repo and the ticket named in the prompt or branch, and `evidence` names what drove it, with the real figures. Use `repo` as the repo name in the verdict. Never call the LinearB API, and never read a token or a token file.

- **No block in your context** (a later prompt in the session): reuse this repo's verdict from earlier in the conversation; without one, grade **MEDIUM** with the evidence `LinearB signals not provided`.
- **`unavailable: LINEARB_API_TOKEN not set`** → grade **MEDIUM** with that evidence, print the verdict, then tell the user in one sentence that LinearB signals stay off until they run the plugin's `kiro/install.sh --token`.
- **`unavailable: the token was refused`** → grade **MEDIUM (signals unavailable)** and tell the user to save a valid token with `kiro/install.sh --token`.
- **Any other `unavailable` line is missing data, not a calm repo:** grade **MEDIUM**, never LOW.
- **The hook can't see your plan.** Before you print the verdict, judge from the request itself, without opening files, what the task touches. When it's clearly bigger or riskier than a routine change (for example concurrency, auth, payments, a data migration or a public API), work one level above the grade and say why in the verdict: `Raised effort (medium → high; rework 4.1%, but threads share state)`. Don't raise for a risk that `evidence` already names.
- **Files (phase 2) on Kiro:** when an edit of yours is held for the grade, the hook sends that file's local git counts in its call, so the block it adds then grades the file too (`evidence` names it): use that grade; a raise you made for the task still applies on top. Your other files keep the grade.
- **Run this skill's commands exactly as written**, script paths unquoted and without saving output to a variable: Kiro's allow rules only match that form, so anything else makes the developer approve it again.
