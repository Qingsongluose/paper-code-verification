"""Repository-specific paired output mutations and real Docker flow faults."""
import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

from runtime_tests.workflow import catalog_web as web
from runtime_tests.workflow.audit_catalog_outputs import audit
from runtime_tests.runner.run_verification import find_docker

ROOT = web.ROOT


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def bundle(index):
    source = web.source_directory(index)
    proposal = read(source/'pi-proposal.json')
    result_path = sorted((source/'runs').glob('*/result.json'))[-1]
    if index == 4:
        # The successful fixed-environment run has different names/dimensions
        # from the old failed Pi plan. Use its actual Runner command.
        task = web.core.load(read(web.FOLLOWUP/'fasttext-review-integration.json')['task_id'])
        result_path = Path(task['result_path'])
        source = result_path.parent.parent.parent
        config = read(next(source.glob('runner-config-*.json')))
        proposal = dict(draft=dict(steps=[dict(argv=shlex.split(config['container_command']),env={},stdin=None,stdout=None)],
                                   expected_outputs=[x['name'] for x in config['required_artifacts']]),
                        provenance='Actual successful Runner command; not a new Pi generation', source_config=str(next(source.glob('runner-config-*.json'))))
    return source, proposal, result_path


def copy_run(target, proposal, result_path):
    target.mkdir(parents=True)
    write(target/'pi-proposal.json', proposal)
    run = target/'runs'/result_path.parent.name
    shutil.copytree(result_path.parent, run)
    result = read(result_path)
    checks = []
    for entry in result['outputs']:
        source = result_path.parent/'artifacts'/entry['name']
        checks.append(dict(file=str(source),recorded_sha256=entry['sha256'],actual_sha256=digest(source),
                           copied_sha256=digest(run/'artifacts'/entry['name'])))
    if not all(c['recorded_sha256']==c['actual_sha256']==c['copied_sha256'] for c in checks):
        raise ValueError('Saved output differs from its recorded hash')
    write(target/'source-copy.json',dict(source_result=str(result_path),files=checks,
          scope='Replay of saved execution evidence; no new Docker execution'))
    return run


def file_pair(output,index):
    source,proposal,result_path=bundle(index)
    directory=output/f'PCV-{index:02}'
    control=directory/'control'; mutant=directory/'mutant'
    copy_run(control,proposal,result_path)
    run=copy_run(mutant,proposal,result_path)
    before=audit(control,index)
    write(control/'output-audit.json',before)
    if not before['artifact_checks_passed']: raise ValueError(f'PCV-{index:02} control failed')
    name=next(name for name in proposal['draft']['expected_outputs'] if not name.endswith('.bin'))
    path=run/'artifacts'/name
    original=path.read_text(encoding='utf-8'); lines=original.splitlines()
    before_hash=digest(path)
    if index==2:
        removed=lines.pop()
        change=dict(operation='Remove the last coordinate row',before_rows=len(lines)+1,after_rows=len(lines),removed=removed)
        expected='30 rows x 2 finite coordinates'
    else:
        row=lines[1].split()
        if index==4:
            old=row[1];row[1]='nan'
            change=dict(operation='Replace one vector component with NaN',line=2,column=2,before=old,after='nan')
            expected='Vector rows and finite components'
        elif index==5:
            old=row[0];row[0]=lines[2].split()[0]
            change=dict(operation='Replace one node ID with the next node ID',line=2,column=1,before=old,after=row[0])
            expected='Each karate node has one vector'
        else:
            old=row.pop()
            change=dict(operation='Remove one vector component',line=2,before_dimensions=len(row),after_dimensions=len(row)-1,removed=old)
            expected='Vector rows and finite components'
        lines[1]=' '.join(row)
    path.write_text('\n'.join(lines)+'\n',encoding='utf-8')
    after=audit(mutant,index)
    write(mutant/'output-audit.json',after)
    # The copied result remains historical evidence; never rewrite its original
    # artifact hashes to disguise the mutation as an actual program output.
    change.update(file=name,before_sha256=before_hash,after_sha256=digest(path),source_result=str(result_path))
    write(mutant/'mutation.json',change)
    source_unchanged=all(digest(Path(c['file']))==c['actual_sha256'] for c in read(control/'source-copy.json')['files'])
    expected_rejected=any(c['check']==expected and not c['passed'] for c in after['checks'])
    return dict(index=index,repository=web.LABELS[index-1],mode='saved_output_mutation',mutation=change,
                control=before,mutant=after,source_unchanged=source_unchanged,
                passed=before['artifact_checks_passed'] and not after['artifact_checks_passed'] and expected_rejected and source_unchanged)


