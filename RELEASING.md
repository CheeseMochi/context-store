# Releasing

context-store is published as a noarch conda package on the
[`cheesemochi`](https://anaconda.org/cheesemochi) channel, which is how agent-org installs it.

1. Bump the version in `pyproject.toml` and `recipe/meta.yaml` (`set version`) in a pull
   request. CI builds the conda package on every PR, so a broken recipe shows up there.
2. After the merge, tag the merge commit and push the tag:

   ```bash
   git checkout main && git pull
   git tag v0.4.0 && git push origin v0.4.0
   ```

3. The `release` workflow checks the tag matches the recipe, builds and tests the package,
   uploads it to the `cheesemochi` channel and creates a GitHub release with notes.

Install it with `conda install -c cheesemochi -c conda-forge context-store`.

## One-time setup

- Repository secret `ANACONDA_API_TOKEN`: an anaconda.org token for the `cheesemochi` account
  with upload scope (the same one dagu-feedstock uses).
