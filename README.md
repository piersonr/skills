# Skills

Portable agent skills for coding agents such as Codex and Claude Code.

## Available skills

| Skill | What it does |
| --- | --- |
| [`request-pov`](request-pov/) | Gets an independent second opinion from a model in another AI lineage through OpenRouter. |
| [`agent-pr-review-link`](agent-pr-review-link/) | Hands a pull request to the other AI lineage for review, verified against the exact head, under the global [review tiers](agent-pr-review-link/REVIEW-TIERS.md). |

## Install `request-pov`

### Before you begin

This works in the **Codex coding agent** (desktop or CLI) and **Claude Code**.
It cannot install itself in an ordinary ChatGPT or Claude web conversation,
because those chats do not have access to your computer's persistent skill
directories.

You will need:

- Git and Python 3.10 or newer
- An [OpenRouter](https://openrouter.ai/) account
- An OpenRouter API key and enough account credit for the model you call

Never paste an API key into an agent conversation. Set it privately in a
separate terminal when the agent gives you instructions. The helper reads the key
from the process environment, an explicit `--env-file`, the nearest project
`.env`, or a user-level config at `~/.config/request-pov/.env`.

### The easy install

Paste this into Codex or Claude Code:

```text
Install the request-pov skill for the coding agent you are currently running. This instruction is for Codex or Claude Code, not an ordinary ChatGPT or Claude web conversation.

1. Clone https://github.com/piersonr/skills into a temporary directory.
2. Copy only the request-pov directory into the current agent's user-level skill directory: ~/.agents/skills/request-pov for Codex, or ~/.claude/skills/request-pov for Claude Code. Install only for the current agent. Do not use a symlink and do not install a second copy for another agent.
3. Run the bundled unit tests and a dry-run. Do not make a paid API request.
4. If OPENROUTER_API_KEY is unavailable, do not ask me to paste it into this conversation. Explain how to create an OpenRouter key and add account credit, then give me OS-appropriate instructions to set the variable privately and persistently from a separate terminal. Warn me that I may need to restart the coding agent before it can read the new variable. Never display the key or modify my shell profile, credential store, or .env without my permission.
5. Show me the installed file tree and the validation results. Tell me whether I need to exit and restart the agent for skill discovery, then give me the exact sentence to invoke request-pov after restarting.
```

If you use both Codex and Claude Code, repeat the prompt in the other agent.
Keeping the installations independent avoids symlink and cross-platform issues.

## Use `request-pov`

In Codex:

```text
Use $request-pov to ask an Anthropic model to challenge this implementation plan.
```

In Claude Code:

```text
Use /request-pov to ask an OpenAI model for a second opinion on this architecture.
```

You can also ask naturally: “Get a cross-lineage POV on this diff” or “What would
Anthropic challenge about this approach?”

Without a specified model, the skill defaults to the latest Opus when called from
Codex / an OpenAI agent and Astra 6.3 when called from Claude / an Anthropic
agent. Opus follows new releases through OpenRouter's `~anthropic/claude-opus-latest`
alias; Astra is pinned to `openai/gpt-6.3-astra`. xAI is supported as a third
lineage. You can also name a model class directly — `opus`, `sonnet`, `fable`,
`astra`, `sol`, `terra`, or `grok` — and the helper resolves the nickname to a current slug and its
lineage:

```text
Use request-pov to ask sol to challenge this migration plan.
```

Model slugs can be changed with `POV_ANTHROPIC_MODEL`, `POV_OPENAI_MODEL`,
`POV_XAI_MODEL`, or the helper's `--model` option. The helper refuses a target in
the same lineage as the calling agent unless you explicitly allow it, so a
cross-lineage request cannot quietly become a self-review.

Your agent states its own position before it asks, so you can see whether the
outside reply changed it. For an open decision, it leaves its preference out of
the question. To send the same question to two vendors, ask for two outside
opinions:

```text
Use request-pov to get two outside opinions on these three options.
```

The second reviewer defaults to Grok, or to Opus or Astra if Grok is the first.
Each reviewer is a separate paid request.

## What leaves your machine

The question and any context files you deliberately include are sent to
OpenRouter and the selected model provider. The skill:

- does not give the outside model access to your workspace;
- blocks common credential patterns and credential-like files;
- checks questions, evidence and the selected model locally for likely personal information;
- caps context at 200 KiB by default;
- asks OpenRouter to use providers that deny data collection;
- can require a zero-data-retention endpoint with `--zdr`;
- never prints your API key.

The skill also keeps a local record, at `~/.config/request-pov/history.jsonl`, of
how long each attempted request took: effort level, configured budget and timeout,
elapsed time, finish reason, token usage, and the diagnostic code, including for
failures. This is what lets you set the timeout from measurement rather than
guesswork. It never records your question, the response, or the paths of context
files; the file is owner-only and never leaves your machine. Pass `--no-history`
to turn it off.

The helper looks for common email, phone, US Social Security number,
payment card, street address and home directory patterns, plus some labeled
names, dates of birth and personal IDs. A match stops both dry runs and live
requests with exit code 2 and `pii_detected`. The error identifies the category
without printing the match. No flag overrides this check. Dry runs list
evidence by number to keep local paths out of the output.

The helper checks both original and normalized text. To avoid mistaking
Unix timestamps for payment cards, the card check skips ungrouped 13-, 16-
and 19-digit numbers starting with 1 unless it recognizes a card label.
For separated numbers without labels it checks common card groupings.
A lowercase YAML `name:` field can describe a job or a person. Check those
fields manually, along with lowercase names after generic labels and names
that resemble repository slugs in a JSON `full_name` field. The check can
flag two-word job titles and phone-shaped IDs, and miss multiword lowercase
addresses. Generalize ambiguous values before sharing.

Review the text yourself before sharing. Patterns can flag harmless values
and miss names in prose, unusual formats and identifying combinations.
Remove personal information and secrets, then run `--dry-run` on the revised
input. Check OpenRouter's and the provider's privacy terms and obtain any
required permission for customer data or confidential code.

## What this is—and is not

This is an external model consultation, not a native subagent. It is useful for
challenging assumptions, comparing architectural tradeoffs, and getting a fresh
code-review pass. It does not replace tests, required human review, or your own
judgment.

Each subdirectory in this repository is a self-contained skill following the
open [Agent Skills](https://agentskills.io/) format.

## Verify `request-pov`

```bash
python3 request-pov/scripts/test_request_pov.py
python3 request-pov/scripts/request_pov.py \
  --lineage anthropic \
  --prompt "Challenge this harmless test plan" \
  --dry-run
```

Both commands are local and make no paid API request.

## Install `agent-pr-review-link`

A command-line helper plus the review policy it serves. The policy,
[REVIEW-TIERS.md](agent-pr-review-link/REVIEW-TIERS.md), is the global standard
for when work gets an independent review, a local cross-lineage preflight, or a
post-PR cross-lineage review.

This repository is the **source of truth**. The copy on your `PATH` is an install
artifact: never edit it. Change the source here, commit, and install again.

Requirements: Git, Python 3.10 or newer, and the GitHub CLI (`gh`), signed in. The
automatic Claude modes also need Claude Code.

The default Codex PR review needs a current Codex CLI (`codex`) signed in with
ChatGPT. It refuses to start with an API-key login, and it never runs in CI. It
runs as a background job, with its log and PID under `~/.local/state/agent-jobs/`.
Codex can write nothing, and has no network and no GitHub token. It can read the
repository's stored history (stashed and unpushed work too) and system files, but not the
checkout's working files (such as an ignored `.env`) or git settings, or the rest of your
home. Before each review, the helper tests that this sandbox is on and hides your files.

macOS still lets Codex see other running programs' environment variables. The helper does
not check for that, so don't request a review of a stranger's PR while a secret is exported
in some session. It does refuse to post a review that holds a credential in a known format.
The helper posts the review on the PR with your `gh` login, labelled as Codex's.

The `--interactive` handoff needs the Codex desktop app. The automatic Codex QA
modes need the signed-in CLI as well.

Codex runs start without your Codex configuration. A PR review names its own model
for each review tier; a QA review uses the CLI's default. Substantial reviews use
GPT-6.2 Sol and high-stakes reviews GPT-6.3 Astra, which need the Codex CLI inside a
current ChatGPT app, or codex 0.180.0 or newer. An older CLI, from 0.159.0, falls back to GPT-6.1
Sol for a substantial review and refuses a high-stakes one.

```bash
git clone https://github.com/piersonr/skills.git
cd skills
python3 agent-pr-review-link/scripts/install.py install
python3 agent-pr-review-link/scripts/install.py check
```

`install` copies (never symlinks) the helper to `~/.local/bin/agent-pr-review-link`,
and puts its tests plus an `INSTALL.json` manifest in
`~/.local/share/agent-pr-review-link/`. The manifest records the source commit,
remote, file hashes, and whether the source was dirty. To install elsewhere, pass
`--prefix` or set `AGENT_PR_REVIEW_LINK_PREFIX`, and make sure `<prefix>/bin` is on
your `PATH`.

The installer protects against three mistakes:

- **Dirty source.** It refuses to install uncommitted changes. `--allow-dirty`
  overrides that, and the manifest records it.
- **Edited installed copy.** It refuses to overwrite an installed copy that no
  longer matches its manifest, because an in-place edit would otherwise be lost.
  Recover the change into this repository first, or pass `--force`.
- **Unmanaged copy.** An existing copy with no manifest is adopted only when it is
  byte-identical to the source; anything else needs `--force`.

Running `install` again is a no-op when nothing changed.

`check` exits `0` only when the installed copy matches both its manifest and this
source. Otherwise it reports `behind_source`, `tests_differ` (the installed tests
are missing or changed; `install` repairs them), `interrupted_install`,
`edited_in_place`, `unmanaged_match`, `unmanaged_differs`, or `not_installed`.

Whenever `install` replaces anything — the helper or its tests — it first moves the
complete replaced set (helper, tests, and manifest) to
`~/.local/share/agent-pr-review-link/previous/`. An unrecorded copy it replaces
with `--force` is kept there too, marked unmanaged. An install interrupted before
its manifest is written is recognized and repaired on the next run. `rollback`
swaps `previous/` with the current install, so running it again undoes it:

```bash
python3 agent-pr-review-link/scripts/install.py rollback
```

To update an install, run `git pull` in the clone and then `install` again.

## Verify `agent-pr-review-link`

```bash
python3 agent-pr-review-link/scripts/test_agent_pr_review_link.py
python3 agent-pr-review-link/scripts/test_install.py
```

Both are local. `gh`, `open`, and the agent CLIs are stubbed, so no GitHub
request is made, no app is opened, and no Codex run starts. To test an installed copy instead, run
`python3 ~/.local/share/agent-pr-review-link/test_agent_pr_review_link.py`.

## Retired website-change-qa

The mandatory website-change-qa skill was retired on October 15, 2026. Its source
and metadata are preserved in [retired/website-change-qa](retired/website-change-qa/)
with non-discoverable SKILL.md.retired and openai.yaml.retired files. Do not install
the archive.

For an existing installation, first retain the essential rendered-page, matched
before/after desktop/mobile evidence and privacy checks in your personal guidance.
First move any copy or symlink at ~/.claude/skills/website-change-qa to a
location outside the active skills directories. For a symlink, record its original
target and retire the alias itself, without following it or moving its target twice.
Then move ~/.codex/skills/website-change-qa outside the active skill roots, for
example to ~/.codex/retired-skills/website-change-qa-YYYYMMDD. Keep the retired files
recoverable; when restoring an alias, restore its target first.

The core checks intentionally live outside this portable skills repository, in
your own agent guidance (for example, a global AGENTS.md or CLAUDE.md). Independent
visual review remains available through the existing agent-pr-review-link QA
interface when needed; no helper was removed.

## License

[MIT](LICENSE)
