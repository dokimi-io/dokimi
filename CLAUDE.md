# Claude Code in this repository

Read by Claude Code at the start of every session, for everyone who works here.

How decisions are made, the standards every change is held to, and how pull requests work are
in [CONTRIBUTING.md](CONTRIBUTING.md). They apply to changes drafted with Claude Code exactly as
to any other.

## Branches, releases and the website

`main` is the current release and `dev` the next one, here and in dokimi-website. See
[Branches and releases](CONTRIBUTING.md#branches-and-releases).

- **Branch from `dev` and open the pull request against `dev`.** That includes a fix for the
  current release: cherry-picking it to `main` is the maintainers' call.
- **Never merge, tag or release.** A release is the maintainers' step.
- **Add the change's line to `CHANGELOG.md` under `## Unreleased`** when a user can see it.
- **Check dokimi.io before opening the pull request.** If a page of
  [dokimi-website](https://github.com/dokimi-io/dokimi-website) describes what changed (the
  getting-started guide, the concepts, how it works, the roadmap), open a pull request there too:
  against the same branch as this one, following that repository's README ("Rule number one":
  the site describes only what exists, with its *works today* and *planned* labels). Link the two
  pull requests to each other. If no page is affected, say so in the checklist.

## Attribution

- **End every pull request description, review, and pull request or issue comment with:**

  ```text
  🤖 Co-Authored-By [Claude Code](https://claude.com/claude-code)
  ```

  Never "Generated with Claude Code". The maintainers review every change and make every
  decision; an assistant drafts. "Co-Authored-By" says that, and "Generated with" does not.
- **Commit messages keep their trailer:** `Co-Authored-By: Claude <model> <noreply@anthropic.com>`.
