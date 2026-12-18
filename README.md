# personal-workflows
This repository contains my personal workflows.

## PR review (`review-my-prs.yml`)

Every 10 minutes, reviews each open, non-draft pull request I've authored, in any repository, and posts the review as a comment on the PR. Each commit is reviewed once; a new push gets a new review. Every review ends with the exact model and effort that produced it.

### Commands

Post these as a comment on the **Review settings** issue in this repo, or on any of my open PRs (a command on a PR also re-reviews that PR). Only comments by the repo owner are obeyed. Several commands can go in one message, separated by commas; `/provider` is always applied before `/model`.

| Command | Effect |
|---|---|
| `/provider nw` \| `claude` \| `google` | Switch provider; resets to that provider's default model |
| `/model <id>` | e.g. `/model kimi-k3.1-pro`, `/model claude opus-5.5` |
| `/model flash` | The provider's auto-updating fast model (the default) |
| `/effort low` \| `medium` \| `high` \| `xhigh` \| `max` | Reasoning effort, for every provider (default `high`) |
| `/review` | On a PR: re-review it now |

Default models: `nw-flash` (NeuralWatt tracking alias), `haiku` (newest Claude Haiku), newest Gemini Flash from `agy models`.

`google` needs the Antigravity CLI (`agy`) signed in on the machine running the job, so it doesn't work on GitHub-hosted runners.

### Secrets

| Secret | Source |
|---|---|
| `GH_PAT` | Classic personal access token, `public_repo` scope |
| `CLAUDE_CODE_OAUTH_TOKEN` | `claude setup-token` |
| `NEURALWATT_API_KEY` | NeuralWatt portal |

This repo is public so Actions minutes are free. Workflow logs are public too: keep secrets and private data out of them.
