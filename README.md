# personal-workflows

Personal GitHub workflows. **Review my PRs** automatically reviews eligible PRs on explicitly configured repositories and keeps a private inbox. Repositories where the reviewer App is installed can also opt into commit-specific reviews on the PR itself.

## Set up the automatic reviewer

1. Put this workflow and the `pr-review/` directory on the default branch of an **ExperiencesXP-owned private GitHub repository**. Enable Issues there and create a private review inbox issue. The public source repository is intentionally not a deployment target.
2. Set repository variables:
   - `REVIEW_INBOX_ISSUE`: the private inbox issue number.
   - `REVIEW_REPOS`: a JSON mapping such as `{"yapfast/yapfast":"inbox"}`. Add repositories you control or have permission to publish to with mode `post`. Listing a repository opts its reviewed diffs into transfer to the configured model provider.
   - `REVIEW_REQUEST_USD`: a positive per-request preflight estimate cap, in USD; choose your own amount.
   - Optional `REVIEW_MODEL` (default `nw-flash`), `REVIEW_EFFORT` (default `high`), and `REVIEW_BUDGET_EPOCH` (default `1`; change after fixing a budget block to allow a fresh attempt).
3. Store a **dedicated, capped** NeuralWatt key under the `NEURALWATT_API_KEY` secret. Its key allowance must cover the per-request ceiling. [Allowances](https://docs.neuralwatt.com/guides/allowances) bound account exposure; free energy can give way to normal billing and the per-request cap is a preflight estimate, not a free-only switch.
4. For private source repos or PR posting, install a GitHub App on selected repositories with **Contents: read** and **Pull requests: write** as needed. Set `REVIEW_APP_ID` and `REVIEW_APP_BOT` (the actual `slug[bot]` login) as variables and `REVIEW_APP_KEY` as a secret. The workflow asks for read-only access during discovery and mints a separate, repository-scoped installation token to publish. Public upstream repositories can use inbox mode without an App installation.

The schedule requests a sweep every ten minutes; GitHub can delay it. A trusted App webhook relay can dispatch `review-wake` for immediate sweeps on ready-for-review, new commits and comment events. The workflow ignores event payload targets and discovers eligible PRs itself. The relay is not part of this deployment. A closed or draft PR is skipped. Reviews are keyed by PR, head commit and explicit rerun request; the diff uses immutable commit IDs. Delivery retries use the stored inbox result. Temporary model failures back off; budget rejections stay blocked until policy changes or an explicit rerun. Usage receipts stay private. Short-lived Actions artifacts include inputs and results, so restrict hub access to people authorized to read those diffs.

### Optional PR commands

Post one command in a comment on the relevant PR. Only the configured owner's numeric GitHub identity is recognized. Keep toggle comments in place.

| Command | Effect |
| --- | --- |
| `/review off` | Pause this PR |
| `/review on` | Resume automatic review of this PR |
| `/review rerun` or `/review` | Queue another review on the next sweep, if enabled |

### Provider routes

The shared inbox currently uses NeuralWatt's text API. The model job receives an immutable diff and only the NeuralWatt key; it does not check out PR code, run model tools or receive a GitHub posting token. Use [Claude Code's GitHub Action](https://code.claude.com/docs/en/github-actions) for its documented subscription setup or [Codex's GitHub integration](https://learn.chatgpt.com/docs/third-party/github) where enabled. Those native integrations run separately and do not feed this inbox. The shared reviewer does not silently switch to another provider or paid API.

Run the offline regression suite with `python3 -m unittest discover -s pr-review -v`.
