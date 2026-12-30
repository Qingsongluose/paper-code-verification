"""Record follow-up checks and distinguish real runs from pending model trials."""
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.request import urlopen

from runtime_tests.workflow import catalog_proposal as catalog
from runtime_tests.workflow.audit_catalog_outputs import audit
from runtime_tests.workflow.interactive import write


def main():
    root=catalog.ROOT/'runtime_tests/workflow/interactive_tasks/catalog-followup-2026-11-04'
    root.mkdir(exist_ok=True)
    modules=[]
    for package in ('workflow','analyzer'):
        modules += ['runtime_tests.'+package+'.'+path.stem
                    for path in sorted((catalog.ROOT/'runtime_tests'/package).glob('test_*.py'))]
    command=[sys.executable,'-m','unittest']+modules
    process=subprocess.run(command,cwd=catalog.ROOT,capture_output=True,text=True)
    match=re.search(r'Ran (\d+) tests',process.stderr)
    checks=dict(command=command,exit_code=process.returncode,stdout=process.stdout,stderr=process.stderr,
                tests=int(match.group(1)) if match else None,scope='Program tests, not fresh model trials')
    write(root/'program-tests.json',checks)
    node=subprocess.run(['node','--check',str(catalog.ROOT/'runtime_tests/ui/interactive.js')],capture_output=True,text=True)
    write(root/'frontend-syntax.json',dict(exit_code=node.returncode,stdout=node.stdout,stderr=node.stderr))
    directory=root/'cnn-reviewed-template'
    if list((directory/'runs').glob('*/result.json')):
        write(directory/'output-audit.json',audit(directory,7))
    try:
        with urlopen('http://127.0.0.1:11435/api/tags',timeout=3) as response:
            server=dict(connected=True,models=[entry['name'] for entry in json.load(response)['models']])
    except OSError as error:
        server=dict(connected=False,error=str(error))
    generated={}
    generation_path=root/'pi-v2/generation-summary.json'
    if generation_path.exists():
        generated={entry['candidate']:entry for entry in json.loads(generation_path.read_text()) if 'candidate' in entry}
    executed={}
    execution_path=root/'pi-v2/execution-summary.json'
    if execution_path.exists():
        executed={entry['candidate']:entry for entry in json.loads(execution_path.read_text()) if 'candidate' in entry}
    output_audits={}
    for index,name in ((2,'bhtsne'),(5,'deepwalk')):
        candidate_directory=root/'pi-v2'/f'PCV-{index:02}'
        if list((candidate_directory/'runs').glob('*/result.json')):
            checked=audit(candidate_directory,index)
            write(candidate_directory/'output-audit.json',checked)
            output_audits[name]=checked
    status=dict(program_tests=checks['tests'],program_checks_passed=process.returncode==0 and node.returncode==0,
                school_model=server,
                pending_fresh_model_trials=[name for name in ('bhtsne','deepwalk') if not generated.get(name,{}).get('validation',{}).get('passed')],
                generation_trials=generated,execution_trials=executed,
                output_audits=output_audits,
                pending_catalog_execution=[name for name in ('bhtsne','deepwalk') if name not in executed],
                citation_change='Model selects supplied line IDs; Python copies exact source; usage evidence is required.',
                saved_trial_root=str(root))
    cnn_result=root/'cnn-reviewed-template-repeat-result.json'
    if cnn_result.exists(): status['cnn_verified_template']=json.loads(cnn_result.read_text())
    fasttext_result=root/'fasttext-review-integration.json'
    if fasttext_result.exists():
        fasttext=json.loads(fasttext_result.read_text())
        status['fasttext_reviewed_workflow']=dict(task_id=fasttext['task_id'],state=fasttext['state'],
            outcome=fasttext['result']['outcome'],execution=fasttext['result']['execution'])
    write(root/'followup-status.json',status)
    print(json.dumps(status,ensure_ascii=False,indent=2))
    raise SystemExit(0 if status['program_checks_passed'] else 1)


if __name__=='__main__': main()
