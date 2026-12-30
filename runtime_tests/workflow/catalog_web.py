"""Local seven-candidate web controller using the tested catalog and Runner."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import re
import subprocess
import threading
import time
import uuid
from urllib.request import urlopen

from runtime_tests.workflow import interactive as core
from runtime_tests.workflow import catalog_proposal as catalog
from runtime_tests.workflow import trial_catalog as trial
from runtime_tests.workflow.audit_catalog_outputs import audit
from runtime_tests.workflow.executor_checks import check_capabilities, diagnose
from runtime_tests.workflow import cnn_environment
from runtime_tests.runner.run_verification import find_docker

ROOT=catalog.ROOT
STORE=ROOT/'runtime_tests/workflow/web_tasks'
LOCK=threading.RLock()
LABELS=('LIBLINEAR','Barnes-Hut t-SNE','GloVe','fastText','DeepWalk','node2vec','CNN_sentence','GloVe (fault sample)')
DESCRIPTIONS=('Linear classification','High-dimensional data → 2D coordinates','Word vectors · four stages',
              'Text classification','Graph embeddings · random walks','Graph embeddings · biased walks',
              'Sentence classification · small training run','Intentional source change · shuffle fails')
FOLLOWUP=ROOT/'runtime_tests/workflow/interactive_tasks/catalog-followup-2026-11-04'
SAVED_ROOT=ROOT/'runtime_tests/workflow/interactive_tasks/seven-catalog-2026-10-22'
_health_cache={}


def folder(task_id):
    if not isinstance(task_id,str) or not re.fullmatch(r'PCV-WEB-[A-F0-9]{8}',task_id):
        raise ValueError('Invalid task ID')
    path=STORE/task_id
    if path.is_symlink(): raise ValueError('Task directory cannot be a symlink')
    return path


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def load(task_id):
    with LOCK: return read(folder(task_id)/'task.json')


def save(task):
    with LOCK:
        path=folder(task['task_id'])/'task.json'
        path.parent.mkdir(parents=True,exist_ok=True)
        temporary=path.with_suffix('.tmp')
        temporary.write_text(json.dumps(task,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        temporary.replace(path)
    return task


def update(task_id,**changes):
    with LOCK:
        task=load(task_id)
        if 'state' in changes:
            task['history'].append(dict(state=changes['state'],at=core.now()))
        task.update(changes,updated_at=core.now())
        return save(task)


def source_directory(index):
    if index==8: index=3
    if index in (2,5): return FOLLOWUP/'pi-v2'/f'PCV-{index:02}'
    if index==7: return FOLLOWUP/'cnn-reviewed-template'
    return SAVED_ROOT/f'PCV-{index:02}'


def source_files(index,directory,item):
    template=(ROOT/item['config']['dockerfile']).read_text(encoding='utf-8')
    changes=[]
    if index==7:
        template=cnn_environment.adapt_dockerfile(template)
        changes=cnn_environment.changes()
    if index==2:
        template+='\nRUN python -c "import numpy as np; np.savetxt(\'synthetic.tsv\',np.arange(120,dtype=float).reshape(30,4),delimiter=\'\\t\')"\n'
    (directory/'Dockerfile').write_text(template,encoding='utf-8')
    if changes: core.write(directory/'environment-modifications.json',changes)


def health():
    # Polling does not repeatedly probe Docker or SSH on every page update.
    if _health_cache and time.monotonic()-_health_cache['at']<15:
        return dict(_health_cache['value'],busy=core.WORKER.locked())
    value=dict(docker=dict(ready=False),model=dict(ready=False),busy=core.WORKER.locked())
    try:
        process=subprocess.run([str(find_docker()),'info','--format','{{.ServerVersion}}'],
                               capture_output=True,text=True,timeout=3)
        value['docker']=dict(ready=process.returncode==0,version=process.stdout.strip(),
                             message=process.stderr.strip() if process.returncode else 'Docker Engine is ready')
    except (OSError,subprocess.TimeoutExpired) as error:
        value['docker']['message']=str(error)
    try:
        with urlopen('http://127.0.0.1:11435/api/tags',timeout=3) as response:
            names=[entry['name'] for entry in json.load(response)['models']]
        ready=any(name.split(':')[0]=='pcv-kxsun-qwen36-27b-8k' for name in names)
        value['model']=dict(ready=ready,models=names,message='School model is connected' if ready else 'Project model alias was not found')
    except (OSError,ValueError) as error:
        value['model']['message']='Connect the school SSH tunnel on local port 11435. '+str(error)
    _health_cache.update(at=time.monotonic(),value=value)
    return dict(value,busy=core.WORKER.locked())


def library():
    entries=[]
    for index,name in enumerate(catalog.NAMES,1):
        item=catalog.profile(index)
        source=source_directory(index)
        candidates=sorted((source/'runs').glob('*/result.json'))
        latest=read(candidates[-1]) if candidates and index!=8 else None
        if latest and (latest['execution']['run_seconds']>latest['resource_limits']['timeout_seconds']):
            latest=None
        entries.append(dict(index=index,candidate=name,label=LABELS[index-1],description=DESCRIPTIONS[index-1],
            repository_url=item['config']['repository_url'],revision=item['config']['revision'],
            has_saved_plan=(source/'pi-proposal.json').is_file(),
            latest=dict(outcome=latest['outcome'],run_exit_code=latest['execution']['run_exit_code'],tested_at=latest['tested_at'],seconds=latest['execution']['run_seconds']) if latest else None))
    return entries


def summary(task):
    return {key:task.get(key) for key in ('task_id','candidate','label','mode','state','created_at','updated_at','error','result_outcome')}


def tasks():
    with LOCK:
        return sorted([summary(read(path)) for path in STORE.glob('*/task.json')],key=lambda task:task['created_at'],reverse=True)


def start(candidate,mode='fresh',source_task_id=None):
    if candidate not in catalog.NAMES: raise ValueError('Choose a registered repository')
    if mode not in ('fresh','saved','glove_fault'): raise ValueError('Unknown plan mode')
    if mode=='glove_fault' and candidate!='GloVe':
        raise ValueError('The missing-file demo is available only for GloVe')
    if source_task_id is not None:
        source=load(source_task_id)
        if mode not in ('saved','glove_fault') or source['mode']=='glove_fault' and mode!='glove_fault' or source['candidate']!=candidate:
            raise ValueError('Choose a saved plan for the same repository')
        if not read(folder(source_task_id)/'trial/pi-proposal.json').get('validation',{}).get('passed'):
            raise ValueError('The source plan has not passed checks')
    if mode=='fresh' and not health()['model']['ready']:
        raise ValueError('School model is not connected. Open the SSH tunnel, or load a saved plan.')
    if not core.WORKER.acquire(blocking=False): raise ValueError('Another analysis or run is active. Wait for it to finish.')
    try:
        task_id='PCV-WEB-'+uuid.uuid4().hex[:8].upper()
        index=catalog.NAMES.index(candidate)+1
        now=core.now()
        task=dict(task_id=task_id,index=index,candidate=candidate,label=LABELS[index-1],mode=mode,state='proposing',
                  created_at=now,updated_at=now,history=[dict(state='proposing',at=now)],approval=None,error=None,
                  source_task_id=source_task_id)
        save(task)
        threading.Thread(target=generate_worker,args=(task_id,),daemon=True).start()
        return summary(task)
    except Exception:
        core.WORKER.release()
        raise


def generate_worker(task_id):
    try:
        task=load(task_id)
        directory=folder(task_id)/'trial'
        index=task['index']
        if task['mode']=='fresh':
            trial.prepare(index,directory)
        else:
            item=catalog.profile(index)
            if core.fingerprint(item['repo'])['revision']!=item['config']['revision']:
                raise ValueError('Repository revision differs from the registered version')
            directory.mkdir()
            source=(folder(task['source_task_id'])/'trial' if task.get('source_task_id') else source_directory(index))/'pi-proposal.json'
            record=copy.deepcopy(read(source))
            snapshot=core.fingerprint(item['repo'])
            pack,public=catalog.collect(item)
            errors=catalog.validate(item,pack,record['draft'])
            if errors: raise ValueError('Saved plan needs revision: '+'; '.join(errors))
            record['saved_plan_source']=str(source)
            record['saved_plan_sha256']=core.digest(source.read_bytes())
            record['new_model_calls']=0
            source_files(index,directory,item)
            if task['mode']=='glove_fault':
                if record['draft']['steps'][1]['stdout']!='/evidence/cooccurrence.bin':
                    raise ValueError('The demo requires the registered cooccurrence.bin path')
                script = (
                    "RUN mv build/cooccur build/cooccur.original && "
                    "printf '%s\\n' '#!/bin/sh' "
                    "'./build/cooccur.original \"$@\" || exit $?' "
                    "'test -s /evidence/cooccurrence.bin && rm /evidence/cooccurrence.bin && "
                    "echo DEMO: removed cooccurrence.bin >&2' > build/cooccur && chmod +x build/cooccur"
                )
                with (directory/'Dockerfile').open('a',encoding='utf-8') as dockerfile:
                    dockerfile.write('\n'+script+'\n')
                change=dict(kind='test_scope',description='Intentional fault: after step 2 writes cooccurrence.bin, the demo removes it so step 3 cannot read it.')
                core.write(directory/'environment-modifications.json',[change])
                record['demo_fault']=change
            core.write(directory/'pi-proposal.json',record)
            core.write(directory/'proposal-evidence.json',dict(evidence=public,mode='saved',new_model_calls=0))
            core.write(directory/'source-snapshot.json',snapshot)
            core.write(directory/'review-request.json',dict(source_snapshot=snapshot,manifest=trial.manifest(directory,item,record),approval=None))
        record=read(directory/'pi-proposal.json')
        if not record['validation']['passed']:
            update(task_id,state='needs_revision',error='; '.join(record['validation']['errors']))
            return
        core.write(directory/'pi-proposal.generated.json',record)
        prepare_review(task_id)
    except Exception as error:
        update(task_id,state='needs_revision',error=str(error))
    finally:
        core.WORKER.release()


def prepare_review(task_id):
    task=load(task_id)
    directory=folder(task_id)/'trial'
    item=catalog.profile(task['index'])
    record=read(directory/'pi-proposal.json')
    review=read(directory/'review-request.json')
    if core.fingerprint(item['repo'])!=review['source_snapshot']:
        raise ValueError('Repository changed; create a new task before review')
    capability=check_capabilities(item['config'],directory)
    if not capability['passed']:
        return update(task_id,state='needs_revision',capability_check=capability,plan_hash=None,
                      approval=None,error=' '.join(capability['issues']))
    manifest=trial.manifest(directory,item,record)
    review['manifest']=manifest
    review['approval']=None
    core.write(directory/'review-request.json',review)
    plan_hash=core.digest(json.dumps(dict(manifest=manifest,source_snapshot=review['source_snapshot']),sort_keys=True).encode())
    return update(task_id,state='awaiting_review',capability_check=capability,plan_hash=plan_hash,approval=None,error=None)


def edit(task_id,draft,reason):
    with LOCK:
        task=load(task_id)
        if task['state'] not in ('awaiting_review','needs_revision'): raise ValueError('Only a plan awaiting review or revision can be edited')
        if task['mode']=='glove_fault': raise ValueError('The fault demo uses a fixed plan')
        if not isinstance(reason,str) or not reason.strip(): raise ValueError('Explain the plan change')
        item=catalog.profile(task['index'])
        pack,public=catalog.collect(item)
        errors=catalog.validate(item,pack,draft)
        if errors: raise ValueError('; '.join(errors))
        directory=folder(task_id)/'trial'
        record=read(directory/'pi-proposal.json')
        before=core.digest((directory/'pi-proposal.json').read_bytes())
    decision=None
    if task['mode']=='fresh':
        decision=catalog.review_plan(item,public,draft,directory,core.write)
        if not decision['passed']:
            raise ValueError('; '.join(decision['errors']))
    with LOCK:
        current=load(task_id)
        if current['state']!=task['state'] or current.get('updated_at')!=task.get('updated_at') or before!=core.digest((directory/'pi-proposal.json').read_bytes()):
            raise ValueError('Task changed during review. Reload the current plan.')
        if decision is not None:
            record['agent_review']=decision
        else:
            record.pop('agent_review',None)
        record.update(draft=draft,validation=dict(passed=True,errors=[]),review_edit=dict(reason=reason.strip(),at=core.now()))
        core.write(directory/'pi-proposal.json',record)
        return prepare_review(task_id)


def decide(task_id,plan_hash,reviewer,note,approve):
    with LOCK:
        task=load(task_id)
        if task['state']!='awaiting_review' or task.get('plan_hash')!=plan_hash:
            raise ValueError('Review the current plan before deciding')
        if not isinstance(approve,bool): raise ValueError('Approval must be a boolean')
        if not isinstance(reviewer,str) or not reviewer.strip() or not isinstance(note,str) or not note.strip():
            raise ValueError('Reviewer and decision note are required')
        if not approve:
            return update(task_id,state='needs_revision',approval=None,error=note.strip())
        directory=folder(task_id)/'trial'
        item=catalog.profile(task['index'])
        record=read(directory/'pi-proposal.json')
        review=read(directory/'review-request.json')
        capability=check_capabilities(item['config'],directory)
        if not capability['passed']:
            return update(task_id,state='needs_revision',capability_check=capability,plan_hash=None,
                          approval=None,error=' '.join(capability['issues']))
        current=trial.manifest(directory,item,record)
        digest=core.digest(json.dumps(dict(manifest=current,source_snapshot=review['source_snapshot']),sort_keys=True).encode())
        if digest!=plan_hash or current!=review['manifest']:
            raise ValueError('Plan files changed after review; reload the task')
        if core.fingerprint(item['repo'])!=review['source_snapshot']:
            raise ValueError('Repository changed after review')
        if not health()['docker']['ready']: raise ValueError('Start Docker Desktop before running')
        if not core.WORKER.acquire(blocking=False): raise ValueError('Another analysis or run is active')
        approval=dict(approved=True,reviewer=reviewer.strip(),reason=note.strip(),manifest=current,approved_at=core.now())
        try:
            core.write(directory/'approval.json',approval)
            task=update(task_id,state='building',approval=approval,error=None)
            threading.Thread(target=execute_worker,args=(task_id,),daemon=True).start()
            return task
        except Exception:
            core.WORKER.release()
            raise


def execute_worker(task_id):
    try:
        task=load(task_id)
        directory=folder(task_id)/'trial'
        measured=trial.execute(task['index'],directory)
        result_path=Path(measured['result'])
        expected=(directory/'runs').resolve()
        if expected not in result_path.resolve().parents:
            message='Runner result escaped the task folder'
            update(task_id,state='blocked',error=message,diagnosis=dict(route='runner',evidence=message,
                   action='Inspect the runner result path and test task isolation before retrying.'))
            return
        result=read(result_path)
        checked=audit(directory,3 if task['index']==8 else task['index'])
        core.write(directory/'output-audit.json',checked)
        update(task_id,state='completed',result_outcome=result['outcome'],result=result,result_path=str(result_path),
               diagnosis=diagnose(result,checked,result_path.parent),output_audit=checked,verification_passed=result['outcome'] in ('success','success_with_modifications') and checked['artifact_checks_passed'])
    except Exception as error:
        update(task_id,state='blocked',error=str(error),diagnosis=dict(route='execution_workflow',evidence=str(error),
               action='Inspect the runner process log and the execution or audit exception before retrying.'))
    finally:
        core.WORKER.release()


def view(task_id):
    task=load(task_id)
    directory=folder(task_id)/'trial'
    result=dict(task)
    try:
        if (directory/'pi-proposal.json').exists():
            record=read(directory/'pi-proposal.json')
            result['proposal']=record
            if record.get('draft'):
                result['draft']=record['draft']
                result['command']=catalog.compile_steps(record['draft']) if record.get('validation',{}).get('passed') else None
    except json.JSONDecodeError:
        pass  # A model-attempt record is being written; the next poll reads it.
    if (directory/'Dockerfile').exists(): result['dockerfile']=(directory/'Dockerfile').read_text(encoding='utf-8')
    item=catalog.profile(task['index'])
    result['limits']=item['config']['resource_limits']
    result['revision']=item['config']['revision']
    result['repository_url']=item['config']['repository_url']
    # Historical test parameters can differ from the current Pi command arguments.
    result['modifications']=[entry for entry in item['config']['modifications'] if entry['kind']!='test_scope' or task['index']==8]
    if task['index']==7:
        result['modifications'].append(dict(kind='test_scope',description='The reviewed environment runs one fold and one epoch.'))
    changes=directory/'environment-modifications.json'
    if changes.exists():
        for change in read(changes):
            if change not in result['modifications']: result['modifications'].append(change)
    if task['state']=='building' and list((directory/'runs').glob('*/stdout.log')): result['state']='running'
    return result


def logs(task_id):
    directory=folder(task_id)/'trial'
    paths=list(directory.glob('runs/*/*.log'))+list(directory.glob('runner-process.log'))
    return {path.relative_to(directory).as_posix():path.read_text(encoding='utf-8',errors='replace')[-24000:] for path in paths}


def artifact(task_id,name):
    task=load(task_id)
    if task['state']!='completed': raise ValueError('No completed output is available')
    entry=next((item for item in task['result']['outputs'] if item['name']==name),None)
    if not entry: raise ValueError('Choose a recorded output file')
    directory=Path(task['result_path']).parent/'artifacts'
    path=(directory/name).resolve(strict=True)
    if directory.resolve() not in path.parents or path.is_symlink(): raise ValueError('Output path escaped the evidence folder')
    if core.digest(path.read_bytes())!=entry['sha256']: raise ValueError('Output changed after verification')
    return path


def markdown(task_id):
    task=view(task_id)
    if task['state']!='completed': raise ValueError('The run has not finished')
    result=task['result']
    lines=['# '+task['label']+' — Code verification', '',
           'Task: '+task_id,'Plan source: '+({'saved':'Saved Pi plan (no new model call)','glove_fault':'GloVe missing-file demo (saved plan)'}.get(task['mode'],'New Pi plan')),
           'Outcome: '+result['outcome'],'Output checks: '+('passed' if task['verification_passed'] else 'not passed'),
           '','## Approved command','```sh',task['command'],'```','',
           'Reviewer: '+task['approval']['reviewer'],'Review note: '+task['approval']['reason'],'',
           '## Measured execution',json.dumps(result['execution'],indent=2),'','## Output files']
    lines += [f"- {item['name']}: {item['size_bytes']} bytes; SHA-256 {item['sha256']}" for item in result['outputs']]
    lines += ['','## Checks']+[f"- {'PASS' if item['passed'] else 'FAIL'}: {item['check']} — {item['detail']}" for item in task['output_audit']['checks']]
    if task.get('diagnosis'):
        diagnosis=task['diagnosis']
        lines += ['', '## Failure follow-up', diagnosis['evidence'], diagnosis['action']]
    lines += ['','## Changes']+[f"- {item['kind']}: {item['description']}" for item in result['modifications']]
    return '\n'.join(lines)+'\n'
