"""Save measured integration results; never substitute unit tests for real trials."""
import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from runtime_tests.workflow import interactive as m


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists():
        parser.error('Preserve prior audits; select a new output')
    modules=['runtime_tests.workflow.test_interactive','runtime_tests.workflow.test_proposal','runtime_tests.workflow.test_workflow',
             'runtime_tests.analyzer.test_response_contract','runtime_tests.analyzer.test_validate_pi_draft',
             'runtime_tests.analyzer.test_profile_pi_events','runtime_tests.analyzer.test_targeted_repair']
    tests=subprocess.run([sys.executable,'-m','unittest',*modules],capture_output=True,text=True,cwd=m.ROOT)
    api={}
    for name,req in [
        ('read_tasks',Request('http://127.0.0.1:8765/api/interactive')),
        ('missing_token',Request('http://127.0.0.1:8765/api/interactive/prepare',data=b'{}',headers={'Content-Type':'application/json'})),
        ('foreign_origin',Request('http://127.0.0.1:8765/api/interactive/prepare',data=b'{}',headers={'Origin':'https://foreign.invalid','Content-Type':'application/json'}))]:
        try:
            with urlopen(req,timeout=10) as response: api[name]=response.status
        except HTTPError as error: api[name]=error.code
    trials=[]
    for task in m.tasks():
        item={k:task.get(k) for k in ('task_id','candidate','state','error','approval','result_path')}
        analysis=task.get('analysis') or {}
        if analysis:
            item['pi']=dict(initial_seconds=analysis.get('elapsed_seconds'),correction_seconds=analysis.get('correction',{}).get('elapsed_seconds'),validation=analysis['validation'],model=analysis['model'])
            item['analysis_reused_from']=task.get('analysis_reused_from')
        if task.get('proposal'):
            item['runtime_proposal']={k:task['proposal'].get(k) for k in ('elapsed_seconds','validation','draft')}
        result=task.get('result')
        if result:
            item['measured_result']={k:result[k] for k in ('run_id','outcome','execution','outputs','decision')}
            with urlopen(f"http://127.0.0.1:8765/api/interactive/{task['task_id']}/download",timeout=10) as response:
                item['report_download_status']=response.status
            item['artifact_checks']={out['name']:m.artifact(task['task_id'],out['name']).stat().st_size for out in result['outputs']}
        trials.append(item)
    record=dict(recorded_at_utc=datetime.now(timezone.utc).isoformat(),unit_tests=dict(return_code=tests.returncode,stdout=tests.stdout,stderr=tests.stderr,scope='Synthetic/mocked gates, not real model accuracy'),http_checks=api,real_trials=trials,
                limitations=['Local onboarded Make/C/C++ candidates only','Pi proposes runtime argv, outputs and inputs; explicit review is required','No URL cloning/PDF ingestion','Environment chosen by deterministic application policy','Nonempty output checks only; no paper reproduction or review decision','Codex-assisted approvals are not independent student reviews'])
    m.write(args.output,record)
    print(json.dumps(record,ensure_ascii=False,indent=2))
    return tests.returncode


if __name__=='__main__': sys.exit(main())
