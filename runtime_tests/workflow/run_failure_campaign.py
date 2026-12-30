"""Real Docker fault trials through the existing HTTP controller, in a separate store.

Run from workflow: python -m runtime_tests.workflow.run_failure_campaign
Only this process injects fixtures. Production endpoints and repositories are unchanged.
"""
import copy
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from runtime_tests.ui import server
from runtime_tests.workflow import catalog_web as web
from runtime_tests.runner.run_verification import find_docker

ROOT = web.ROOT
RUN_SECONDS = 10  # Same small-input budget for every case; timeout fixture sleeps longer.
SLEEP_SECONDS = 30
POLL_SECONDS = 0.25
WAIT_SECONDS = 660  # Existing build deadline (600) + execution (10) + cleanup/poll margin.
BASE = 'http://127.0.0.1:8765'
CASES = [
    ('control', 'none', 'Test completed'),
    ('build_failure', 'build_failure', 'Environment build failed'),
    ('run_failure', 'run_failure', 'Program stopped'),
    ('timeout', 'timeout', 'Time limit reached'),
    ('missing_output', 'missing_artifact', 'Expected output missing'),
    ('invalid_output', 'invalid_artifact', 'Output check failed'),
    ('invalid_plan', 'plan_rejected', None),
]


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def request(path, body=None):
    headers = {'Origin': BASE, 'Content-Type': 'application/json', 'X-Review-Token': server.SESSION_TOKEN}
    req = Request(BASE + path, headers=headers, data=json.dumps(body).encode() if body is not None else None)
    try:
        with urlopen(req, timeout=15) as response:
            content = response.read()
            return response.status, json.loads(content) if 'application/json' in response.headers.get('Content-Type', '') else content.decode()
    except HTTPError as error:
        return error.code, json.load(error)


def wait(task_id):
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        code, task = request('/api/catalog/' + task_id)
        if code != 200:
            raise RuntimeError(task)
        if task['state'] not in ('proposing', 'building', 'running'):
            return task
        time.sleep(POLL_SECONDS)
    raise TimeoutError('Campaign wait deadline reached: ' + task_id)


def classify(task):
    if task['state'] != 'completed':
        return 'not_executed'
    result = task['result']; execution = result['execution']
    if execution['build_exit_code'] != 0: return 'build_failure'
    if execution['timed_out']: return 'timeout'
    if execution['run_exit_code'] != 0: return 'run_failure'
    found = {output['name'] for output in result['outputs']}
    if set(task['draft']['expected_outputs']) - found: return 'missing_artifact'
    if not task['output_audit']['artifact_checks_passed']: return 'invalid_artifact'
    return 'none' if task['verification_passed'] else 'other_failure'


def fixture(template, case):
    if case == 'build_failure':
        return template + '\nRUN echo PCV_INJECTED_BUILD_FAILURE >&2 && false\n'
    bodies = {
        'run_failure': 'echo PCV_INJECTED_RUN_FAILURE >&2\nexit 7',
        'timeout': f'./train.original "$@" || exit $?\necho PCV_BEFORE_SLEEP\nsleep {SLEEP_SECONDS}',
        'missing_output': 'echo PCV_INTENTIONAL_NO_MODEL\nexit 0',
        'invalid_output': 'printf "BROKEN_MODEL\\n" > "$2"\nexit 0',
    }
    if case not in bodies: return template
    # argv is fixed to ./train heart_scale /evidence/liblinear.model in the saved plan.
    # Preserve the compiled binary in the image; replace only its test entry point.
    import shlex
    script = '#!/bin/sh\n' + bodies[case] + '\n'
    return template + '\nRUN mv train train.original && printf %b ' + shlex.quote(script).replace('\n', '\\n') + ' > train && chmod +x train\n'


