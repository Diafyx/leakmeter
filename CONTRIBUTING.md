# Contributing to leakmeter

Thank you for helping. This guide explains how work moves from an issue to a merged pull request.

By taking part, you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md). To report a security issue, see [SECURITY.md](SECURITY.md). Do not open a public issue for it.

## Principles

- **Never overstate a result.** "Proven" is used only when the engines proved it. If a check fails, leakmeter gives no number.
- **Small pull requests.** One issue, one branch, one pull request. Small changes are easier to review and to revert.
- **Every claim has a test.** A bug fix includes a test that fails without the fix.

## Checks

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and, for the first command, `bash`. uv installs Python and the pinned tools for you.

```bash
bash scripts/check.sh
uv run pytest
```

The first command checks formatting, lint, types, spelling and workflows. The second runs the tests and fails if they cover less than 95% of the package. `uv run ruff format` fixes the formatting.

Some tests need the real engines, so `uv run pytest` leaves them out. To run them on Linux x86-64 or WSL, set `LEAKMETER_CBMC`, `LEAKMETER_GANAK` and `LEAKMETER_APPROXMC` to the programs that `poc/setup_engines.sh` puts in `.tools/`, then run `uv run pytest -m engines --no-cov`.

If you change `poc/`, also run it on Linux x86-64 or WSL. It must end with `ALL PASSED`. [poc/README.md](poc/README.md) lists what you need.

```bash
bash poc/setup_engines.sh
python3 poc/leakmeter_poc.py
```

CI runs all of this on every pull request and reports one result, `ci-gate`. A pull request can only be merged when `ci-gate` passes.

## Issues

Every change starts with an issue, so the work is agreed on before anyone writes code.

- Search the open issues first.
- For a large change, wait for a maintainer to agree on the approach before you start.
- A maintainer sets the labels and the milestone. New issues get `status/triage` until then.

## Branches

Name your branch `<type>/<issue>-<slug>`, for example `feat/12-loop-counters`. `<type>` matches the type in the pull request title.

## Commits

Every commit must be:

- **Signed** with an SSH or GPG key, so GitHub shows it as "Verified". See [GitHub's guide to commit signing](https://docs.github.com/en/authentication/managing-commit-signature-verification/signing-commits).
- **Signed off.** Add a `Signed-off-by:` line with `git commit -s`. It means you certify the [Developer Certificate of Origin](https://developercertificate.org): you have the right to submit the change under the project's license.

Write commit messages in the [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/) style.

## Pull requests

Pull requests are squash-merged, so the title becomes the commit on `main`. The title must be `type(scope): summary`:

- `type` is one of the types below.
- `scope` is one of the areas below, or `deps` for a dependency update.
- Add `!` before the colon for a breaking change.
- The summary does not end with a full stop.

| Type | Use it for | Label |
| --- | --- | --- |
| `feat` | A new capability | `type/feature` |
| `fix` | A bug fix | `type/bug` or `type/security` |
| `perf` | A performance improvement | `type/perf` |
| `refactor` | A code change that neither fixes a bug nor adds a feature | `type/refactor` |
| `test` | Tests only | `type/test` |
| `docs` | Documentation | `type/docs` |
| `ci` | CI, workflows and repository automation | `type/ci` |
| `build` | Build system, packaging or dependencies | `type/build` |
| `chore` | Maintenance with no code change | `type/chore` |

The areas are `core`, `engines`, `cli`, `mcp`, `plugin`, `docker`, `ci`, `docs` and `release`.

In the description, link the issue with a closing keyword, for example `Closes #12`, and keep every heading of the template. Write "N/A" under a heading that does not apply.

Maintainers set labels and milestones: exactly one `type/*` label, at least one `area/*` label, and the same milestone as the issue. Outside contributors can leave them to us.

### Size

Count added plus deleted lines, without generated files.

| Label | Changed lines |
| --- | --- |
| `size/S` | up to 100 |
| `size/M` | 101 to 300 |
| `size/L` | 301 to 700 |
| `size/XL` | 701 to 1500 |
| `size/XXL` | more than 1500. The pull request must say why it can't be split. |

## Labels

All labels are listed in [`.github/labels.yml`](.github/labels.yml). Add new labels there first.

## License

By contributing, you agree that your work is licensed under the [Apache License, Version 2.0](LICENSE).
