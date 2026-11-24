# CI

**Status: drafted, not enabled.** The workflow `.github/workflows/ci.yml` and this page live on the local branch `ci-draft`, not on `main`, and nothing here has been pushed. Until the secret below exists the `data-build` job would fail, so enable it deliberately. The README shows the CI badge as pending for the same reason.

## What runs

On every push and pull request, one concurrency group per branch or PR (a new push cancels the older run):

| Job | Needs data? | Runs |
|---|---|---|
| `static` | no | `make guard`, `make lint`, `make pytest`, `dbt parse` |
| `data-build` | yes (private repo) | check out `acme-rewards-data` with a read-only deploy key, `make gen` there, then `make qa` here (guard, lint, pytest, parse, build, test, reconcile) |

`data-build` runs after `static` passes and is skipped for fork pull requests and Dependabot runs, where GitHub does not provide secrets.

Hardening: `permissions: contents: read`, `persist-credentials: false`, job timeouts, no `pull_request_target`. Actions are pinned to commit SHAs with the version as a trailing comment (`actions/checkout` v7.0.1, `astral-sh/setup-uv` v10.3.3, the same pins as the sibling data repo; each SHA was checked against its tag with `gh api repos/<owner>/<repo>/git/ref/tags/<tag>`). Dependabot (`.github/dependabot.yml`) proposes bumps weekly. The runner image is `ubuntu-26.04`, not `ubuntu-latest`, so a moved label cannot change CI unannounced.

**Nothing is uploaded.** No artifacts: `target/` and `logs/` hold absolute paths and `data/` holds the built warehouse, and none of them leaves the runner. The deploy key is written to a `0600` file only for the checkout step and removed when the step ends. GitHub's SSH host key is written into the workflow (it is published at `https://api.github.com/meta`, field `ssh_keys`), so there is no trust-on-first-use scan. No third-party action touches the key.

## Secret to create: `ACME_DATA_DEPLOY_KEY`

A read-only deploy key on the data repo, whose private half is a secret of this repo.

```bash
# 1. a key pair used for nothing else, without passphrase, outside any repo
ssh-keygen -t ed25519 -N "" -C "acme-kpi-layer CI read-only" -f ~/acme_data_deploy_key

# 2. the public half becomes a READ-ONLY deploy key of the data repo
#    (no --allow-write flag: gh adds deploy keys read-only by default)
gh repo deploy-key add ~/acme_data_deploy_key.pub \
  --repo aprianimmanuel/acme-rewards-data --title "acme-kpi-layer CI (read-only)"

# 3. the private half becomes the secret of THIS repo
gh secret set ACME_DATA_DEPLOY_KEY --repo aprianimmanuel/acme-kpi-layer < ~/acme_data_deploy_key

# 4. delete the local copies: GitHub keeps the secret, the file is no longer needed
shred -u ~/acme_data_deploy_key ~/acme_data_deploy_key.pub
```

Check in the browser: data repo > Settings > Deploy keys (the key must show "Read-only"), this repo > Settings > Secrets and variables > Actions. Rotate by repeating the steps and deleting the old deploy key. Then push `ci-draft` (or merge it into `main`) and open a pull request to see both jobs run.

## Not in CI

- **`make scan`** (confidentiality check) cannot run in CI: its denylist is kept outside the repository on purpose, so a runner has nothing to scan against. It stays a local step; run it before every commit and push.
- **CD**: this is a KPI layer over a synthetic dataset, not a deployed service. There is no release or deploy job.

## Alternative: make the data repo public later

If `acme-rewards-data` is ever made public (after its own confidentiality and licence review; that is a separate decision), the `data-build` checkout step becomes a plain checkout and the secret goes away:

1. replace the step "Check out the private data repo" with a second `actions/checkout` (same pinned SHA, `persist-credentials: false`) using `repository: aprianimmanuel/acme-rewards-data` and `path: acme-rewards-data`. A checkout path must lie inside the workspace, so point `ACME_BRONZE_PATH`, `ACME_TRUTH_PATH` and the working directory of the "Generate" step at `${{ github.workspace }}/acme-rewards-data` instead of `${{ runner.temp }}/acme-rewards-data`;
2. delete the secret: `gh secret delete ACME_DATA_DEPLOY_KEY --repo aprianimmanuel/acme-kpi-layer`;
3. delete the deploy key from the data repo: `gh repo deploy-key list --repo aprianimmanuel/acme-rewards-data`, then `gh repo deploy-key delete <id> --repo aprianimmanuel/acme-rewards-data`;
4. the fork-PR condition on `data-build` can then be dropped.
