"""Exercise the actual prepare/approve/Runner path with saved Pi evidence."""
import copy
import json
import time
import uuid
from pathlib import Path
from runtime_tests.workflow import interactive as w


def main():
    old_id='PCV-UI-BE5D7A6E'
    old=w.load(old_id)
    repo=Path(old['repository'])
    if w.fingerprint(repo)!=old['source_snapshot']:
        raise ValueError('Saved Pi evidence no longer matches the repository')
    task_id='PCV-UI-'+uuid.uuid4().hex[:8].upper()
    task=dict(task_id=task_id,candidate='fastText',repository=str(repo),state='awaiting_review',
              created_at=w.now(),updated_at=w.now(),history=[],approval=None,error=None,
              analysis=copy.deepcopy(old['analysis']),proposal=copy.deepcopy(old.get('proposal')),
              analysis_reused_from=old_id,proposal_reused_from=old_id,
              scope='Retest the new environment integration using unchanged saved Pi evidence; no new model call.',
              source_snapshot=w.fingerprint(repo),plan=w.make_plan(repo,old['analysis']))
    w.write(w.folder(task_id)/'task.json',task)
    prepared=w.prepare(task_id,old['plan']['runtime_argv'],old['plan']['artifacts'],old['plan']['fixture'],
                       'Reuse saved Pi commands and synthetic input; apply and record the verified matrix initialization fix.')
    if not prepared['plan']['source_modifications']:
        raise ValueError('Source fix must be visible before approval')
    print('PREPARED',task_id,flush=True)
    w.decide(task_id,prepared['plan_hash'],'Codex (user-authorized)',
             'Checked unchanged source evidence, saved Pi arguments, explicit initialization patch/hash and synthetic fixture. Approve this integration retest.',True)
    deadline=time.monotonic()+900
    while time.monotonic()<deadline:
        latest=w.load(task_id)
        if latest['state'] in ('completed','blocked'):
            output=w.ROOT/'runtime_tests/workflow/interactive_tasks/catalog-followup-2026-11-04'
            output.mkdir(parents=True,exist_ok=True)
            w.write(output/'fasttext-review-integration.json',dict(task_id=task_id,state=latest['state'],
                result=latest.get('result'),error=latest.get('error'),source_modifications=prepared['plan']['source_modifications'],
                approval=latest.get('approval'),new_model_calls=0))
            print(json.dumps(dict(task_id=task_id,state=latest['state'],error=latest.get('error'),
                                  result=latest.get('result',{}).get('outcome')),ensure_ascii=False),flush=True)
            if latest['state']!='completed' or latest['result']['outcome']!='success_with_modifications':
                raise SystemExit(1)
            return
        time.sleep(1)
    raise TimeoutError('Inspect the saved task and Docker state before retrying')


if __name__=='__main__': main()
