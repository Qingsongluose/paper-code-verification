"""Check declared needs against the catalog executor and route observed failures."""
from pathlib import Path


def check_capabilities(config: dict, directory: Path) -> dict:
    supported = {'cpu', 'sequential_steps', 'environment_variables', 'file_io'}
    required = config.get('required_capabilities', ['cpu', 'sequential_steps'])
    issues = []
    if not isinstance(required, list) or not all(isinstance(name, str) for name in required):
        issues.append('Invalid required_capabilities list in the project configuration.')
    else:
        missing = sorted(set(required) - supported)
        if missing:
            issues.append('Unsupported runner capabilities: ' + ', '.join(missing)
                          + '. Review a documented alternative or extend and test the runner.')
    if config['resource_limits']['network'] != 'none':
        issues.append('This test requires runtime networking; the catalog executor runs offline.')
    if not (directory / 'Dockerfile').is_file():
        issues.append('Supply the Dockerfile for the execution environment.')
    return dict(passed=not issues, required=required, issues=issues)


def diagnose(result: dict, audit: dict, directory: Path) -> dict | None:
    execution = result['execution']
    def finding(route, evidence, action):
        return dict(route=route, evidence=evidence, action=action)
    if execution['build_exit_code'] != 0:
        return finding('environment', 'Image build did not complete.', 'Inspect the first failing build command in build.log.')
    if execution['timed_out']:
        return finding('timeout', 'Execution exceeded the approved time limit.', 'Check the last completed step and test size before changing the time budget.')
    if execution['run_exit_code'] != 0:
        path = directory / 'stderr.log'
        lines = path.read_text(encoding='utf-8', errors='replace').splitlines() if path.is_file() else []
        for line in reversed(lines):
            if 'no such file or directory' in line.lower() or ('cannot open' in line.lower() and 'no such file' in line.lower()):
                return finding('missing_path', line[-400:], 'Check the plan path, supplied files and preceding step outputs.')
        return finding('runtime', f"Process exit code {execution['run_exit_code']}.", 'Inspect stderr and the failing command before choosing a repair.')
    failed = [c['check'] for c in audit.get('checks', []) if not c['passed']]
    if failed or not audit['artifact_checks_passed']:
        return finding('output', ', '.join(failed) or 'Output audit incomplete.', 'Compare the generated files with the expected output and check the producing step.')
    if result['outcome'] not in ('success', 'success_with_modifications'):
        return finding('undetermined', result['outcome'], 'Inspect the runner decision and logs to locate the incomplete check.')
    return None
