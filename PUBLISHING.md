# Reviewing and running a release

The publishing workflow is `.github/workflows/publish.yml`. Version 2.0.0 is the
first intended public release. This document describes the prepared process;
it does not assert that a release or hosted workflow has succeeded.

## Before running

Both indexes must have a GitHub Trusted Publisher for owner `githubyzhang`,
repository `cnea-v5-data-conversion`, workflow filename `publish.yml`, and the
corresponding environment (`testpypi` or `pypi`).

In GitHub Settings → Environments, verify **Required reviewers** is enabled for
both environments and includes the maintainer. Restrict deployment branches to
`main`. For a sole maintainer, leave Prevent self-review unchecked. The YAML
references these gates but cannot itself enable the repository's protection rules:
without required reviewers an environment job can start automatically.

Keep API tokens out of secrets and source: only the upload jobs request an OIDC
token through Trusted Publishing. The workflow does not run on a push, tag or
GitHub Release event. The separate tests workflow still runs on pushes/PRs.

## Review sequence

1. After approval to commit/push the reviewed files, open Actions → Publish
   reviewed 2.0.0 → Run workflow, select `main`, and type `2.0.0`. Launch only after
   agreeing to begin release preparation. Other repositories/branches/versions fail.
2. The workflow reruns the seven-job test matrix for that commit. It builds a
   candidate, checks both archive contents and fresh installations, and uploads a
   GitHub Actions artifact containing exactly two distributions plus review evidence.
   Review its SOURCE_COMMIT, SHA256SUMS and verified-artifacts.json. These CI-built
   files may have different hashes from earlier local builds; approve these hashes.
3. Approve the **testpypi** environment only when ready to upload there. This is
   the first external package upload. The workflow verifies both remote hashes,
   then installs the hash-pinned wheel from TestPyPI and runs all installed tests.
   Runtime dependencies come separately from PyPI, not TestPyPI.
4. Only after TestPyPI verification passes does **pypi** become eligible. Review
   the evidence and separately approve that environment to upload the same files
   to production. Do not approve it merely because TestPyPI succeeded.
5. The final job checks PyPI hashes and a fresh hash-pinned installation, including
   imports, CLI entry points, voltage conversion, Kilosort export and resume tests. Record the run URL,
   source commit, artifact hashes, index URLs and publication times in release notes.

No GitHub Release or tag is automatically created. Artifact retention is 30 days.
All uploads use the immutable artifact ID from this run; publication jobs do not
check out or execute the package source. Only two expected files reach the upload
action; checksums are rechecked immediately before each upload.

## Failures and retries

Failed tests/builds block all uploads. Failed TestPyPI verification blocks PyPI.
Duplicate uploads fail (`skip-existing: false`); the workflow does not silently
accept a possibly different existing release. A failed post-upload check does not
undo an upload. Inspect index state and compare hashes before any retry.

If verification alone fails transiently, rerun only the failed verification jobs
using the original successful build artifact. Do not rerun successful uploads or
start a new build under an already uploaded version. If a partially completed
upload, cancellation, rejected approval or expired artifact prevents continuation,
review a recovery plan explicitly; the workflow has no automatic replacement path.
Source fixes after publication require a new distribution version and an explicit
checkpoint-compatibility assessment; do not change the converter version blindly.

## Validation status

The workflow is prepared locally. Offline verification-helper tests and YAML checks
do not prove GitHub environment protection or PyPI OIDC configuration. Both must
be checked before the first authorized run. Actions currently use documented
version refs; they are not pinned to full commit SHAs.

References: [PyPA publishing guide](https://packaging.python.org/en/latest/guides/publishing-package-distribution-releases-using-github-actions-ci-cd-workflows/),
[Trusted Publishing action](https://github.com/pypa/gh-action-pypi-publish).
