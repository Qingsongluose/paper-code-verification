"""Generate seven fresh Pi proposals, then execute only separately reviewed plans."""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from runtime_tests.workflow import catalog_proposal as catalog
from runtime_tests.workflow import interactive as workflow
from runtime_tests.workflow import cnn_environment
from runtime_tests.workflow.executor_checks import check_capabilities


def manifest(directory,item,record):
    files=['pi-proposal.json','proposal-evidence.json','Dockerfile']
    if (directory/'environment-modifications.json').exists(): files.append('environment-modifications.json')
    return {name:workflow.digest((directory/name).read_bytes()) for name in files}


def prepare(index,directory):
    item=catalog.profile(index); repo=item['repo']
    revision=subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'],text=True).strip()
    if revision!=item['config']['revision']: raise ValueError('Revision differs from baseline')
    snapshot=workflow.fingerprint(repo)
    directory.mkdir(parents=True,exist_ok=False)
    workflow.write(directory/'source-snapshot.json',snapshot)
    dockerfile=(catalog.ROOT/item['config']['dockerfile']).read_text()
    modifications=[]
    if index==7:
        dockerfile=cnn_environment.adapt_dockerfile(dockerfile)
        workflow.write(directory/'environment-modifications.json',cnn_environment.changes())
    if index==2:
        dockerfile+='\nRUN python -c "import numpy as np; np.savetxt(\'synthetic.tsv\',np.arange(120,dtype=float).reshape(30,4),delimiter=\'\\t\')"\n'
    (directory/'Dockerfile').write_text(dockerfile,encoding='utf-8')
    record=catalog.generate(item,directory)
    if workflow.fingerprint(repo)!=snapshot: raise ValueError('Source changed during generation')
    workflow.write(directory/'review-request.json',dict(candidate=item['name'],validation=record['validation'],
        source_snapshot=snapshot,manifest=manifest(directory,item,record),environment_from_baseline=True,
        docker_command=catalog.compile_steps(record['draft']) if record['validation']['passed'] else None,
        approval=None))
    return dict(candidate=item['name'],attempts=record['attempt_count'],seconds=record['elapsed_seconds'],
                stop_reason=record['stop_reason'],validation=record['validation'])


def execute(index,directory):
    item=catalog.profile(index)
    capability=check_capabilities(item['config'],directory)
    if not capability['passed']:
        raise ValueError(' '.join(capability['issues']))
    record=json.loads((directory/'pi-proposal.json').read_text(encoding='utf-8'))
    approval=json.loads((directory/'approval.json').read_text(encoding='utf-8'))
    review=json.loads((directory/'review-request.json').read_text(encoding='utf-8'))
    if approval.get('approved') is not True or not approval.get('reviewer') or not approval.get('reason'): raise ValueError('Explicit review record required')
    if approval.get('manifest')!=manifest(directory,item,record) or review['manifest']!=approval['manifest']: raise ValueError('Reviewed files changed')
    if workflow.fingerprint(item['repo'])!=review['source_snapshot']: raise ValueError('Source changed since review')
    pack,_=catalog.collect(item)
    errors=catalog.validate(item,pack,record['draft'])
    if not record['validation']['passed'] or errors: raise ValueError('Proposal checks failed: '+repr(errors))
    config=dict(item['config'],repository_path=str(item['repo']),dockerfile=str(directory/'Dockerfile'),
        image='capstone-pi-catalog-'+item['name'].lower()+':trial-'+approval['manifest']['Dockerfile'][:12],build_timeout_seconds=600,
        container_command=catalog.compile_steps(record['draft']),
        stdout_checks=[f"PCV_STEP_{len(record['draft']['steps'])}_COMPLETE"],
        required_artifacts=[dict(name=name,observation='Pi-proposed smoke-test output') for name in record['draft']['expected_outputs']])
    config['modifications']=[entry for entry in item['config']['modifications'] if entry['kind']!='test_scope' or index==8]
    if index==4 and (directory/'Dockerfile').read_bytes().splitlines()!=(catalog.ROOT/item['config']['dockerfile']).read_bytes().splitlines():
        raise ValueError('Original-source verification requires an unpatched fastText build. Create a new task.')
    config['modifications'].append(record['demo_fault'])
    if index==4:
        template=(catalog.ROOT/item['config']['dockerfile']).read_text()
        expected,changes=add_initialization_fix(template,item['repo'])
        if (directory/'Dockerfile').read_text(encoding='utf-8')!=expected:
            raise ValueError('fastText environment differs from the current reviewed source-fix template; prepare a new task')
        config['modifications']+=changes
    config['modifications'].append(dict(kind='test_scope',description='Pi-generated bounded steps: '+json.dumps(record['draft']['steps'])))
    if index==7:
        template=(catalog.ROOT/item['config']['dockerfile']).read_text()
        if (directory/'Dockerfile').read_text(encoding='utf-8')!=cnn_environment.adapt_dockerfile(template):
            raise ValueError('CNN environment changed; prepare and approve a new task')
        config['modifications'].append(dict(kind='test_scope',description='Existing Dockerfile reduces training to one fold and one epoch.'))
        config['stdout_checks']+=['epoch: 1,','cv: 0, perf:']
    workflow.write(directory/'runner-config.json',config)
    with (directory/'runner-process.log').open('w',encoding='utf-8') as log:
        process=subprocess.run([sys.executable,'-m','runtime_tests.runner.run_verification','--config',str(directory/'runner-config.json'),
            '--output-root',str(directory/'runs'),'--no-index'],cwd=catalog.ROOT,stdout=log,stderr=subprocess.STDOUT)
    results=list((directory/'runs').glob('*/result.json'))
    if not results: raise ValueError('Runner produced no result; inspect runner-process.log')
    result=json.loads(results[-1].read_text(encoding='utf-8'))
    return dict(candidate=item['name'],runner_exit_code=process.returncode,outcome=result['outcome'],
                result=str(results[-1]),execution=result['execution'])


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--indices',default='1,2,3,4,5,6,7')
    parser.add_argument('--execute-reviewed',action='store_true')
    args=parser.parse_args(); root=args.output.resolve(); root.mkdir(parents=True,exist_ok=True)
    summary_path=root/('execution-summary.json' if args.execute_reviewed else 'generation-summary.json')
    summaries=json.loads(summary_path.read_text(encoding='utf-8')) if summary_path.exists() else []
    for index in map(int,args.indices.split(',')):
        if not 1<=index<=7: raise ValueError('index must be 1..7')
        directory=root/f'PCV-{index:02}'
        print('START',index,flush=True)
        try: summary=execute(index,directory) if args.execute_reviewed else prepare(index,directory)
        except Exception as error: summary=dict(index=index,error=str(error))
        summaries=[old for old in summaries if old.get('candidate')!=catalog.NAMES[index-1] and old.get('index')!=index]
        summaries.append(summary)
        workflow.write(summary_path,summaries)
        print(json.dumps(summary,ensure_ascii=False),flush=True)


if __name__=='__main__': main()
