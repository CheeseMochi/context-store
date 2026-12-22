# Releasing

context-store is published as a noarch conda package on the
[`cheesemochi`](https://anaconda.org/cheesemochi) channel.

1. Bump the version in `pyproject.toml` and `recipe/meta.yaml` (`set version`) in a pull
   request. CI builds the conda package on every PR, so a broken recipe shows up there.
2. After the merge, tag the merge commit and push the tag:

   ```bash
   git checkout main && git pull
   git tag vX.Y.Z && git push origin vX.Y.Z
   ```

3. The `release` workflow checks the tag matches the recipe, builds and tests the package,
   uploads it to the `cheesemochi` channel and creates a GitHub release with notes (or keeps
   the one you made, if you created the tag from GitHub's Releases page).

Install it with `conda install -c cheesemochi -c conda-forge context-store`.

## One-time setup

- A GitHub environment named `release` (Settings, Environments): the owner as required reviewer,
  deployments limited to tags matching `v*`, and the secret `ANACONDA_API_TOKEN`: an
  anaconda.org token for the `cheesemochi` account with upload scope. Kept there and not as a
  repository secret, only an approved release run can read it.
