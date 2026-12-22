# Contributing to context-store

Thanks for wanting to help. context-store aims to stay small: a thin, permissioned layer over
markdown and git that any agent runtime can use. Read [How it works](docs/how-it-works.md)
first.

## Setting up

```bash
gh repo clone CheeseMochi/context-store
cd context-store
conda env create -f environment.yml
conda run -n context-store pip install --no-deps --no-build-isolation -e .
conda run -n context-store pytest
```

Use the conda env for everything; dependencies come from conda-forge. A new dependency goes in
both `environment.yml` and `pyproject.toml`, and needs a reason in the PR.

The tests in `tests/test_store.py` create a fresh store in a temporary folder for each test and
call the store, sync and MCP tools directly. They need nothing but git.

## What fits

- **Keep it general.** Nothing about one project, company or agent runtime. A store is
  markdown in git; the MCP server is how agents reach it.
- **Keep permissions simple and safe.** Reading stays open; writing stays checked on every
  call; `access.toml` stays out of reach of the tools. A change that loosens any of this needs
  an issue first.
- **Stay OKF.** Whatever the store writes must pass `context-store check`.
- **Prefer adopting to building.** Search, indexing, sync: if a solid tool already does it, say
  in the PR why it doesn't fit before adding code.
- **Stay under 1,000 lines.** That's the budget for `context_store/*.py`, and a test checks it.
  Tests and docs don't count. When a change won't fit, look for something to trim or an open
  tool to take over first; raising the budget is the owner's call.

## Making a change

- **A behavior change comes with a test.** Permissions and refusals especially: test both what
  is allowed and what is refused.
- **Tool descriptions are the agents' docs.** When you change a tool, update its docstring and
  the server's `INSTRUCTIONS`, and the tool table in [docs/usage.md](docs/usage.md).
- **Bump the version** in both `pyproject.toml` and `recipe/meta.yaml` for a change users notice, and say what changed in
  the PR.

## Style

- Python 3.11+, type hints, a docstring on every public function, `from __future__ import
  annotations`. Standard library first.
- Errors a caller should see are `StoreError`s with a message that says what to do instead.
- Comments say why. Match the density of the file you're in.

## Pull requests

One change per PR, with a description of what it does, why, and how you tested it. Run
`pytest` before you open it.

## Reporting bugs and ideas

Open an issue with what you ran, what you expected and what happened. Take private content out
of any store excerpt first. Security problems go through [SECURITY.md](SECURITY.md).

## Releasing

Maintainers follow [RELEASING.md](RELEASING.md). CI runs the tests and builds the conda package
on every pull request (`.github/workflows/test.yml`).
