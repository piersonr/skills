# Review tiers

The canonical review policy for every repository and every coding agent (Claude
Code, Codex, Cursor). A repository's own `AGENTS.md` may map its areas onto these
tiers, name its tooling, or add stricter requirements; it may not weaken them.

## Classify the committed change

Classify the **committed** diff against the base branch, not the working tree.
Record the tier, the reason, the approximate substantive changed-line count, and
the base and head commits in the pull request. Reassess after every fix or base
update. Size can raise the minimum tier; it never lowers a risk-based tier.

| Tier | When |
| --- | --- |
| **Routine** | Isolated, low-impact work with no sensitive boundary: copy, docs, config with no behavior change, a contained bug fix |
| **Substantial** | A new UI surface or route, cross-module behavior, many behavior-changing files, a member- or customer-facing flow, or roughly 200+ substantive changed lines |
| **High-stakes** | Regardless of size: access control, authentication, sessions, privacy or visibility, payments, data migrations or destructive data changes, deployment or release tooling, or subtle concurrency and race conditions |

Escalate a tier for novel or uncertain behavior, and record why.

### The tier line

State the tier in the pull request description on exactly one line that says nothing else:

```
Tier: high-stakes
```

The value is `routine`, `substantial`, or `high-stakes`. A `-`, `*`, or `+` bullet, bold or code
marks, a final period, and a template's `Tier (routine / substantial / high-stakes):` label are
fine. Put the reason on another line, such as `Reason: ...`. When the tier changes, edit this line
rather than adding a second one.

`agent-pr-review-link codex` interprets no other wording. It refuses to start without this line, or
with a second one that looks like it. If the line says less than high-stakes, it also refuses when
the word "tier" comes with the name of a higher tier, on the same line or just above it, its list
of boxes, or its table, when a line has "tier" and TBD, TBC, or undecided, and
when a ticked box names only a higher tier.

## What each tier requires

| Tier | Independent review before the PR | Local cross-lineage preflight | After the PR |
| --- | --- | --- | --- |
| Routine | One independent reviewer of the committed diff | Not used | Required CI and advisory feedback; **no automatic cross-lineage review** |
| Substantial | A stronger independent reviewer | Optional, for novel or uncertain behavior | Exact-head cross-lineage review of every substantial PR; the author assesses its findings before merge |
| High-stakes | Strong independent review; two independent lineages when the harness can launch both | Required when the other lineage's CLI is available | Advisory exact-head cross-lineage review; a human judges its evidence before merge |

**The independent pre-PR review is mandatory at every tier.** The session that
wrote the code does not count as its reviewer, and no local cross-lineage report
replaces it. Tell each reviewer the exact base and head commits, and that it is
read-only. It must name the head it examined.

**Cross-lineage** means the lineage that did *not* write the change: a Claude
reviewer for Codex/GPT-authored work, a Codex/GPT reviewer for Claude-authored
work. Cursor is a harness, not a lineage; declare the lineage of the model that
actually wrote the change. Two models of one lineage are not a cross-lineage review.

## Proportional review and evidence

Review requirements specify assurance, not a requirement to build tooling. Use
existing tools; a missing or broken helper does not by itself justify a replacement
framework, controller, evidence ledger or monitoring system. A supported alternative
means an already-installed tool used through its documented interface, preserving
required isolation, immutable committed-diff binding, review evidence and reviewer
publication attribution. Keep trusted installed review tooling separate from the
PR-controlled code. If no suitable alternative exists, report the gap: the dependent
gate remains unmet and its action does not proceed unless the narrowly scoped
human-judgment exception below applies. Continue unaffected authorized work
and supported recovery without inventing routine approval boundaries.

Normal evidence records reviewer identity and declared lineage, base/head, completed
review and findings/dispositions, deferred risks, and required CI on the candidate.
Published reviews must be posted by the reviewer, or by the launcher that ran it (see
"Publication stays with the reviewer"), and linked to the reviewed head.
Use existing helper records rather than duplicate state ledgers. Comparative reviewer
statistics, including accepted-unique counts, are optional for explicitly requested
experiments; they are not publication or merge gates.

Bounded preliminary local checks may run during development before formal review.
Final applicable validation must cover the post-review candidate. Refresh affected
evidence after fixes or base changes and explain why retained evidence remains valid;
do not automatically restart unchanged review or QA phases. A changed head still
needs the tier-required delta or full review described below. Required high-stakes
pre-publication review, final-head coverage, safety checks and approvals are unchanged.

