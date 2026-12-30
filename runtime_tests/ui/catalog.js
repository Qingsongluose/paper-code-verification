'use strict';
const $=id=>document.getElementById(id);
const ui={catalog:[],tasks:[],health:{},token:null,candidate:sessionStorage.getItem('pcv-candidate')||'liblinear',taskId:sessionStorage.getItem('pcv-task')||null,task:null,busy:false,polling:false,draftKey:null,logKey:null,logs:{},approvalHash:null,navKey:null};
let linkedTask = new URLSearchParams(location.search).get('task');
const stateNames={proposing:'Pi is preparing a plan',awaiting_review:'Ready for review',building:'Building environment',running:'Running test',completed:'Run finished',needs_revision:'Needs revision',blocked:'Run blocked'};
const outcomeNames={success:'Test completed',success_with_modifications:'Completed with recorded changes',partial:'Partially completed',failed:'Test failed'};
const esc=value=>String(value??'').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const seconds=value=>value==null?'—':`${Number(value).toFixed(3)}s`;
function error(message){const missingInput = /^step \d+: required argument /i.test(message || '');
  $('page-error').dataset.kind = missingInput ? 'input' : 'error';
  $('page-error').textContent = missingInput ? 'Required plan input missing or incorrect. ' + message : message||'';$('page-error').hidden=!message;}
