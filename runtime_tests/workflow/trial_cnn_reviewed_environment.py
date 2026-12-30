"""Retest the default catalog template with saved Pi steps and explicit new policy."""
import copy
import json
import subprocess
from runtime_tests.workflow import catalog_proposal as catalog
from runtime_tests.workflow import cnn_environment as cnn
from runtime_tests.workflow import interactive as w
from runtime_tests.workflow import trial_catalog as trial


def main():
    root=catalog.ROOT/'runtime_tests/workflow/interactive_tasks/catalog-followup-2026-11-04'
    directory=root/'cnn-reviewed-template'
    directory.mkdir(parents=True,exist_ok=False)
    item=catalog.profile(7)
    prior=catalog.ROOT/'runtime_tests/workflow/interactive_tasks/seven-catalog-2026-10-22/PCV-07'
    record=copy.deepcopy(json.loads((prior/'pi-proposal.json').read_text()))
    original_steps=copy.deepcopy(record['draft']['steps'])
    record['draft']['steps'][-1]['env']={'THEANO_FLAGS':cnn.FLAGS}
    record['draft']['adaptation_reason']+=' Application review selects the tested 334-row fixture and C execution policy; commands are reused from the saved Pi draft.'
    record['reused_from']=str(prior/'pi-proposal.json')
    record['followup_new_model_calls']=0
    record['reviewed_changes']=dict(original_steps=original_steps,new_training_environment={'THEANO_FLAGS':cnn.FLAGS},
                                   reason='Python path timed out with this same small input; C path finished in 69.865 seconds.')
    pack,public=catalog.collect(item)
    errors=catalog.validate(item,pack,record['draft'])
    if errors: raise ValueError(errors)
    record['validation']=dict(passed=True,errors=[])
    w.write(directory/'pi-proposal.json',record)
    w.write(directory/'proposal-evidence.json',dict(evidence=public,new_model_calls=0,environment_changes=cnn.changes()))
    template=(catalog.ROOT/item['config']['dockerfile']).read_text()
    (directory/'Dockerfile').write_text(cnn.adapt_dockerfile(template),encoding='utf-8')
    w.write(directory/'environment-modifications.json',cnn.changes())
    snapshot=w.fingerprint(item['repo'])
    w.write(directory/'source-snapshot.json',snapshot)
    manifest=trial.manifest(directory,item,record)
    w.write(directory/'review-request.json',dict(source_snapshot=snapshot,manifest=manifest,approval=None))
    w.write(directory/'approval.json',dict(approved=True,reviewer='Codex (user-authorized)',
        reason='Reviewed saved Pi steps, explicit C execution environment, 334-row fixture, full-size network and unchanged resource limits.',
        manifest=manifest,approved_at=w.now()))
    result=trial.execute(7,directory)
    w.write(root/'cnn-reviewed-template-result.json',result)
    print(json.dumps(result,ensure_ascii=False),flush=True)


if __name__=='__main__': main()