def flow_pair(output,index):
    source,proposal,_=bundle(index)
    config=read(source/'runner-config.json')
    docker=str(find_docker())
    image=json.loads(subprocess.check_output([docker,'image','inspect',config['image']],text=True))[0]
    config['image']=image['Id']  # Control and fault use exactly the same local image.
    original_command=config['container_command']
    if index==3:
        needle="printf 'PCV_STEP_2_COMPLETE\\n'"
        assert original_command.count(needle)==1
        intermediate=proposal['draft']['steps'][1]['stdout']
        injection='test -s '+shlex.quote(intermediate)+' && rm '+shlex.quote(intermediate)+" && printf 'PCV_REMOVED_INTERMEDIATE\\n'"
        fault_command=original_command.replace(needle,needle+' && '+injection)
        reason='Delete the nonempty cooccurrence output after step 2; step 3 must fail and step 4 must not run.'
    else:
        prefix=copy.deepcopy(proposal['draft']);prefix['steps']=prefix['steps'][:2]
        fault_command=web.catalog.compile_steps(prefix)+" && printf 'PCV_STOP_AFTER_PREPROCESS\\n'"
        reason='Stop after preprocessing and copying mr.p; keep the original training completion checks.'
    records={}
    for label,command in [('control',original_command),('mutant',fault_command)]:
        directory=output/f'PCV-{index:02}'/label;directory.mkdir(parents=True)
        write(directory/'pi-proposal.json',proposal)
        current=copy.deepcopy(config);current['container_command']=command
        current['modifications'].append(dict(kind='test_scope',description='Paired fault experiment: '+(reason if label=='mutant' else 'unchanged control')))
        write(directory/'runner-config.json',current)
        write(directory/'experiment.json',dict(mode='real_Docker_execution',image_id=image['Id'],original_image_tag=read(source/'runner-config.json')['image'],
              original_command=original_command,command=command,reason=reason if label=='mutant' else 'Establish current-machine success with the same image and limits.'))
        print(f'START {index} {label}',flush=True)
        with (directory/'runner-process.log').open('w',encoding='utf-8') as log:
            process=subprocess.run([sys.executable,'-m','runtime_tests.runner.run_verification','--config',str(directory/'runner-config.json'),
                 '--skip-build','--no-index','--output-root',str(directory/'runs')],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
        results=list((directory/'runs').glob('*/result.json'))
        if not results: raise RuntimeError(str(directory/'runner-process.log'))
        result=read(results[0]);checked=audit(directory,index)
        write(directory/'output-audit.json',checked)
        stdout=(results[0].parent/'stdout.log').read_text(encoding='utf-8')
        # stdout begins with the command, which also contains completion markers.
        # Match actual complete output lines, not substrings in the command header.
        output_lines=stdout.splitlines()[2:]
        markers=[line for line in output_lines if line.startswith('PCV_')]
        container=result['run_id'].lower()
        left=subprocess.check_output([docker,'ps','-a','--filter','name=^/'+container+'$','--format','{{.Names}}'],text=True).strip()
        verified=result['outcome'] in ('success','success_with_modifications') and checked['artifact_checks_passed']
        records[label]=dict(result=str(results[0]),execution=result['execution'],outcome=result['outcome'],audit=checked,
                            markers=markers,container_removed=not left,verification_passed=verified,runner_exit=process.returncode)
        if label=='control' and not verified: raise RuntimeError(f'{index} normal Docker control failed; examine saved evidence')
        print(f'END {index} {label}: {result["outcome"]}',flush=True)
    fault=records['mutant']
    if index==3:
        detected=('PCV_REMOVED_INTERMEDIATE' in fault['markers'] and 'PCV_STEP_2_COMPLETE' in fault['markers']
                  and 'PCV_STEP_3_COMPLETE' not in fault['markers'] and 'PCV_STEP_4_COMPLETE' not in fault['markers']
                  and fault['execution']['run_exit_code'] not in (None,0))
    else:
        detected=('PCV_STEP_2_COMPLETE' in fault['markers'] and 'PCV_STOP_AFTER_PREPROCESS' in fault['markers']
                  and fault['execution']['run_exit_code']==0 and fault['outcome']=='partial'
                  and any(c['check']=='Preprocessing artifact retained' and c['passed'] for c in fault['audit']['checks'])
                  and any(c['check']=='Completed training and validation' and not c['passed'] for c in fault['audit']['checks']))
    return dict(index=index,repository=web.LABELS[index-1],mode='real_Docker_execution',reason=reason,**records,
                passed=detected and not fault['verification_passed'] and all(r['container_removed'] for r in records.values()))


def main():
    output=ROOT/'runtime_tests/failure_tests'/('repository-faults-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
    output.mkdir(parents=True)
    print('EVIDENCE '+str(output),flush=True)
    records=[]
    for index in (2,4,5,6,3,7):
        record=file_pair(output,index) if index in (2,4,5,6) else flow_pair(output,index)
        records.append(record)
        write(output/'summary.json',dict(cases=records,passed=sum(c['passed'] for c in records),total=len(records)))
        print(json.dumps(dict(repository=record['repository'],passed=record['passed'])),flush=True)
    print('COMPLETE '+str(output),flush=True)
    return 0 if all(r['passed'] for r in records) else 1


if __name__=='__main__': raise SystemExit(main())