function button(text,handler,className=''){const node=document.createElement('button');node.type='button';node.className=className;node.textContent=text;node.onclick=handler;return node;}
async function json(url,options={}){const response=await fetch(url,options);const data=await response.json();if(!response.ok)throw new Error(data.error||`Request failed (${response.status})`);return data;}
async function post(path,data){return json('/api/catalog/'+path,{method:'POST',headers:{'Content-Type':'application/json','X-Review-Token':ui.token},body:JSON.stringify(data)});}
function persist(){sessionStorage.setItem('pcv-candidate',ui.candidate);if(ui.taskId)sessionStorage.setItem('pcv-task',ui.taskId);else sessionStorage.removeItem('pcv-task');}
function health(){for(const [name,label] of [['docker','Docker'],['model','School model']]){const status=ui.health[name]||{};const node=$(name+'-health');node.textContent=`${label} ${status.ready?'connected':'offline'}`;node.className='service '+(status.ready?'ready':'off');node.title=status.message||'';}$('connection-help').hidden=!!ui.health.model?.ready;}
function selectCandidate(name){ui.candidate=name;ui.taskId=ui.tasks.find(task=>task.candidate===name)?.task_id||null;ui.task=null;ui.draftKey=null;ui.logKey=null;persist();renderLibrary();renderHistory();refreshSelected().catch(e=>error(e.message));}
const libraryKey = 'paper-code-lab.library.v1';
let registeredRepos = [];
function librarySettings() {
  return JSON.parse(localStorage.getItem(libraryKey) || '{"hidden":[],"added":[]}');
}
function updateLibrary(settings = librarySettings()) {
  ui.catalog = [...registeredRepos, ...settings.added]
    .filter(entry => !settings.hidden.includes(entry.candidate));
}
function saveLibrary(settings, selected) {
  localStorage.setItem(libraryKey, JSON.stringify(settings));
  updateLibrary(settings);
  selectCandidate(selected || ui.catalog[0]?.candidate || '');
  listManagedRepos();
}
function listManagedRepos() {
  const list = $('managed-list');
  list.replaceChildren();
  for (const entry of ui.catalog) {
    const row = document.createElement('div');
    row.className = 'managed-row';
    const name = document.createElement('span');
    name.textContent = entry.label;
    const remove = button('Remove', () => {
      const settings = librarySettings();
      if (entry.imported) settings.added = settings.added.filter(x => x.candidate !== entry.candidate);
      else settings.hidden.push(entry.candidate);
      saveLibrary(settings, ui.candidate === entry.candidate ? null : ui.candidate);
      $('library-message').textContent = entry.label + ' removed from this browser.';
    }, 'button');
    remove.setAttribute('aria-label', 'Remove ' + entry.label);
    row.append(name, remove);
    list.append(row);
  }
}
document.addEventListener('DOMContentLoaded', () => {
  $('manage-library').onclick = () => {
    listManagedRepos();
    $('library-message').textContent = '';
    $('library-dialog').showModal();
  };
  $('repository-form').onsubmit = async event => {
    event.preventDefault();
    const submit = event.submitter;
    submit.disabled = true;
    try {
      const match = /^https:\/\/github\.com\/([\w.-]+)\/([\w.-]+?)\/?$/i.exec($('repository-url').value.trim());
      if (!match || ['.', '..'].includes(match[1]) || ['.', '..'].includes(match[2])) throw Error('Enter a GitHub repository URL with an owner and project name.');
      const slug = match[1] + '/' + match[2].replace(/\.git$/i,'');
      const url = 'https://github.com/' + slug;
      const normalize = value => value.replace(/\/$|\.git$/gi,'').toLowerCase();
      let settings = librarySettings();
      let entry = [...registeredRepos,...settings.added].find(x => normalize(x.repository_url) === normalize(url));
      if (!entry) {
        $('library-message').textContent = 'Reading repository from GitHub…';
        const response = await fetch('https://api.github.com/repos/' + slug,{signal:AbortSignal.timeout(15000)});
        if (!response.ok) throw Error('GitHub could not load this repository (HTTP ' + response.status + '). Check the URL and try again.');
        const repo = await response.json();
        settings = librarySettings();
        entry = {candidate:'github:'+repo.id,label:repo.full_name,repository_url:repo.html_url,description:repo.description || repo.language || '',index:'+',imported:true};
        if (!settings.added.some(x => x.candidate === entry.candidate)) settings.added.push(entry);
      }
      settings.hidden = settings.hidden.filter(key => key !== entry.candidate);
      saveLibrary(settings, entry.candidate);
      $('repository-url').value = '';
      $('library-dialog').close();
    } catch (err) { $('library-message').textContent = err.message; }
    finally { submit.disabled = false; }
  };
});
function renderLibrary(){
  $('library-count').textContent=ui.catalog.length;
  $('verified-count').innerHTML=`${ui.catalog.filter(entry=>['success','success_with_modifications'].includes(entry.latest?.outcome)).length}<span>/${ui.catalog.filter(entry=>entry.candidate!=='GloVe-fault').length}</span>`;
  const navKey=ui.candidate+JSON.stringify(ui.catalog.map(entry=>[entry.candidate,entry.latest?.outcome]));
  if(ui.navKey!==navKey){$('repository-list').replaceChildren();for(const entry of ui.catalog){const node=button('',()=>selectCandidate(entry.candidate),'repo-button'+(entry.candidate===ui.candidate?' active':''));node.setAttribute('aria-pressed',entry.candidate===ui.candidate?'true':'false');node.innerHTML=`<span class="repo-number">${String(entry.index).padStart(2,'0')}</span><span class="repo-name">${esc(entry.label)}</span>${entry.latest?'<span class="repo-dot" title="Saved run record"></span>':''}`;$('repository-list').append(node);}ui.navKey=navKey;}
  const entry=ui.catalog.find(entry=>entry.candidate===ui.candidate);document.querySelector('.workspace-grid').hidden = !entry;
  document.querySelector('.project-head').hidden = !entry;
  if(!entry){$('breadcrumb-project').textContent='Repositories';return;}
  $('breadcrumb-project').textContent=entry.label;$('project-name').textContent=entry.label;$('project-description').textContent=entry.description+(entry.candidate==='fastText'&&entry.latest?.outcome==='failed'?' · Original-source test: FAIL (exit '+entry.latest.run_exit_code+').':'');$('project-symbol').textContent=String(entry.index).padStart(2,'0');$('repository-link').href=entry.repository_url;
  $('load-saved').disabled=ui.busy||ui.health.busy||!entry.has_saved_plan;
  $('generate-plan').disabled=entry.imported||ui.busy||ui.health.busy||!ui.health.model?.ready;
  $('plan-action-note').textContent=entry.imported?'Repository loaded. A verification profile is required to run this project.':ui.health.busy?'Another task is active. You can still inspect plans and results.':'New plans call Pi. Saved plans reuse previous model output.';
}
function renderHistory(){const items=ui.tasks.filter(task=>task.candidate===ui.candidate);$('history-count').textContent=items.length;$('task-history').replaceChildren();if(!items.length){const p=document.createElement('p');p.className='muted small';p.textContent='No tasks for this repository yet.';$('task-history').append(p);return;}for(const task of items){const node=button('',()=>{ui.taskId=task.task_id;ui.draftKey=null;ui.logKey=null;persist();refreshSelected().catch(e=>error(e.message));},'history-button'+(task.task_id===ui.taskId?' selected':''));node.innerHTML=`<strong>${esc(task.task_id===ui.task?.task_id && task.state==='awaiting_review' && runWarning(ui.task)?'Plan error':stateNames[task.state]||task.state)}</strong><span>${task.mode==='fresh'?'New Pi plan':'Saved Pi plan'} · ${esc(new Date(task.created_at).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'}))}</span><span>${esc(task.task_id)}</span>`;$('task-history').append(node);}}
function pipeline(task){let position=0;if(task){position=task.state==='proposing'?1:task.state==='awaiting_review'?2:['building','running'].includes(task.state)?3:task.state==='completed'?4:1;}document.querySelectorAll('.pipeline li').forEach((node,index)=>node.className=index<position?'done':index===position?'current':'');}
function clearTask(){ui.task=null;$('result-section').hidden=true;delete $('plan-details').dataset.view;delete $('task-state').dataset.state;$('task-content').hidden=true;$('empty-workspace').hidden=false;$('task-notice').hidden=true;$('task-state').className='badge';$('task-state').textContent='Ready to plan';pipeline(null);}
function showNotice(task){const active=['proposing','building','running'].includes(task.state);const text=(task.error && task.diagnosis ? task.error+' '+task.diagnosis.action : task.error)||(task.state==='proposing'?(task.mode==='fresh'?'Pi is reading the supplied repository evidence. Each attempt has a 600-second limit.':'Loading and checking the saved Pi plan…'):task.state==='building'?'Building the reviewed Docker environment. Dependencies may be downloaded during this stage.':task.state==='running'?'The test is running with the displayed resource limits. Logs update below.':task.state==='awaiting_review'&&task.capability_check?.passed?'Runner supports the declared requirements. Ready for human review.':'');$('task-notice').textContent=text;$('task-notice').hidden=!text;$('task-notice').className='notice'+(task.error?' error':active?' busy-indicator':'');}
function showAgentReview(task, record) {
  const section = $('attempts');
  const review = record.agent_review;
  const message = document.createElement('p');
  message.className = 'attempt';
  message.textContent = review ? (review.passed ? 'Agent 2 · Plan passed source review' : 'Agent 2 · Review incomplete or changes requested')
    : task.mode === 'fresh' ? 'Agent 2 · No review recorded for this draft' : 'Saved plan · No new Agent 2 call';
  section.append(message);
  if (review) for (const step of review.steps || []) {
    const row = document.createElement('p');
    row.className = 'attempt';
    row.textContent = 'Step ' + step.step + ' · ' + step.verdict + ' · ' + step.source + ' · ' + step.reason;
    section.append(row);
  }
}
function renderAttempts(task){const record=task.proposal;$('attempts').replaceChildren();if(!record)return;const head=document.createElement('p');head.className='attempt';head.textContent=task.mode==='saved'?`Saved model output · ${record.saved_plan_source||'previous repository trial'} · no new model call`:`Pi attempts: ${record.attempt_count||1}/${record.max_attempts||3}${record.elapsed_seconds!=null?' · '+seconds(record.elapsed_seconds):''}`;$('attempts').append(head);showAgentReview(task,record);if(task.mode==='fresh')for(const attempt of record.attempts||[]){const line=document.createElement('p');line.className='attempt'+(attempt.validation?.passed?'':' bad');line.textContent=`Attempt ${attempt.attempt_number} · ${seconds(attempt.elapsed_seconds)} · ${attempt.validation?.passed?'Checks passed':(attempt.validation?.errors||[]).join('; ')}`;$('attempts').append(line);}}
function renderSteps(task){const draft=task.draft;$('steps').replaceChildren();$('step-count').textContent=draft?.steps?`${draft.steps.length} step${draft.steps.length===1?'':'s'}`:'Waiting';for(const [index,step] of (draft?.steps||[]).entries()){const card=document.createElement('article');card.className='step-card';const header=document.createElement('header');header.textContent=`Step ${index+1} / ${step.argv[0]}`;const code=document.createElement('pre');code.textContent=step.argv.join(' ');card.append(header,code);const values=[];if(Object.keys(step.env||{}).length)values.push('Environment: '+Object.entries(step.env).map(([k,v])=>`${k}=${v}`).join(' '));if(step.stdin)values.push('Read from: '+step.stdin);if(step.stdout)values.push('Write to: '+step.stdout);if(values.length){const io=document.createElement('div');io.className='step-io';io.textContent=values.join('\n');card.append(io);}$('steps').append(card);}
  $('expected-files').replaceChildren();for(const file of draft?.expected_outputs||[]){const chip=document.createElement('span');chip.className='file-chip';chip.textContent=file;$('expected-files').append(chip);}$('adaptation').textContent=draft?.adaptation_reason||'';
  $('changes').replaceChildren();for(const item of task.modifications||[]){const li=document.createElement('li');li.textContent=item.description;$('changes').append(li);}$('changes-section').hidden=!(task.modifications||[]).length;
  $('references').replaceChildren();for(const ref of draft?.evidence||[]){const node=document.createElement('div');node.className='reference';const title=document.createElement('strong');title.textContent=ref.evidence_id;const quote=document.createElement('p');quote.textContent=ref.evidence_quote;node.append(title,quote);$('references').append(node);}
  const questions=draft?.unresolved_items||[];$('questions').hidden=!questions.length;$('questions').textContent=questions.length?'Points to review: '+questions.join(' · '):'';
  $('dockerfile').textContent=task.dockerfile||'Waiting for the environment template.';
  const key=task.task_id+':'+(task.plan_hash||'pending');if(ui.draftKey!==key&&draft){$('draft-json').value=JSON.stringify(draft,null,2);$('edit-reason').value='';ui.draftKey=key;}const editable=task.mode!=='glove_fault'&&['awaiting_review','needs_revision'].includes(task.state);$('save-plan').disabled=!editable;$('draft-json').readOnly=!editable;
}
function explainResult(task) {
  const {execution, outputs = [], outcome} = task.result;
  if (task.verification_passed) return ['passed', 'Output verified', 'The run finished and the expected output passed its checks.'];
  if (execution.build_exit_code != null && execution.build_exit_code !== 0)
    return ['build', 'Environment build failed', 'Docker stopped while preparing the image. Open the build log for the failing command.'];
  if (execution.timed_out)
    return ['timeout', 'Time limit reached', 'The run exceeded its time budget. Check the last completed step and any saved files.'];
  if (execution.run_exit_code != null && execution.run_exit_code !== 0)
    return ['runtime', 'Program stopped', 'The process returned exit code ' + execution.run_exit_code + '. Check the error log for the cause.'];
  const files = new Set(outputs.map(file => file.name));
  const missing = (task.draft?.expected_outputs || []).filter(name => !files.has(name));
  if (missing.length)
    return ['missing', 'Expected output missing', 'The plan called for these files: ' + missing.join(', ')];
  if (outcome === 'partial')
    return ['partial', 'Only part completed', 'The run produced intermediate results. Check the unfinished steps below.'];
  const failed = (task.output_audit?.checks || []).filter(check => !check.passed);
  if (failed.length)
    return ['invalid', 'Output check failed', 'Failed checks: ' + failed.map(check => check.check).join(', ')];
  return ['unknown', 'Verification incomplete', 'Review the saved logs and checks to identify where verification stopped.'];
}

