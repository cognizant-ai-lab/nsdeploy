# Tests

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
