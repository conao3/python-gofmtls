# CI execution time

One conditional saving in .github/workflows/ci.yml. The job sets PYTHONPATH=src and the integration test runs python -m gofmtls.main. Installing dependencies with `uv pip install -r pyproject.toml --group dev` (B) skips the editable build in `uv pip install -e . --group dev` (A). Both Ruff checks and all 14 tests pass under B. Keep A for editable packaging coverage unless that check is provided elsewhere.

Median paired saving of 0.650282532 seconds per install on this VM. Hosted runner savings are unmeasured. Python 3.14.10 and uv 0.13.9 with a warm cache, one excluded warmup pair and five AB pairs. Each install uses a fresh temporary venv via --python and -q. Wall seconds include subprocess startup and exclude venv creation and queue time.

| A | B |
|---:|---:|
| 0.774598092 | 0.124315560 |
| 0.828030708 | 0.037470648 |
| 0.621559284 | 0.060317964 |
| 0.765406172 | 0.057214662 |
| 0.696996372 | 0.079057414 |

The single job cancels superseded runs by ref and has a 15-minute timeout. setup-uv uses its default cache behavior. Go formats temporary files with isolated caches and no module dependencies. No reusable Go module build, Nix, Cargo, forced serial build, duplicate job or source-built CI tool appears. All three action references use release tags matching actions.lock.

WORKFLOW_ACTIONS_LOCK_NEEDED: no