function renderResult(task){const result=task.result;$('result-section').hidden=!result;if(!result)return;const passed=task.verification_passed;$('result-section').dataset.outcome=passed?'passed':result.outcome==='partial'?'partial':'failed';const buildFailed=result.execution.build_exit_code!==0;$('retry-plan').hidden=task.state!=='completed'||passed;$('retry-plan').disabled=ui.busy||ui.health.busy;const [kind, title, reason] = explainResult(task);
  $('result-section').dataset.kind = kind;
  $('result-title').textContent = passed ? (outcomeNames[result.outcome] || title) : title;
  $('result-reason').textContent = task.diagnosis ? reason+' '+task.diagnosis.evidence+' '+task.diagnosis.action : reason;
  const metrics=[['Build time',seconds(result.execution.build_seconds)],['Run time',seconds(result.execution.run_seconds)],[buildFailed?'Build exit code':'Run exit code',String((buildFailed?result.execution.build_exit_code:result.execution.run_exit_code)??'—')]];$('result-metrics').innerHTML=metrics.map(([name,value])=>`<div class="metric"><strong>${esc(value)}</strong><small>${esc(name)}</small></div>`).join('');$('result-checks').replaceChildren();for(const check of task.output_audit?.checks||[]){const row=document.createElement('div');row.className='check-item'+(check.passed?'':' fail');row.textContent=`${check.passed?'✓':'×'} ${check.check}`;row.title=JSON.stringify(check.detail);$('result-checks').append(row);}
  $('downloads').replaceChildren();for(const [path,label] of [['report.md','Readable report ↓'],['report','JSON evidence ↓'],...(result.outputs||[]).map(file=>['artifact/'+encodeURIComponent(file.name),file.name+' ↓'])]){const a=document.createElement('a');a.className='button';a.href=`/api/catalog/${task.task_id}/${path}`;a.textContent=label;a.setAttribute('download','');$('downloads').append(a);}}
