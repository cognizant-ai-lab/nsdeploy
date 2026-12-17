# Tests

## Running the Python tests

Run the commands from the top level of the repository, with the repository on `PYTHONPATH`:

```bash
export PYTHONPATH="${PYTHONPATH:+$PYTHONPATH:}."
```

The basic suite, which every PR must pass:

```bash
pytest -v -m "not integration and not smoke and not needs_server" -n auto
```

`-n auto` runs the tests in parallel with `pytest-xdist`. Leave it out to run them in one process, for example
when you debug a test.

Narrow the run:

```bash
pytest -v tests/actions/test_public_url.py                    # one module
pytest -v tests/actions/test_public_url.py::TestPublicUrl     # one class
pytest -v tests/actions/test_public_url.py::TestPublicUrl::test_an_unacceptable_url_is_refused  # one test
pytest -v -k "public_url and not refused"                     # tests whose names match an expression
```

## Markers

The basic suite leaves out tests with the markers `integration`, `smoke` and `needs_server`. These tests need
extra environment variables or a running server, so they are not run on every push. Run them by hand when your
change touches the code they cover:

```bash
pytest -v -m integration
pytest -v -m smoke
pytest -v -m needs_server
```

No test in the repository has one of these markers yet, so today the basic suite runs every Python test. The
markers are not registered in a pytest configuration file. When you add the first marked test:

- register its marker in `pyproject.toml` under `[tool.pytest.ini_options]`, so that pytest does not warn about an
  unknown marker;
- name the environment variables it needs in its docstring, and make it skip itself with a message that names a
  missing variable.

## Layout of the test modules

- Tests mirror the source path: the tests of `nsdeploy/actions/public_url.py` (class `PublicUrl`) are in
  `tests/actions/test_public_url.py` as the single class `TestPublicUrl`.
- Fakes and other helpers live in their own modules without the `test_` prefix, for example
  `tests/fake_http_response.py`, so that pytest does not collect them.
- Every directory below `tests/` that holds Python modules needs an `__init__.py`.

### Why every test directory needs `__init__.py`

`build_scripts/run_pylint.sh` passes `tests` to pylint as one package. Pylint follows only subdirectories that are
packages, so it skips a directory without `__init__.py` and all modules in it, without a warning, and the lint
gate passes. pytest still collects the tests in that directory, so the problem does not show up in a test run.

To list the directories below `tests/` that hold Python modules but no `__init__.py`:

```bash
find tests -name '*.py' -exec dirname {} \; | sort -u | while read -r dir; do
    [ -f "$dir/__init__.py" ] || echo "$dir"
done
```

## JavaScript runtime tests

The browser runtime has its own tests, `tests/*.test.mjs` and `tests/runtime_regression.mjs`. They need Node.js
and the TS-package runtime built first:

```bash
(cd runtime-build && npm ci && npm run build)
npm test
```

`npm test` runs the list of test files in `package.json`. When you add a `.test.mjs` file, add it to that list.

## Continuous integration

`.github/workflows/tests.yml` runs on every push to a branch other than `main` and on pull requests from forks:

- `quality-gate`: the shared Python quality gate of `cognizant-ai-lab/build-common`. It runs flake8,
  `build_scripts/run_pylint.sh`, `build_scripts/run_shellcheck.sh`, `build_scripts/run_markdownlint.sh`,
  hadolint and pytest with `-n auto`, on Python 3.12, 3.13 and 3.14.
- `runtime-tests`: builds `runtime-build` and runs `npm test`.

## Golden-output tests for site bundles

`tests/bundle/test_bundle_golden_output.py` generates several site bundles and compares every output file, byte for
byte, with snapshots checked into `tests/bundle/golden/`. The tests guard the refactoring of `nsdeploy/generate.py`
into the `nsdeploy/bundle` package: a refactoring step must not change any generated file.

Run them alone:

```bash
export PYTHONPATH="${PYTHONPATH:+$PYTHONPATH:}."
pytest -v tests/bundle/test_bundle_golden_output.py
```

They also run in the basic suite, because they need no marker.

### Cases

The cases are defined in `tests/bundle/bundle_cases.py`. Each case builds a fixed `DeploymentPlan` directly, so the
snapshots cover only bundle generation, not HOCON resolution.

- `static_basic`: a static bundle with no site URL.
- `static_full`: a static bundle under a site path, with an external MCP server, a public network, a linked and a
  pending link, ignored, omitted and missing tools, a composed theme with a welcome form, site assets and actions.
- `static_no_cruse_mock_llm`: a static bundle without CRUSE, with the mock LLM and without the TS-package shim.
- `served_basic`: a served site, including the private steward HOCON and `manifest.hocon`.
- `served_full`: a served site with the same inputs as `static_full`.

A snapshot holds every generated file except the copied browser runtime, which is a copy of `nsdeploy/runtime`.
`runtime/index.js` is kept, because a static bundle can replace it with the TS-package shim. Two more tests check that
the copied runtime matches the source and that generating a case twice gives the same files.

### When a test fails

A failure names the case and the file, and shows the difference. If the change to the output is not intended, fix the
code. If it is intended, update the snapshots:

```bash
NSDEPLOY_UPDATE_GOLDEN=1 pytest tests/bundle/test_bundle_golden_output.py
```

Then review the changes under `tests/bundle/golden/` with `git diff` and commit them with the code change, so that the
reviewer sees the output change in the PR.

To add a case, add its name and options to `BundleCases`, add a test method that calls `check`, and create its
snapshot with the command above.
