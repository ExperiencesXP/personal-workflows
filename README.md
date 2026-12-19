# personal-workflows

Personal GitHub workflows.

## Review my PRs (`review-my-prs.yml`)

Every 10 minutes (GitHub may delay scheduled runs), this finds each open, non-draft pull request I've authored in any **public** repository and posts an AI review as a comment on the PR. Each commit is reviewed once; a new push gets a new review. Every review ends with the exact model that served it, the effort actually applied, and the commit reviewed.

Nothing is installed on the repositories I contribute to. This hub must stay public: that keeps Actions free, and the workflow refuses to run in a private repository. PRs in private repositories are skipped, so their code never passes through this public hub.

### Commands

Comment them on the **Review settings** issue (created on the first run) or on any of my open PRs. Only my own comments are obeyed. Several can share one comment, separated by commas: `/provider` is applied first, then `/model`, then `/effort`. A command posted on a PR also re-reviews that PR.

| Command | Effect |
| --- | --- |
| `/provider nw` \| `claude` \| `google` | Switch provider; the model resets to that provider's flash default |
| `/model <id>` | e.g. `/model kimi-k3.1-pro`, `/model claude opus-5.5`. Close misspellings of NeuralWatt IDs are corrected and reported |
| `/model flash` | `nw-flash` (NeuralWatt's tracking alias), `haiku` (newest Claude Haiku) |
| `/effort none` \| `minimal` \| `low` \| `medium` \| `high` \| `xhigh` \| `max` | Reasoning effort (default `high`) |
| `/review` | On a PR: re-review it now |
| `/review off` \| `/review on` | On a PR: pause or resume automatic reviews |

`google` needs the Antigravity CLI signed in on the machine running the job, which GitHub-hosted runners can't do; it reports that instead of reviewing.

### Setup

Secrets:

| Secret | Source |
| --- | --- |
| `GH_PAT` | Classic personal access token with only the `public_repo` scope. Posts the review comments, as me |
| `NEURALWATT_API_KEY` | A dedicated NeuralWatt key **with its own allowance**. The reviewer refuses to use a key without one |
| `CLAUDE_CODE_OAUTH_TOKEN` | `claude setup-token` (only needed for `/provider claude`) |

Variables:

| Variable | Meaning |
| --- | --- |
| `REVIEW_REQUEST_USD` | Required for NeuralWatt: the per-request cost cap, sent as `X-Request-Allowance-USD` |
| `REVIEW_BUDGET_EPOCH` | Optional. After a budget block (HTTP 402), change this value to allow a new attempt |

Then run **Review my PRs** once from the Actions tab.

### How it's split

- **collect** (read-only `GITHUB_TOKEN`): finds PRs, applies commands, fetches the diff between immutable commit IDs.
- **review** (model credentials only, no GitHub token, no checkout of PR code): sends each diff to the provider.
- **publish** (`GITHUB_TOKEN` for this repo's issues, `GH_PAT` for PR comments): checks the PR head hasn't moved, posts the review, and records failures once in the settings issue.

Model output is treated as untrusted: `@`-mentions are neutralised and hidden markers stripped before posting. Temporary provider failures back off 45 minutes and stop after 3 attempts; budget blocks wait for `REVIEW_BUDGET_EPOCH` to change; other failures wait for `/review`.

Run the offline tests with `python3 -m unittest discover -s pr-review -v`.