function renderBudget(task){const limits=task.result?.resource_limits||task.limits;if(!limits)return;$('budget-cpu').textContent=`${limits.cpus} core quota`;$('budget-memory').textContent=`${limits.memory_mb} MB`;$('budget-runtime').textContent=`${limits.timeout_seconds} seconds`;$('budget-network').textContent=limits.network==='none'?'Off during run':limits.network;}
// Plans that fail structural validation already use the backend's blocked/revision states.
function runWarning(task) {
  if (!task.draft) return null;
  const steps = task.draft.steps || [];
  const shuffle = steps.findIndex(step => step.argv[0] === './build/shuffle');
  if (task.candidate === 'GloVe-fault' && shuffle >= 0) {
    return {step: shuffle, reason: 'The modified shuffle program exits with code 2 before writing the data needed for training.'};
  }
  for (const item of task.draft.unresolved_items || []) {
    if (/\b(?:cannot run|cannot execute|must not (?:be )?(?:run|executed)|should not (?:be )?(?:run|executed)|will fail)\b/i.test(item)
        && !/\b(?:if|unless|might|whether|may|could)\b/i.test(item)) {
      const step = steps.findIndex(({argv}) => item.split(/[^\w.-]+/).includes(argv[0].split('/').pop()));
      return {step, reason: item};
    }
  }
  return null;
}
function renderRunWarning(task) {
  const warning = runWarning(task);
  const stopped = task.state === 'awaiting_review' && !!warning;
  const action = $('review-actions');
  action.classList.toggle('plan-error', stopped);
  action.querySelector('strong').textContent = stopped ? 'Plan stopped before execution' : 'Ready for your review';
  action.querySelector('p').textContent = stopped ? warning.reason : 'Check the commands, inputs, source changes and expected files.';
  $('open-approval').textContent = stopped ? 'Run anyway…' : 'Review & run →';
  if (warning && warning.step >= 0) {
    const card = $('steps').children[warning.step];
    card.classList.add('plan-error');
    const note = document.createElement('p');
    note.textContent = 'Expected failure: ' + warning.reason;
    card.append(note);
  }
  if (stopped) {
    $('task-state').dataset.state = 'plan_error';
    $('task-state').classList.add('error');
    $('task-state').textContent = 'Plan error';
    $('task-notice').className = 'notice error';
    $('task-notice').hidden = false;
    $('task-notice').textContent = 'Plan error · ' + warning.reason;
  }
}
function renderTask(task){
  const view = task.task_id + (task.result ? '/result' : '/plan');
  const plan = $('plan-details');
  if (plan.dataset.view !== view) {
    plan.open = !task.result;
    plan.dataset.view = view;
    for (const panel of document.querySelectorAll('#task-content details.advanced, #result-details')) panel.open = false;
  }
  ui.task=task;renderBudget(task);$('empty-workspace').hidden=true;$('task-content').hidden=false;$('task-id').textContent=task.task_id;$('plan-origin').textContent=task.mode==='glove_fault'?'GloVe fault demo':task.mode==='fresh'?'New Pi plan':'Saved Pi plan';$('task-state').textContent=stateNames[task.state]||task.state;$('task-state').className='badge'+(task.error?' error':'');$('task-state').dataset.state=task.state;pipeline(task);showNotice(task);renderAttempts(task);renderSteps(task);renderRunWarning(task);renderResult(task);$('review-actions').hidden=task.state!=='awaiting_review';$('open-approval').disabled=!ui.health.docker?.ready||ui.health.busy;}
