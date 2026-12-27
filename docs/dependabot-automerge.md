# Dependabot auto-merge

`.github/workflows/dependabot-automerge.yml` squash-merges Dependabot pull requests
that are **patch or minor**, once every other check on the PR is green. Majors are
left open for a human.

## Why a workflow rather than GitHub's own auto-merge

`gh pr merge --auto` needs two things: `allow_auto_merge` on the repository, and branch
protection on `main` with required status checks. Without required checks there is
nothing for auto-merge to wait on, so it merges immediately — which is the opposite of
the intent.

Half of that is now satisfied: `main` requires four CI contexts as of 2026-09-10 (see
[required-status-checks.md](required-status-checks.md)). `allow_auto_merge` is still
off at the repository level, which is a settings toggle rather than a code change. Turn
it on and this whole workflow collapses to a single `gh pr merge --auto` call — the
polling exists only to cover that gap.

It also runs entirely on `GITHUB_TOKEN` and GitHub's Actions budget. A Claude-driven
alternative would authenticate with `CLAUDE_CODE_OAUTH_TOKEN`, which draws on the same
five-hour session pool as local sessions and can empty it unattended.

## What it does

Triggered via `workflow_run` when the `CI` workflow completes with `success` on a
`pull_request` event authored by `dependabot[bot]`. (`pull_request_target` was retired
after GitHub blocked it by default on public repositories on 2026-12-02.)

| Step | Behaviour |
|---|---|
| Gate | Runs only when `workflow_run.event == 'pull_request'`, `conclusion == 'success'`, and `actor.login == 'dependabot[bot]'` |
| Metadata | Resolves the matching open non-draft Dependabot PR for `head_sha` via the GitHub API, then reads the `updated-dependencies` block of its head commit, which must be a verified `dependabot[bot]` commit |
| Majors | Every entry must be `semver-minor` or `semver-patch`; anything else, or missing metadata, sets `skip=1` and leaves the PR open for a human |
| Wait | Polls `gh pr checks` every 30 s, up to 25 minutes |
| Merge | `gh pr merge --squash --match-head-commit <head_sha>`: refused if the PR moved during the wait |

For a **grouped** PR, every entry is checked — one major anywhere in the group holds
the whole PR back.

Indirect dependencies carry no `update-type` (#211, for example). For those, the majors
are compared from the `bump <name> from X to Y` text of the same commit message, and `Y`
must equal the entry's `dependency-version`.

**Never read versions from the PR title or body.** The body quotes release notes, full of
unrelated versions, and Actions bumps have no minor part (`from 6 to 7`). A parser that
did so would have merged #160, a major of `actions/checkout`, on the strength of minor
bumps in its changelog.

## Two details that are easy to get wrong

**The wait step excludes this workflow's own job by name.** A `workflow_run` run is
attached to the default branch, so it should not appear in the PR's check list. It did
under the earlier `pull_request_target` trigger (seen on #240), where the job would have
waited on itself until its timeout. The filter stays so that a change of trigger cannot
bring that back.

**Check states are matched by allowlist, not denylist.** `gh` reports well over a dozen
states — `REQUESTED`, `ERROR` and `STALE` among them. An earlier version listed the
pending states and treated everything else as finished, which would have merged on a
check that had errored or had not started yet. Only `SUCCESS`, `SKIPPED` and `NEUTRAL`
count as done-and-fine; a named set counts as failed; anything else keeps the loop
waiting, which is the safe direction to be wrong in.

**`gh pr checks` exits non-zero when checks are pending (8) or failing (1).** Under
`set -e` that aborts the step before the JSON is read, so the call tolerates a non-zero
status and the parsed state is what decides. A PR with no checks reported yet parses as
an empty array and keeps waiting.

## Security

`workflow_run` runs with the default branch's token and write permissions, so the
workflow must never check out or execute the PR's code. It does not — every step talks
to the GitHub API only. Do not add an `actions/checkout` step to this file.

## Related configuration

Every ecosystem has a **7-day cooldown**: Dependabot proposes a version only once it is 7 days old (3 days when nothing is configured). Green checks show that the site works, not that a package is honest, and harmful releases are usually withdrawn within days. The cooldown applies to routine updates only; security fixes are proposed at once.

`.github/dependabot.yml` already groups npm minor/patch updates into a single
`web-minor-patch` PR and ignores majors for `next`, `react`, `react-dom` and
`@next/eslint-plugin-next` (kept on the same major as `next`). Grouping matters beyond noise: separate PRs that each touch
`web/package-lock.json` conflict with one another, and GitHub reports every one of them
as mergeable until the first one merges.

Transitive-only bumps fall outside the declared-dependency groups and still arrive as
their own PR (`@babel/core` in #232, for example).
