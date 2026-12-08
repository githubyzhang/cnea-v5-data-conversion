# Reviewing and running a release

## Release 2.0.1

2.0.1 is a documentation-only update addressing first-user integration feedback.
Published on December 8, 2026 (America/New_York). Changes clarify calibration defaults,
sampling-rate semantics, source IDs versus binary columns, shank numbering,
ADC-count polarity and chunk-aware block selection. The packaged guide no longer
asserts a publication status that becomes stale after release.

Conversion/export code and defaults are unchanged. The legacy internal
`converter_version=3.0.0` resume identifier, HDF5 checkpoint schema 3 and binary
export schema 1 are retained; valid existing outputs remain
compatible. Only distribution metadata and version-specific release tooling move
to 2.0.1. Published 2.0.0 files remain unchanged.

- [PyPI](https://pypi.org/project/cnea-v5-data-conversion/2.0.1/) and
  [TestPyPI](https://test.pypi.org/project/cnea-v5-data-conversion/2.0.1/).
- Release source: [35d207a](https://github.com/githubyzhang/cnea-v5-data-conversion/commit/35d207a8381ef3b8aa0bb5b61ed84a05b5c3e267).
- [Release workflow](https://github.com/githubyzhang/cnea-v5-data-conversion/actions/runs/48152002814).
- All seven platform/dependency jobs passed. Fresh local installations from both
  indexes passed 50 package tests, CLI checks and `pip check`.
- Both indexes contain the same verified files, promoted without rebuilding.
- Hosted installation checks passed on both indexes. The first PyPI check saw
  only 2.0.0 in the pip index immediately after upload; retrying only verification
  succeeded after index visibility caught up. No upload or build was repeated.

Install with `python -m pip install cnea-v5-data-conversion`; upgrade an existing
installation with `python -m pip install --upgrade cnea-v5-data-conversion`.
Pin this release with `==2.0.1`.

SHA-256:

```text
1034305211430673aba89feb5e7df5aae3fdabda2f6823393c6edc25be7dd5c4  cnea_v5_data_conversion-2.0.1-py3-none-any.whl
b5e60b964d6515df9259f87cce1e5151f617ea580b79794d83639983397e6d22  cnea_v5_data_conversion-2.0.1.tar.gz
```

Do not dispatch the workflow again for 2.0.1 or replace published files.
Future releases require a new version and separate publication authorization.

## Release 2.0.0

Published on **December 7, 2026 (America/New_York)**, December 8 UTC:

- [PyPI](https://pypi.org/project/cnea-v5-data-conversion/2.0.0/) and
  [TestPyPI](https://test.pypi.org/project/cnea-v5-data-conversion/2.0.0/).
- Release source: [f28713e](https://github.com/githubyzhang/cnea-v5-data-conversion/commit/f28713ea8c65260fc9a540a36d1da18185db1669).
- [Successful release workflow](https://github.com/githubyzhang/cnea-v5-data-conversion/actions/runs/47977980910).
- All seven platform/dependency CI jobs passed. Both index installations passed
  50 package tests, CLI checks and `pip check`; published hashes were independently
  verified against the exact CI-built files. The same bytes were promoted from
  TestPyPI to PyPI without rebuilding.

To install the historical 2.0.0 release, pin `==2.0.0`.

SHA-256 of the published files:

```text
ec62057d6ba335434aaef3b95e1bddc95ed6a08022578526e1db0c9106e056ca  cnea_v5_data_conversion-2.0.0-py3-none-any.whl
a0c8519e4cd22f3dd05cc2a9d9d01fd41573b4d3a7b3f0aef08716259b02742a  cnea_v5_data_conversion-2.0.0.tar.gz
```

Published files are immutable. Later repository documentation updates do not
replace the wheel, source archive or their embedded README on PyPI. Do not rebuild
or rerun uploads for 2.0.0 or 2.0.1. For a future release, first update and review the version,
workflow guards, artifact names and verification tools. Assess converter/checkpoint
compatibility separately; do not change those versions merely for documentation.

The process below records the release procedure used by `.github/workflows/publish.yml`.
Its current version guard and artifact names target the already-published 2.0.1.
Update these before preparing a future release.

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

## Review sequence for a new version

1. After updating the version-specific guards and approving the source commit/push,
   open Actions → the publishing workflow → Run workflow. Select `main` and enter
   the newly reviewed version. Launch only after agreeing to begin release preparation. Other repositories/branches/versions fail.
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

The 2.0.0 and 2.0.1 workflows completed successfully with Trusted Publishing on both indexes.
Required reviewer gates were verified for both environments. Deployment branch
policies were unset; the workflow guard enforced `main`. Recheck protections and
configure branch restrictions before future runs; offline tests alone do not
prove external account settings. Actions currently use documented
version refs; they are not pinned to full commit SHAs.

References: [PyPA publishing guide](https://packaging.python.org/en/latest/guides/publishing-package-distribution-releases-using-github-actions-ci-cd-workflows/),
[Trusted Publishing action](https://github.com/pypa/gh-action-pypi-publish).
