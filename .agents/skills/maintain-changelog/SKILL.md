---
name: maintain-changelog
description: Maintain searxng-serper's CHANGELOG.md. Use when documenting a user-visible change, preparing release notes, or checking release versions, dates, and links.
---

# Maintain the changelog

Follow [Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/)
and [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
Edit only the repository's `CHANGELOG.md`. Do not read `.env`, include secrets, or
bump a version, create a tag, push, or publish. Keep the README unchanged.

## Record an unreleased change

1. Read the current changelog, the relevant diff and tests, and Git history since
   the most recent verified release. If there has been no release, read the
   initial history instead. Use commits as evidence, not as changelog entries.
2. Keep one undated `## [Unreleased]` section above all releases. Add each
   notable user-facing change once under Added, Changed, Deprecated,
   Removed, Fixed, or Security, in that order. Omit empty categories.
3. Write plain, concise bullets about behavior and any limitation users need
   to know. Skip internal work unless it affects users. Don't make claims about
   the live provider that only a fixture test supports.

## Prepare or audit a release

- Read `pyproject.toml` and `.github/workflows/release.yml`. A `v*` tag push
  triggers the workflow, which checks the tag against `v$(uv version --short)`.
  The workflow publishes to PyPI before creating the GitHub release. Its GitHub
  notes are generated separately; the workflow does not read the changelog.
- Verify the release through the project's published GitHub release or PyPI
  metadata. Check the corresponding tag and project version at that revision
  (the version on the current branch may differ). A local build, a Git tag,
  or a commit date alone does not prove publication. If the release is planned
  or the evidence is missing, leave the entries under Unreleased.
- Move the released entries into `## [X.Y.Z] - YYYY-MM-DD` using the confirmed
  version and publication date. Keep releases newest first and leave Unreleased
  at the top for new changes. If only one destination is verified, do not claim
  the release is available from both.
- When published tags exist, use the repository URL in `pyproject.toml` to link
  Unreleased to the latest tag compared with `HEAD` and later releases to their
  preceding tag comparison. Link the first release to its published release
  page. Verify refs and destinations; omit links that cannot be confirmed.

Review the changelog diff and run `git diff --check`. Confirm that entries are
not duplicated and that every dated release and link is backed by evidence.
Report any release claims you could not verify.