Before the first push of a high-stakes candidate to a shared or public remote,
check the exact committed diff for credentials, private/prelaunch content, personal
data and newly disclosed access-control weaknesses as part of pre-publication
review. Record the head and result; unresolved disclosure risks block the push
and PR publication. Use the required review rather than adding a scanner or
separate review phase.

## Local cross-lineage preflight

A read-only review of an immutable snapshot of the committed diff, run before the
PR opens. It records the base commit, head commit, full-diff SHA-256, reviewer
identity, and a local report path.

- Use the repository's preflight helper where it has one, one per reviewing
  lineage: a Claude reviewer for Codex-authored changes, a Codex reviewer for
  Claude-authored changes.
- If the repository defines a helper but it fails or is missing locally, use only
  a supported alternative that satisfies every preflight assurance above. A helper
  failure alone does not qualify for the exception below; an unresolved gap blocks
  publication. `request-pov` is an outside opinion, not a snapshot preflight.
- Where the repository defines no preflight helper, or the other lineage's CLI is
  unavailable, the human-judgment exception permits publication only
  after an explicit decision accepting that specific preflight limitation. Record
  the gap in the PR, the accepting human, the decision and its candidate head.
  Keep this decision separate from routine recovery; do not re-ask for unchanged
  authority.
  It does not count as a completed review or waive independent review, required
  published review, CI, safety checks, action-time permissions, or merge/deployment
  approvals.

## Staleness, delta review, and full re-review

Review evidence is valid only for the head it examined. New commits, a moved base,
or a moved PR head make it stale. Check freshness when a run completes **and**
immediately before creating the PR or merging. Before PR creation, check the
required preflight evidence; after creation, check the evidence required by the
post-PR rule below.

- **Delta review:** only for a confined fix whose design, surface, permissions, and
  data boundary are unchanged. Show the reviewer both the change since the prior
  reviewed head and the full cumulative diff, and name both heads.
- **Full re-review:** required when a fix adds a surface, changes a permission or
  data boundary, changes the design, raises the tier, or invalidates an earlier
  assumption. Also required after a rebase or rewrite where the prior reviewed head
  is no longer an ancestor of the new one.

## Post-PR follow-up and stopping rule

The independent native review and local cross-lineage preflight above are
**pre-PR gates**. Once the PR exists, a confined fix does not automatically
restart those gates. For a routine PR, have one independent reviewer assess the
corrected head with a delta review; no automatic cross-lineage review is needed.
For substantial and high-stakes PRs, use a published cross-lineage delta follow-up
on each corrected head. Batching corrections should normally make this a single
follow-up. The prior preflight reports remain historical evidence at their original heads;
do not describe them as fresh reviews of the new head. A full re-review trigger
listed above requires renewed independent review and any local preflight required
by the tier, followed, for substantial and high-stakes PRs, by the published
review of the resulting head.

- **Batch corrections:** triage all available findings, apply the accepted fixes,
  and run affected validation before requesting the follow-up. Do not launch a
  separate review cycle for each nit. Batch remaining corrections before merge;
  batching never excuses a required exact-head review.
- **Focus the follow-up:** provide the delta, cumulative diff, prior findings and
  their dispositions. Review the delta and its interactions with the previously
  reviewed code. The cumulative diff supplies context; it is not a request to
  restart review of unchanged, settled material. Reopen a rejected finding only
  with new evidence, such as a failing case or a changed assumption or boundary.
- **Classify by effect:** reassess the tier and choose delta or full re-review
  from the effect of the correction. Changes to operational commands, recovery
  preconditions, thresholds, or safety claims affect operator behavior; a
  README-only diff is not exempt from the review its tier requires.
- **Stop when resolved:** the review phase is complete when the review required
  for the tier covers the current head, blockers are fixed, and every other accepted
  finding is fixed or explicitly deferred with a reason for human judgment.
  Zero nits is not a merge requirement. Do not request another review merely
  because CI finishes, a status check runs, or an unchanged finding repeats.
  New commits or base changes still require the delta or full review specified
  above. Required CI, unresolved actionable feedback, human judgment and separate
  merge/deployment authorization remain independent gates.

## Two kinds of evidence

Never let one stand in for the other:

| Evidence | What it proves |
| --- | --- |
| **Local feedback** — a preflight or local exact-head report | A reviewer read that exact diff. It is unpublished and cannot be checked by others |
| **GitHub-published review** | A review exists on that head. Its lineage is a declaration, because every agent posts as the same human account |

