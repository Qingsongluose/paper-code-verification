# Paper Code Verification Workflow

CS 495 capstone. The planner proposes a small test using repository source lines. A second Pi session checks its steps and file connections. A reviewer approves the plan before the Python runner executes it in Docker. The browser shows the outcome, reason and output checks.

## Start the local website
From the repository root on Windows with Python 3.11 or newer:

```powershell
python runtime_tests/ui/server.py
```

Open http://127.0.0.1:8765/. Viewing the catalog requires neither Docker nor a model connection. The snapshot contains saved plans and lightweight results, not live task history.

## Run the local checks
```powershell
python -m unittest runtime_tests.workflow.test_plan_review runtime_tests.workflow.test_executor_checks runtime_tests.workflow.test_output_audit runtime_tests.analyzer.test_response_contract runtime_tests.ui.test_catalog_http
```

## Prepare for a real run
Use Git to restore the official repositories at the revisions recorded in `runtime_tests/runner/configs`. Place them in a **sibling** directory named `runtime_tests/repos` next to this checkout, as expected by the catalog. The commands below create missing checkouts and leave existing ones alone. For an existing checkout verify its HEAD matches the configuration.

```powershell
Get-ChildItem runtime_tests/runner/configs/PCV-*.json | ForEach-Object {
    $config = Get-Content -Raw -LiteralPath $_.FullName | ConvertFrom-Json
    $target = $config.repository_path
    if (!(Test-Path -LiteralPath $target)) {
        git clone --no-checkout $config.repository_url $target
        if ($LASTEXITCODE -ne 0) { throw "Clone failed for $target" }
        git -C $target checkout --detach $config.revision
        if ($LASTEXITCODE -ne 0) { throw "Checkout failed for $target" }
    }
    if ((git -C $target rev-parse HEAD) -ne $config.revision) { throw "Revision mismatch for $target" }
}
```

Docker Desktop with Linux containers and PowerShell are needed for an execution. The seven Dockerfiles are prepared environments. The extra GloVe fault entry uses a separate local test commit; instructions for restoring it are in `examples/glove-fault/README.md`.

New model calls use Node.js, the Pi coding-agent CLI installed in the user's global npm directory, the configured Pi provider `school-ollama`, and an authorized Ollama connection on local port 11435 serving `pcv-kxsun-qwen36-27b-8k`. Credentials and the SSH connection are set up locally.

## Files for review
- `runtime_tests/analyzer/` reads repository evidence and checks model output.
- `runtime_tests/workflow/catalog_proposal.py`, `plan_review.py`, `executor_checks.py` and `catalog_web.py` implement planning, independent review, capability checks and the browser workflow.
- `runtime_tests/runner/`, `docker/` under runtime_tests and `runtime_tests/evidence/schema/` contain the executor, environments and result format.
- `runtime_tests/ui/` contains the web server and browser interface.
- `examples/output_checks/` contains the seven saved audit summaries. The two fault-test summaries in `examples/` record the observed decisions.
- `docs/` contains the English final report, presentation and architecture diagram.

The catalog uses results from different recorded runs. The original fastText training run failed; the separate patched environment is for diagnosis. The older automated-run index is a historical baseline.
