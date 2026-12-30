"""Controlled invalid first response followed by real Pi correction; no Docker."""
import json
import subprocess
from pathlib import Path
from unittest.mock import patch
from runtime_tests.workflow import interactive, proposal


def main():
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',required=True)
    args=parser.parse_args()
    output=Path(args.output).resolve()
    output.mkdir(parents=True,exist_ok=False)
    source=interactive.load('PCV-UI-EA46180C')
    repo=Path(source['repository'])
    if interactive.fingerprint(repo)!=source['source_snapshot']:
        raise ValueError('Source repository changed since saved analysis')
    plan=interactive.make_plan(repo,source['analysis'])
    saved=json.loads((interactive.folder(source['task_id'])/'pi-proposal.json').read_text(encoding='utf-8'))
    draft=dict(saved['draft'])
    draft['expected_outputs']=['deliberately_wrong.model']
    real_run=subprocess.run
    calls=0
    def controlled_call(*pos,**kw):
        nonlocal calls
        calls+=1
        if calls==1:
            return subprocess.CompletedProcess(pos[0],0,json.dumps(draft),'')
        return real_run(*pos,**kw)
    interactive.write(output/'trial-context.json',dict(
        kind='controlled_fault_then_live_model',source_task=source['task_id'],
        injected_error='Expected filename deliberately differs from runtime output',
        first_response_synthetic=True,docker_execution=False))
    with patch.object(proposal.subprocess,'run',side_effect=controlled_call):
        result=proposal.generate(repo,output,plan,interactive.validate_runtime,interactive.write)
    print(json.dumps({k:result[k] for k in ('attempt_count','stop_reason','elapsed_seconds','validation')},ensure_ascii=False))


if __name__=='__main__': main()