**Nothing verifies a reviewer's lineage.** Cross-lineage review never runs in CI
(see below), so no CI-verified provenance exists: both kinds above carry a
declared lineage, and neither may be described as verified. A provenance comment
that a removed CI reviewer left on an older pull request counts as a published
review of the head it names, and of no other head.

**A run is not "reviewed" because its process exited.** Count a local run only
when its report shows a completed, attested review that is still fresh. Count a
published review only when it is attached to the expected head commit.

## Publication stays with the reviewer

A cross-lineage review is published as the reviewer's own words, by one of two routes:

- **The reviewing agent**, in its own session.
- **The launcher that ran the reviewer** (`agent-pr-review-link`), when the reviewer
  has no way to post. The launcher is a fixed program, not an agent. It posts the
  reviewer's text without choosing, dropping or rewording findings; it only arranges
  them, disarms @mentions and HTML with invisible characters, shows text whose code
  blocks are not cleanly closed as written, writes the user's home directory as `~`, and cuts text too long for
  GitHub. A review that holds a credential is not posted at all. It
  labels the review with the reviewer's lineage, model, effort and reviewed head, says
  that it did the posting, and posts only while that head is live. After the target branch gains commits, it still
  counts the review if the PR branches from the same commit, because the PR's diff is
  then unchanged.

Never have the authoring session post another lineage's findings as a review, edit
them, or post a review the launcher saved but did not publish. Starting the launcher
from the authoring session is fine: that session never handles the findings.

Request a post-PR cross-lineage review for every substantial or high-stakes PR,
and for a routine PR only when the user explicitly asks. The tier requirement is
itself sufficient authorization to use the paths below.

**Cross-lineage review never runs in CI.** Do not run one through a GitHub Actions
workflow or a metered model API key, and do not add, re-enable, or dispatch a CI
reviewer in any repository. This does not restrict a `request-pov` outside
opinion, which is not a cross-lineage review under this policy. After the PR
exists, request the review through the reviewing lineage's own CLI:

- **Codex-authored PR → Claude review:** `agent-pr-review-link claude --start <full-pr-url>`,
  verified with `agent-pr-review-link claude --status --json <full-pr-url>`.
  `--follow-up` requests an exact-head re-review after fixes.
- **Claude-authored PR → Codex review:** `agent-pr-review-link codex <full-pr-url>`,
  run from the PR's checkout, starts a headless Codex review in the background
  on the user's ChatGPT login, never an API key. Codex reviews the exact head
  resolved at launch, with nothing writable, no network and no GitHub token; the
  launcher posts the review. Codex can read everything the repository has stored
  (stashed and unpushed work too), the PR context saved for it and system files, but not the checkout's working files or git
  settings, or the rest of the user's home. macOS still lets it see other running
  programs' environment variables. The launcher also refuses to post text that holds a credential in
  a known format; one in the repository's history in any other format would not be
  recognized.
  The tier, from the PR description or `--tier`, whichever is higher, sets the
  model: GPT-6.1 Terra at medium effort for routine, GPT-6.2 Sol at high effort
  for substantial (GPT-6.1 Sol on an older Codex CLI), and GPT-6.3 Astra at high
  effort for high-stakes. Verify it with
  `agent-pr-review-link codex --status --json <full-pr-url>`: only a `finished`
  job with result `reviewed` counts. A job that reports `head_moved`,
  `stale_head`, `base_changed`, `verification_unavailable`, `not_published`,
  `wrong_model`, `credential_found`, `incomplete_review`, `tier_raised`, `timed_out`, `failed` or `interrupted` is not a
  review of the current head.
  `--interactive` is the opt-out. It opens the Codex app with the request
  typed in, and nothing is sent until the user presses Enter. A prefilled,
  unsent request is not a review.

## Failure recovery

Report a reviewer failure once, with the specific condition and the recovery step,
without implying the pull request itself failed.

| Condition | Recovery |
| --- | --- |
| Reviewer CLI unavailable | For local preflight only, use the human-judgment exception above and its PR record requirements. Required post-PR review remains unmet until completed |
| Reviewer CLI signed out (for Codex, also an API-key login instead of ChatGPT) | Restore normal authenticated access through supported recovery, then retry; a sign-out alone does not qualify for the preflight exception |
| Run failed, timed out, or its supervisor died | Read its captured output, fix the cause, start a new run |
| Completed but unpublished, or not verifiable | Treat it as not reviewed; check the PR for a review that arrived late, read the reviewer's saved message for its findings if it was cleared of credentials, check the review target and head, then retry |
| Stale head | Delta or full re-review of the new head, as above |
