let interactiveStore = {tasks: []}, selectedTask = null, renderedTask = null, populatedPlan = null;
const el = id => document.getElementById(id);
async function postAction(action, data) {
  const response = await fetch('/api/interactive/'+action, {method:'POST', headers:{'Content-Type':'application/json','X-Review-Token':interactiveStore.token}, body:JSON.stringify(data)});
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  selectedTask = result.task_id;
  await refreshInteractive();
  el('interactive-status').textContent=`${result.candidate}: ${result.state}`;
}
function showTask(task, populate=false) {
  if (renderedTask !== task.task_id) {
    el('runtime-argv').value=''; el('expected-artifacts').value=''; el('adaptation-reason').value='';
    el('reviewer-name').value=''; el('decision-note').value=''; el('test-fixture').value='none';
    renderedTask=task.task_id;
    populatedPlan=null;
  }
  el('review-editor').hidden = false;
  el('review-title').textContent = `${task.candidate}: ${task.state}`;
  el('interactive-status').textContent = `${task.candidate}: ${task.state}`;
  const plan=task.plan, source=plan?.source_command;
  el('review-plan').textContent = [
    `State: ${task.state}`, task.error ? `Blocked: ${task.error}` : '',
    source ? `Pi documented command: ${source.source_command}\nSource: ${source.evidence_id}\nQuote: ${source.evidence_quote}` : 'Waiting for a source-validated Pi draft.',
    task.analysis ? `Initial analysis: ${task.analysis.elapsed_seconds}s; correction: ${task.analysis.correction?.elapsed_seconds ?? 0}s; source checks: ${task.analysis.validation.passed ? 'passed' : 'failed'}` : '',
    task.analysis_reused_from ? `Source analysis reused from ${task.analysis_reused_from}; new Pi proposal requested.` : '',
    task.proposal ? `Pi runtime proposal: ${task.proposal.elapsed_seconds}s; checks: ${task.proposal.validation.passed ? 'passed' : task.proposal.validation.errors.join('; ')}` : '',
    task.proposal?.attempts ? `Proposal attempts: ${task.proposal.attempt_count}/${task.proposal.max_attempts}; stop: ${task.proposal.stop_reason}\n${task.proposal.attempts.map(a=>`Attempt ${a.attempt_number}: ${a.elapsed_seconds}s; ${a.validation.passed ? 'passed' : a.validation.errors.join('; ')}`).join('\n')}` : '',
    plan?.source_modifications?.length ? `Source changes to review before running:\n${plan.source_modifications.map(change=>change.description).join('\n')}` : '',
    plan ? `Environment: ${plan.base_image}; ${plan.packages.join(', ')}\nWhy: ${plan.environment_reason}\nBuild: ${plan.build_argv.join(' ')}\nRuntime argv: ${JSON.stringify(plan.runtime_argv || plan.suggested_argv)}\nBounds: 1 CPU, 512 MB, 128 processes, runtime network off, run 180s / build 600s\nScope: ${plan.warning}\nUnresolved:\n${plan.unresolved_items.map(v=>'• '+v).join('\n')}\n\nGenerated Dockerfile:\n${plan.dockerfile_text || 'Generate the plan after reviewing inputs and outputs.'}` : '',
    task.approval ? `Approval: ${task.approval.reviewer}\n${task.approval.note}` : 'Not approved for execution.',
    task.result ? `Result: ${task.result.outcome}\n${task.result.decision.basis.join('\n')}\nBuild: ${task.result.execution.build_seconds}s; run: ${task.result.execution.run_seconds}s\nOutputs:\n${task.result.outputs.map(o=>`${o.name}: ${o.size_bytes} bytes; SHA-256 ${o.sha256}`).join('\n')}` : ''
  ].filter(Boolean).join('\n\n');
  el('review-raw').textContent=JSON.stringify({analysis:task.analysis,proposal:task.proposal,plan:task.plan,plan_hash:task.plan_hash,approval:task.approval,result:task.result},null,2);
  el('propose-again').hidden = !(['completed','awaiting_review','plan_ready','blocked'].includes(task.state) && task.analysis?.validation?.passed);
  el('prepare-plan').hidden = !['awaiting_review','plan_ready','blocked'].includes(task.state);
  el('decision-controls').hidden = task.state !== 'plan_ready';
  const planKey=task.plan ? JSON.stringify(task.plan) : null;
  if ((populate || !populatedPlan) && task.plan) {
    el('runtime-argv').value = (task.plan.runtime_argv || task.plan.suggested_argv).join('\n');
    el('expected-artifacts').value=(task.plan.artifacts || []).join(', ');
    el('test-fixture').value=task.plan.fixture || 'none';
    el('adaptation-reason').value=task.plan.adaptation_reason || '';
    if (task.state !== 'proposing') populatedPlan=planKey;
  }
  el('download-task').replaceChildren();
  if (task.state === 'completed') {
    const a=document.createElement('a'); a.href=`/api/interactive/${task.task_id}/download`; a.textContent='Download JSON report, approval and measured result'; el('download-task').append(a);
    for (const output of task.result.outputs) {
      const link=document.createElement('a'); link.href=`/api/interactive/${task.task_id}/artifact/${encodeURIComponent(output.name)}`; link.textContent=` · ${output.name} (${output.size_bytes} bytes)`; el('download-task').append(link);
    }
  }
}
async function refreshInteractive() {
  const response = await fetch('/api/interactive');
  if (!response.ok) throw new Error('Could not load interactive workflow');
  interactiveStore = await response.json();
  el('interactive-list').replaceChildren();
  for (const task of interactiveStore.tasks.slice().sort((a,b)=>b.created_at.localeCompare(a.created_at))) {
    const button=document.createElement('button'); button.textContent=`${task.task_id} · ${task.candidate} · ${task.state}`;
    button.onclick=()=>{ selectedTask=task.task_id; showTask(task,true); }; el('interactive-list').append(button);
  }
  const selected=interactiveStore.tasks.find(t=>t.task_id===selectedTask);
  if (selected) {
    showTask(selected);
    const logs=await (await fetch(`/api/interactive/${selected.task_id}/logs`)).json();
    el('interactive-logs').textContent=JSON.stringify(logs,null,2);
  }
}
async function guarded(action) {
  try { await action(); }
  catch(error) { el('interactive-status').textContent=error.message; }
}
el('analyze-candidate').onclick=()=>guarded(()=>postAction('analyze',{candidate:el('candidate').value}));
el('propose-again').onclick=()=>guarded(()=>postAction('propose',{task_id:selectedTask}));
el('prepare-plan').onsubmit=event=>{event.preventDefault(); guarded(()=>postAction('prepare',{task_id:selectedTask,argv:el('runtime-argv').value.split('\n').map(v=>v.trim()).filter(Boolean),artifacts:el('expected-artifacts').value.split(',').map(v=>v.trim()).filter(Boolean),fixture:el('test-fixture').value,reason:el('adaptation-reason').value}));};
for (const [id,approve] of [['approve-plan',true],['return-plan',false]]) el(id).onclick=()=>guarded(()=>postAction('decide',{task_id:selectedTask,plan_hash:interactiveStore.tasks.find(t=>t.task_id===selectedTask)?.plan_hash,reviewer:el('reviewer-name').value,note:el('decision-note').value,approve}));
refreshInteractive().catch(error=>el('interactive-status').textContent=error.message);
setInterval(()=>refreshInteractive().catch(error=>el('interactive-status').textContent=error.message),3000);
