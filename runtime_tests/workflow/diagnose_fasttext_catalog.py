"""Controlled parameter trials after the original Pi plan failed with NaN."""
import copy
import json
import subprocess
import sys
from pathlib import Path
from runtime_tests.workflow import interactive as w
from runtime_tests.workflow.catalog_proposal import compile_steps, ROOT


def main():
    source=ROOT/'runtime_tests/workflow/interactive_tasks/seven-catalog-2026-10-22/PCV-04'
    root=source/'parameter-diagnostics'; root.mkdir(exist_ok=False)
    original=json.loads((source/'pi-proposal.json').read_text(encoding='utf-8'))['draft']
    baseline=json.loads((source/'runner-config.json').read_text(encoding='utf-8'))
    records=[]
    for dim,epoch in ((2,1),(10,1),(2,3),(10,3),(20,25)):
        directory=root/f'dim-{dim}-epoch-{epoch}'; directory.mkdir()
        draft=copy.deepcopy(original); argv=draft['steps'][0]['argv']
        argv[argv.index('-dim')+1]=str(dim); argv[argv.index('-epoch')+1]=str(epoch)
        config=dict(baseline,container_command=compile_steps(draft),
                    modifications=[dict(kind='test_scope',description=f'Codex diagnostic override, not Pi plan: dimension={dim}, epoch={epoch}; all other arguments and image unchanged.')])
        w.write(directory/'config.json',config)
        with (directory/'process.log').open('w') as log:
            subprocess.run([sys.executable,'-m','runtime_tests.runner.run_verification','--config',str(directory/'config.json'),'--skip-build',
                            '--no-index','--output-root',str(directory/'runs')],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
        results=list((directory/'runs').glob('*/result.json'))
        result=json.loads(results[0].read_text(encoding='utf-8'))
        record=dict(dim=dim,epoch=epoch,outcome=result['outcome'],execution=result['execution'],result=str(results[0]))
        records.append(record); w.write(root/'summary.json',records); print(json.dumps(record),flush=True)


if __name__=='__main__': main()