def main():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    output = ROOT / 'runtime_tests/failure_tests' / stamp
    output.mkdir(parents=True)
    web.STORE = output / 'web_tasks'
    original_profile = web.catalog.profile
    def profile(index):
        item = original_profile(index)
        item['config']['resource_limits']['timeout_seconds'] = RUN_SECONDS
        return item
    web.catalog.profile = profile
    class Quiet(server.DashboardHandler):
        def log_message(self, *args): pass
    http = ThreadingHTTPServer(('127.0.0.1', 8765), Quiet)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    original_sources = web.source_files
    rows = []
    print('EVIDENCE ' + str(output), flush=True)
    try:
        for name, expected, title in CASES:
            print('START ' + name, flush=True)
            def sources(index, directory, item, case=name):
                original_sources(index, directory, item)
                path = directory / 'Dockerfile'
                path.write_text(fixture(path.read_text(encoding='utf-8'), case), encoding='utf-8')
                if case not in ('control', 'invalid_plan'):
                    write(directory / 'environment-modifications.json', [dict(kind='test_scope', description='Synthetic fault: ' + case)])
            web.source_files = sources
            code, created = request('/api/catalog/create', dict(candidate='liblinear', mode='saved'))
            if code != 202: raise RuntimeError(created)
            task_id = created['task_id']; task = wait(task_id)
            if task['state'] != 'awaiting_review': raise RuntimeError(task.get('error'))
            row = dict(case=name, task_id=task_id, expected_failure_type=expected, expected_title=title)
            if name == 'invalid_plan':
                bad = copy.deepcopy(task['draft']); bad['steps'][0]['argv'][1] = 'missing-training-file'
                status, error = request(f'/api/catalog/{task_id}/plan', dict(draft=bad, reason='Synthetic missing input path'))
                _, unchanged = request('/api/catalog/' + task_id)
                checks = dict(rejected=status==400, reason_returned=bool(error.get('error')),
                              plan_unchanged=unchanged['plan_hash']==task['plan_hash'],
                              no_run=not list((web.folder(task_id)/'trial/runs').glob('*/result.json')))
                row.update(observed_failure_type='plan_rejected' if status==400 else 'not_rejected', checks=checks, error=error,
                           invalid_draft=bad, passed=all(checks.values()))
            else:
                code, approved = request(f'/api/catalog/{task_id}/decision', dict(plan_hash=task['plan_hash'],
                    reviewer='Automated failure campaign', note='Execute the explicitly prepared '+name+' fixture.', approve=True))
                if code != 202: raise RuntimeError(approved)
                task = wait(task_id)
                if task['state'] != 'completed': raise RuntimeError(task.get('error'))
                observed = classify(task)
                status, downloaded = request(f'/api/catalog/{task_id}/report')
                md_status, markdown = request(f'/api/catalog/{task_id}/report.md')
                _, logs = request(f'/api/catalog/{task_id}/logs')
                container_name = task['result']['run_id'].lower().replace(':','-')
                live = subprocess.run([str(find_docker()), 'ps', '-a', '--filter', 'name=^/'+container_name+'$', '--format', '{{.Names}}'], capture_output=True, text=True)
                checks = dict(classification=observed==expected, verification=task['verification_passed']==(name=='control'),
                              json_download=status==200 and downloaded['result']==task['result'],
                              text_download=md_status==200 and '## Checks' in markdown,
                              logs_available=any(key.endswith('build.log') for key in logs),
                              container_removed=live.returncode==0 and not live.stdout.strip())
                if name=='build_failure':
                    checks['run_not_started']=task['result']['execution']['run_exit_code'] is None
                    checks['injected_failure_reached']=any('PCV_INJECTED_BUILD_FAILURE' in value for value in logs.values())
                if name=='run_failure':
                    checks['exit_7']=task['result']['execution']['run_exit_code']==7
                    checks['injected_failure_reached']=any('PCV_INJECTED_RUN_FAILURE' in value for value in logs.values())
                if name=='timeout':
                    checks['started_before_timeout']=any('PCV_BEFORE_SLEEP' in value for value in logs.values())
                    checks['partial_output_retained']=bool(task['result']['outputs']) and task['result']['outcome']=='partial'
                if name in ('missing_output','invalid_output'): checks['exit_zero']=task['result']['execution']['run_exit_code']==0
                row.update(observed_failure_type=observed, checks=checks, passed=all(checks.values()),
                           execution=task['result']['execution'], runner_outcome=task['result']['outcome'],
                           result_path=task['result_path'], output_audit=task['output_audit'])
                write(output/(name+'-download.json'), downloaded)
                (output/(name+'-download.md')).write_text(markdown, encoding='utf-8')
            rows.append(row)
            write(output/'summary.json', dict(parameters=dict(run_seconds=RUN_SECONDS, sleep_seconds=SLEEP_SECONDS,
                  poll_seconds=POLL_SECONDS, wait_seconds=WAIT_SECONDS), cases=rows))
            print(json.dumps(dict(case=name,passed=row['passed'],observed=row['observed_failure_type'])), flush=True)
            if name == 'control' and not row['passed']:
                raise RuntimeError('Normal control failed; fix the environment before interpreting injected faults')
        web.source_files = original_sources
        # Optional browser verification against this isolated server, before closing it.
        browser_script = ROOT/'runtime_tests/ui/qa_failure_campaign.cjs'
        if browser_script.exists():
            browser = subprocess.run(['node', str(browser_script), str(output)], cwd=ROOT)
            if browser.returncode: raise RuntimeError('Browser checks failed; inspect browser-checks.json')
        print('COMPLETE ' + str(output), flush=True)
        return 0 if all(row['passed'] for row in rows) else 1
    finally:
        web.source_files = original_sources
        web.catalog.profile = original_profile
        http.shutdown(); http.server_close()


if __name__ == '__main__':
    raise SystemExit(main())
