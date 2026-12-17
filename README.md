# darmiyan seed

`seed` runs any command and treats its errors as observations.

```
pip install darmiyan-seed
seed <command ...>          run under the seed
seed --status               what it expects, and every heal it kept
seed --undo                 undo the last kept heal
seed --hook <command ...>   run <command> under the seed on every git commit
```

It keeps its memory in `.seed/` at the root of the repository and never edits code.
A heal only changes how the command runs (environment, working folder, packages kept
inside `.seed/`).

How it decides

- **Home**: the command runs with no error signal.
- **Mirror**: the error, printed as an `ERROR-OF` line so [error-of](https://github.com/0x-auth/error-of) records it.
- **Twin**: every kept heal is written with its undo.
- **Pull**: a heal is kept only if the error shrinks with no new kind of error, or the
  targeted error is gone and the run got further (the next error was hidden behind it).
  Anything else is undone and reported.
- **Momentum**: each run is compared with what the seed expected from the run before;
  it prints `actual - expected`.

Built-in heals: install a missing Python module into `.seed/site`; run from the one
folder where a missing file actually is; retry a transient failure. Add your own as
`HEALS = [...]` in `seed_heals.py` at the root. Standard library only.

## In CI: the GitHub Action

```yaml
permissions:
  contents: read
  pull-requests: write
steps:
  - uses: actions/checkout@v4
  - uses: 0x-auth/darmiyan-seed@v0
    with:
      run: pytest -q
```

The step runs your command under the seed. Every kept heal, and every heal refused because it
would have made things worse, goes into the job summary and as a comment on the pull request,
with what to change so the heal is no longer needed. The step's exit code is the command's
exit code after healing. Outputs: `exit-code`, `heals`.