function showLogs(){const entries=Object.entries(ui.logs);$('log-tabs').replaceChildren();if(!entries.length){$('log-output').textContent='Logs will appear when the run starts.';return;}if(!entries.some(([name])=>name===ui.logKey)){ui.logKey=entries.find(([name])=>name.endsWith('/stdout.log'))?.[0]||entries.find(([name])=>name.endsWith('/build.log'))?.[0]||entries[0][0];}for(const [name] of entries){const label=name.split('/').pop();const node=button(label,()=>{ui.logKey=name;showLogs();},ui.logKey===name?'active':'');node.title=name;$('log-tabs').append(node);}$('log-output').textContent=ui.logs[ui.logKey]||'(empty log)';}
async function refreshSelected(){if(!ui.taskId){clearTask();return;}const task=await json('/api/catalog/'+ui.taskId);if(task.candidate!==ui.candidate){ui.taskId=null;clearTask();persist();return;}renderTask(task);ui.logs=await json(`/api/catalog/${ui.taskId}/logs`);showLogs();renderHistory();}
async function refresh(){if(ui.polling)return;ui.polling=true;try{const data=await json('/api/catalog');registeredRepos=data.candidates;updateLibrary();ui.tasks=data.tasks;if(linkedTask){const selected=ui.tasks.find(task=>task.task_id===linkedTask);if(selected){ui.taskId=selected.task_id;ui.candidate=selected.candidate;persist();}linkedTask=null;}ui.health=data.health;ui.token=data.token;if(!ui.catalog.some(entry=>entry.candidate===ui.candidate))ui.candidate=ui.catalog[0]?.candidate||'';if(ui.taskId&&!ui.tasks.some(task=>task.task_id===ui.taskId))ui.taskId=null;health();renderLibrary();renderHistory();await refreshSelected();}catch(e){error(e.message);}finally{ui.polling=false;}}
async function create(mode,source_task_id=null){ui.busy=true;error('');renderLibrary();try{const task=await post('create',{candidate:ui.candidate,mode,source_task_id});ui.taskId=task.task_id;ui.draftKey=null;ui.logKey=null;persist();await refreshSelected();}catch(e){error(e.message);}finally{ui.busy=false;await refresh();}}
$('generate-plan').onclick=()=>create('fresh');$('load-saved').onclick=()=>create('saved');
$('retry-plan').onclick=()=>create(ui.task.mode==='glove_fault'?'glove_fault':'saved',ui.task.task_id);
$('edit-plan-form').onsubmit=async event=>{event.preventDefault();error('');try{const draft=JSON.parse($('draft-json').value);await post(ui.taskId+'/plan',{draft,reason:$('edit-reason').value});await refreshSelected();}catch(e){error(e.message);}};
$('open-approval').onclick=()=>{const warning=runWarning(ui.task);
  $('approval-dialog').querySelector('h2').textContent=warning?'Run despite the plan error?':'Approve this run?';
  $('confirm-run').textContent=warning?'Run anyway':'Approve & run →';
  ui.approvalHash=ui.task.plan_hash;$('approval-summary').textContent=`${warning?warning.reason+' ':''}${ui.task.label} · ${ui.task.draft.steps.length} step(s) · ${ui.task.draft.expected_outputs.join(', ')}. ${ui.task.modifications?.length||0} recorded test/environment notes.`;const limits=ui.task.limits;$('approval-budget').textContent=`${limits.cpus} CPU · ${limits.memory_mb} MB · ${limits.timeout_seconds}s · ${limits.network==='none'?'runtime network off':limits.network}`;$('approval-error').textContent='';$('approval-dialog').showModal();};
$('close-approval').onclick=()=>$('approval-dialog').close();
async function decide(approve){$('confirm-run').disabled=true;$('return-plan').disabled=true;try{await post(ui.taskId+'/decision',{plan_hash:ui.approvalHash,reviewer:$('reviewer').value,note:$('review-note').value,approve});$('approval-dialog').close();await refresh();}catch(e){$('approval-error').textContent=e.message;}finally{$('confirm-run').disabled=false;$('return-plan').disabled=false;}}
$('approval-form').onsubmit=event=>{event.preventDefault();decide(true);};$('return-plan').onclick=()=>decide(false);
refresh();setInterval(refresh,3000);
