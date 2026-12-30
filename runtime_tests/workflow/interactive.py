"""Review-gated local MVP: Pi evidence -> Make plan -> existing Docker runner.

No arbitrary URLs, shell scripts, package lists or host paths are accepted.
Environment selection is a deterministic policy, NOT an LLM finding.
"""
import hashlib
import json
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

from runtime_tests.analyzer.response_contract import validate_response
from runtime_tests.analyzer.validate_pi_draft import evidence_pack, public_evidence_pack
from runtime_tests.analyzer.profile_pi_events import EventAudit
from runtime_tests.analyzer.response_contract import parse_object
from runtime_tests.analyzer.repair_saved_trial import apply_corrections
from runtime_tests.runner.run_verification import find_docker
from runtime_tests.workflow.proposal import generate as generate_proposal, normalize_output_names, check as check_proposal, collect as collect_proposal

ROOT = Path(__file__).resolve().parents[2]
REPOS = ROOT.parent / 'runtime_tests/repos'
STORE = ROOT / 'runtime_tests/workflow/interactive_tasks'
LIMITS = dict(cpus=1, memory_mb=512, pids=128, network='none', timeout_seconds=180)
LOCK = threading.RLock()
WORKER = threading.Lock()  # one shared GPU analysis/build/run at a time
CANDIDATES = ('liblinear', 'fastText')
CATALOG_IDS = {'liblinear': 'PCV-01', 'fastText': 'PCV-04'}
TEMPLATE = ROOT / 'runtime_tests/analyzer/pi_prompts/read_only_repository_analysis.txt'


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def folder(task_id):
    if not re.fullmatch(r'PCV-UI-[0-9A-F]{8}', task_id):
        raise ValueError('Invalid task ID')
    return STORE / task_id


def load(task_id):
    with LOCK:
        return json.loads((folder(task_id) / 'task.json').read_text(encoding='utf-8'))


def update(task_id, **changes):
    with LOCK:
        task = load(task_id)
        if 'state' in changes:
            task['history'].append(dict(at=now(), state=changes['state']))
        task.update(changes, updated_at=now())
        write(folder(task_id) / 'task.json', task)
        return task


def tasks():
    with LOCK:
        return [json.loads(p.read_text(encoding='utf-8')) for p in sorted(STORE.glob('*/task.json'))]


def fingerprint(repo):
    """Bind approval to all build-context bytes, not just HEAD (dirty files matter)."""
    revision = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip()
    hashes = {}
    for path in sorted(repo.rglob('*')):
        relative = path.relative_to(repo)
        if '.git' in relative.parts:
            continue
        if path.is_symlink() or path.is_junction():
            raise ValueError('Symlinks/junctions are unsupported in this local MVP')
        if path.is_file():
            hashes[relative.as_posix()] = digest(path.read_bytes())
    return dict(revision=revision, files_sha256=hashes)


def start(candidate):
    if candidate not in CANDIDATES:
        raise ValueError('Select an onboarded local candidate: LIBLINEAR or fastText')
    if not WORKER.acquire(blocking=False):
        raise ValueError('Another analysis or run is active; wait before submitting')
    task_id = 'PCV-UI-' + uuid.uuid4().hex[:8].upper()
    repo = REPOS / candidate
    task = dict(task_id=task_id, candidate=candidate, repository=str(repo), state='analyzing',
                created_at=now(), updated_at=now(), history=[dict(at=now(), state='analyzing')],
                approval=None, plan=None, error=None)
    write(folder(task_id) / 'task.json', task)
    threading.Thread(target=analyze_worker, args=(task_id,), daemon=True).start()
    return task


def propose_again(task_id):
    """New review task reuses unchanged, validated analysis, never old approval."""
    previous=load(task_id)
    if previous['state'] not in ('completed','awaiting_review','plan_ready','blocked') or not previous.get('analysis',{}).get('validation',{}).get('passed'):
        raise ValueError('A finished, validated source analysis is required')
    if fingerprint(Path(previous['repository'])) != previous['source_snapshot']:
        raise ValueError('Source changed; run a fresh analysis')
    if not WORKER.acquire(blocking=False): raise ValueError('Another analysis or run is active')
    new_id='PCV-UI-'+uuid.uuid4().hex[:8].upper()
    task=dict(task_id=new_id,candidate=previous['candidate'],repository=previous['repository'],state='proposing',
        created_at=now(),updated_at=now(),history=[dict(at=now(),state='proposing')],approval=None,error=None,
        analysis=previous['analysis'],analysis_reused_from=task_id,source_snapshot=previous['source_snapshot'],
        plan=make_plan(Path(previous['repository']),previous['analysis']))
    write(folder(new_id)/'task.json',task)
    threading.Thread(target=proposal_worker,args=(new_id,),daemon=True).start()
    return task


def finish_proposal(task_id):
    task=load(task_id); repo=Path(task['repository']); plan=task['plan']
    proposal=generate_proposal(repo,folder(task_id),plan,validate_runtime,write)
    if fingerprint(repo)!=task['source_snapshot']: raise ValueError('Repository changed during proposal generation; resubmit')
    if proposal['validation']['passed']:
        draft=proposal['draft']
        plan.update(runtime_argv=draft['runtime_argv'],artifacts=draft['expected_outputs'],fixture=draft['fixture'],
            adaptation_reason=draft['adaptation_reason'],proposal_evidence=draft['evidence'],
            unresolved_items=plan['unresolved_items']+draft['unresolved_items'])
    else: plan['proposal_errors']=proposal['validation']['errors']
    update(task_id,state='awaiting_review',plan=plan,proposal=proposal)


def recheck_saved_proposal(task_id):
    task=load(task_id)
    if task['state']!='awaiting_review' or not task.get('proposal',{}).get('draft'):
        raise ValueError('A saved review-stage proposal is required')
    repo=Path(task['repository'])
    if fingerprint(repo)!=task['source_snapshot']: raise ValueError('Repository changed')
    original=task['proposal']; draft,changes=normalize_output_names(original['draft'])
    pack,_,_=collect_proposal(repo)
    plan=make_plan(repo,task['analysis'])
    errors=check_proposal(pack,repo,plan,draft,validate_runtime)
    proposal=dict(original,draft=draft,raw_draft=original['draft'],output_name_normalization=changes,validation=dict(passed=not errors,errors=errors),rechecked_at=now())
    write(folder(task_id)/'pi-proposal-rechecked.json',proposal)
    if errors: raise ValueError('; '.join(errors))
    plan.update(runtime_argv=draft['runtime_argv'],artifacts=draft['expected_outputs'],fixture=draft['fixture'],adaptation_reason=draft['adaptation_reason'],proposal_evidence=draft['evidence'],unresolved_items=plan['unresolved_items']+draft['unresolved_items'])
    return update(task_id,plan=plan,proposal=proposal)


def proposal_worker(task_id):
    try: finish_proposal(task_id)
    except Exception as error: update(task_id,state='needs_revision',error=str(error))
    finally: WORKER.release()


def pi_analyze(repo, directory):
    readme = next((name for name in ('README.md', 'README', 'README.rst') if (repo / name).is_file()), None)
    if readme is None or not (repo / 'Makefile').is_file():
        raise ValueError('MVP requires a README and a Makefile; no environment guess was executed')
    pack = evidence_pack(repo, [readme])
    public = public_evidence_pack(pack)
    # Small bounded excerpt; original IDs remain intact. Unknown sections cannot be cited.
    public['files'][0]['lines'] = public['files'][0]['lines'][:190]
    pack['allowed_evidence_ids'] = {line['id'] for line in public['files'][0]['lines']}
    template = TEMPLATE.read_text(encoding='utf-8')
    template = template.replace('4. If the allowed files do not show a safe bounded smoke test, return null for candidate_bounded_smoke_test.',
      '4. This is a SOURCE candidate for later human adaptation, not an executable approval. Copy one explicitly documented training command even when its input is a placeholder. List missing input and limits as unresolved. Return null only if no training command is explicitly documented. Never invent an adapted command.')
    prompt = template.replace('{{REPOSITORY}}', repo.name).replace('{{EVIDENCE_PACK}}', json.dumps(public))
    prompt += '\nScope: native Make build only. Do not include optional CMake or Python binding installation. List ONLY the make command in observed_install_or_build_commands; its command value must be make, WITHOUT the $ prompt. At most 4 claims and 4 unresolved items. Prefer a documented supervised training example if present. Input placeholders are allowed only as source candidates for human review; materials are independently checked BEFORE any execution.\n'
    (directory / 'prompt.md').write_text(prompt, encoding='utf-8')
    cli = Path.home() / 'AppData/Roaming/npm/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js'
    command = ['node', str(cli), '--provider', 'school-ollama', '--model', 'pcv-kxsun-qwen36-27b-8k',
               '--no-tools', '--no-session', '--no-extensions', '--no-skills', '--no-context-files',
               '--mode', 'json', '@' + str(directory / 'prompt.md'), 'Perform the task and return only its JSON object.']
    with urlopen('http://127.0.0.1:11435/api/tags', timeout=15) as response:
        model_info = next(model for model in json.load(response)['models'] if model['name'] in ('pcv-kxsun-qwen36-27b-8k','pcv-kxsun-qwen36-27b-8k:latest'))
    audit, started = EventAudit(), time.monotonic()
    with (directory / 'pi.stderr.log').open('wb') as stderr, (directory / 'pi.events.jsonl').open('wb') as log:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=stderr, cwd=repo)
        def consume():
            for line in process.stdout:
                log.write(line)
                log.flush()
                try:
                    audit.consume(json.loads(line), time.monotonic() - started)
                except ValueError:
                    pass
        reader = threading.Thread(target=consume)
        reader.start()
        try:
            process.wait(timeout=600)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=15)
        reader.join(timeout=10)
    message = audit.assistant_messages[-1] if audit.assistant_messages else {}
    raw = ''.join(b.get('text', '') for b in message.get('content', []) if b.get('type') == 'text')
    record = validate_response(pack, raw)
    if process.returncode or message.get('stopReason') != 'stop' or audit.tool_execution_count or audit.settled_seconds is None:
        record['validation'] = dict(passed=False, errors=['Pi did not finish cleanly'])
    record.update(raw_response=raw, elapsed_seconds=round(time.monotonic()-started, 3), prompt_sha256=digest(prompt.encode()),
                  allowed_files=[readme], prompt_evidence_ids=sorted(pack['allowed_evidence_ids']), model='pcv-kxsun-qwen36-27b-8k',
                  event_metrics=audit.summary(), allowed_tools=[], model_info=model_info, provider='school-ollama', timeout_seconds=600)
    record['source_hashes'] = {name: digest((repo / name).read_bytes()) for name in record['allowed_files']}
    write(directory / 'pi-analysis.json', record)
    if not record['validation']['passed']:
        update(directory.name, state='correcting')
    return repair_claims(repo, directory, record)


def repair_claims(repo, directory, record):
    """One bounded read-only correction; never alter unrelated commands or the raw trial."""
    if record['validation']['passed']:
        return record
    indices = {int(match.group(1)) for error in record['validation']['errors'] if (match := re.match(r'claims\[(\d+)\]', error))}
    if not indices or record.get('agent_output') is None:
        raise ValueError('Pi did not supply a repairable draft: '+ '; '.join(record['validation']['errors']))
    pack = evidence_pack(repo, record['allowed_files'])
    if any(digest((repo / name).read_bytes()) != sha for name, sha in record.get('source_hashes', {}).items()):
        raise ValueError('Source evidence changed before correction')
    pack['allowed_evidence_ids'] = set(record['prompt_evidence_ids'])
    evidence = [line for file in pack['files'].values() for line in file['lines'] if line['id'] in pack['allowed_evidence_ids']]
    prompt = 'Correct ONLY flagged claims. Return {"corrections":[{"index":N,"replacement":null or {"type":"...","value":"...","evidence_id":"...","evidence_quote":"..."},"reason":"..."}]}. Use null if source does not support the claim. No tools. value must occur verbatim in the quoted source line.\n'+json.dumps(dict(flagged_indices=sorted(indices),claims=record['agent_output']['claims'],errors=record['validation']['errors'],evidence=evidence))
    file = directory / 'repair-prompt.md'
    file.write_text(prompt, encoding='utf-8')
    cli = Path.home() / 'AppData/Roaming/npm/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js'
    start_time = time.monotonic()
    completed = subprocess.run(['node',str(cli),'--provider','school-ollama','--model',record['model'], '--no-tools','--no-session','--no-extensions','--no-skills','--no-context-files','--print','@'+str(file),'Return only the correction JSON.'],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=180)
    correction_record=dict(stdout=completed.stdout,stderr=completed.stderr,exit_code=completed.returncode,elapsed_seconds=round(time.monotonic()-start_time,3),timeout_seconds=180,allowed_indices=sorted(indices))
    write(directory / 'pi-repair.json', correction_record)
    if completed.returncode:
        raise ValueError('Correction process failed')
    corrections, _ = parse_object(completed.stdout)
    corrected = apply_corrections(record['agent_output'], corrections, indices)
    checked = validate_response(pack, json.dumps(corrected))
    record = dict(record, **checked, correction=correction_record, original_trial='pi-analysis.json')
    write(directory / 'pi-analysis-corrected.json', record)
    if not record['validation']['passed']:
        raise ValueError('Pi draft failed source checks: ' + '; '.join(record['validation']['errors']))
    return record


def make_plan(repo, record):
    draft = record['agent_output']
    if not any(item['command'] == 'make' for item in draft['observed_install_or_build_commands']):
        raise ValueError('No source-validated make command; manual investigation required')
    candidate = draft['candidate_bounded_smoke_test']
    if not candidate:
        raise ValueError('Pi supplied no candidate command; manual investigation required')
    return dict(policy='native-make-v1', base_image='debian:bookworm-slim', packages=['build-essential'],
                environment_reason='Application policy for a manually onboarded native Make project; not a Pi-verified dependency list.',
                workdir='/workspace/repository', build_argv=['make', '-j2'], source_command=candidate,
                suggested_argv=shlex.split(candidate['source_command']), resource_limits=LIMITS.copy(), build_timeout_seconds=600,
                unresolved_items=draft['unresolved_items'], required_review='Check inputs, executable, output paths and all unresolved items. Submit an adapted argv and expected outputs before approval.',
                verification_level='executability', warning='Small smoke test only. No paper metrics, review score or acceptance decision.')


def analyze_worker(task_id):
    try:
        task = load(task_id)
        repo = Path(task['repository'])
        before = fingerprint(repo)
        record = pi_analyze(repo, folder(task_id))
        if fingerprint(repo) != before:
            raise ValueError('Repository changed during analysis; resubmit')
        plan = make_plan(repo, record)
        update(task_id, state='proposing', analysis=record, source_snapshot=before, plan=plan)
        finish_proposal(task_id)
    except Exception as error:
        update(task_id, state='needs_revision', error=str(error))
    finally:
        WORKER.release()


def validate_runtime(repo, argv, artifacts, fixture):
    if not isinstance(argv, list) or not 2 <= len(argv) <= 40 or any(not isinstance(v, str) or not re.fullmatch(r'[A-Za-z0-9_./=:+-]{1,180}', v) for v in argv):
        raise ValueError('Use a JSON argv array of plain tokens; shell operators/variables are unsupported')
    executable = argv[0]
    if not re.fullmatch(r'\./[A-Za-z0-9_-]+', executable):
        raise ValueError('Executable must be a root-local binary such as ./train or ./fasttext')
    if any('..' in value or value.startswith('/') and not value.startswith('/evidence/') for value in argv[1:]):
        raise ValueError('Arguments must stay within the repository or /evidence')
    if not isinstance(artifacts, list) or not 1 <= len(artifacts) <= 5 or any(not isinstance(v, str) or not re.fullmatch(r'[A-Za-z0-9_-]+\.[A-Za-z0-9.]+', v) for v in artifacts):
        raise ValueError('Specify 1 to 5 plain expected output filenames')
    if fixture not in ('none', 'tiny-text-classification'):
        raise ValueError('Unsupported test fixture')
    if fixture == 'tiny-text-classification':
        if 'train.txt' not in argv:
            raise ValueError('Synthetic fixture supplies train.txt; command must use it')
    else:
        # Reject README placeholders and require a real root-local material for this MVP.
        inputs = [v for v in argv[1:] if (repo / v).is_file() and not v.startswith('/')]
        if not inputs:
            raise ValueError('No existing local input file was found; supply a supported fixture or correct the input')
    return argv


def prepare(task_id, argv, artifacts, fixture, reason):
    with LOCK:
        task = load(task_id)
        if task['state'] not in ('awaiting_review', 'plan_ready', 'blocked'):
            raise ValueError('A validated Pi analysis is required first')
        if not str(reason).strip():
            raise ValueError('Explain the runtime adaptation and test scope')
        repo = Path(task['repository'])
        validate_runtime(repo, argv, artifacts, fixture)
        source_executable = task['plan']['suggested_argv'][0].removeprefix('./')
        if argv[0].removeprefix('./') != source_executable:
            raise ValueError('Adaptation must keep the Pi source-command executable; revise the analysis rather than substitute another program')
        if not any(token.startswith('/evidence/') for token in argv[1:]):
            raise ValueError('Explicitly direct output into /evidence so container cleanup cannot discard it')
        if fingerprint(repo) != task['source_snapshot']:
            raise ValueError('Repository changed after analysis; resubmit')
        plan = dict(task['plan'], runtime_argv=argv, artifacts=artifacts, fixture=fixture, adaptation_reason=reason)
        dockerfile = 'FROM debian:bookworm-slim\nRUN apt-get update && apt-get install -y --no-install-recommends build-essential && rm -rf /var/lib/apt/lists/*\nWORKDIR /workspace/repository\nCOPY . .\nRUN make -j2\n'
        plan['source_modifications'] = []
        if fixture == 'tiny-text-classification':
            rows = ['__label__positive good nice happy', '__label__negative bad sad awful'] * 4
            dockerfile += 'RUN printf ' + shlex.quote('\\n'.join(rows)+'\\n') + ' > train.txt\n'
        plan['dockerfile_text'] = dockerfile
        plan_hash = digest(json.dumps(plan, sort_keys=True).encode())
        write(folder(task_id) / 'plan.json', plan)
        (folder(task_id) / 'Dockerfile').write_text(dockerfile, encoding='utf-8')
        return update(task_id, state='plan_ready', plan=plan, plan_hash=plan_hash, approval=None, error=None)


def decide(task_id, plan_hash, reviewer, note, approve):
    with LOCK:
        task = load(task_id)
        if task['state'] != 'plan_ready' or task.get('plan_hash') != plan_hash:
            raise ValueError('Review the latest plan before deciding')
        if not str(reviewer).strip() or not str(note).strip():
            raise ValueError('Reviewer and decision note are required')
        if not approve:
            return update(task_id, state='awaiting_review', approval=None, review_note=note)
        if fingerprint(Path(task['repository'])) != task['source_snapshot']:
            raise ValueError('Repository changed after plan preparation; resubmit')
        if not WORKER.acquire(blocking=False):
            raise ValueError('Another analysis or run is active')
        update(task_id, state='queued', approval=dict(reviewer=reviewer, note=note, plan_hash=plan_hash, at=now()))
        threading.Thread(target=execute_worker, args=(task_id,), daemon=True).start()
        return load(task_id)


def execute_worker(task_id):
    try:
        task = load(task_id)
        directory = folder(task_id)
        plan = json.loads((directory / 'plan.json').read_text(encoding='utf-8'))
        if digest(json.dumps(plan, sort_keys=True).encode()) != task['approval']['plan_hash']:
            raise ValueError('Approved plan changed')
        if (directory / 'Dockerfile').read_text(encoding='utf-8') != plan['dockerfile_text']:
            raise ValueError('Dockerfile changed after approval')
        repo = Path(task['repository'])
        if fingerprint(repo) != task['source_snapshot']:
            raise ValueError('Source changed after approval')
        # Freeze build context, then verify copied bytes against the approved snapshot.
        attempt = uuid.uuid4().hex[:8]
        execution_dockerfile = directory / ('Dockerfile-' + attempt)
        execution_dockerfile.write_text(plan['dockerfile_text'], encoding='utf-8')
        snapshot = directory / ('repository-' + attempt)
        shutil.copytree(repo, snapshot, ignore=shutil.ignore_patterns('.git'))
        copied = {p.relative_to(snapshot).as_posix(): digest(p.read_bytes()) for p in snapshot.rglob('*') if p.is_file()}
        if copied != task['source_snapshot']['files_sha256']:
            raise ValueError('Source changed while copying build context')
        # Runner checks Git revision: a minimal private Git metadata copy preserves the pinned commit.
        shutil.copytree(repo / '.git', snapshot / '.git')
        subprocess.run([str(find_docker()), 'info'], capture_output=True, timeout=15, check=True)
        config = dict(paper_code_id=CATALOG_IDS[task['candidate']], project=task['candidate'], repository_path=str(snapshot),
                      repository_url=subprocess.check_output(['git', '-C', str(repo), 'remote', 'get-url', 'origin'], text=True).strip(),
                      revision=task['source_snapshot']['revision'], dockerfile=str(execution_dockerfile), image='capstone-'+task_id.lower()+':reviewed',
                      base_image=plan['base_image'], dependencies=plan['packages'], resource_limits=plan['resource_limits'],
                      build_timeout_seconds=plan['build_timeout_seconds'], container_command=shlex.join(plan['runtime_argv']), stdout_checks=[],
                      required_artifacts=[dict(name=v, observation='Human-reviewed smoke-test output; nonempty check only') for v in plan['artifacts']],
                      modifications=plan.get('source_modifications', []) + [dict(kind='test_scope', description=plan['adaptation_reason'])] + ([dict(kind='test_material', description='Eight synthetic labelled text rows; NOT original paper data')] if plan['fixture'] != 'none' else []))
        config_path = directory / ('runner-config-' + attempt + '.json')
        write(config_path, config)
        update(task_id, state='building', execution_config=config)
        runner = ROOT / 'runtime_tests/runner/run_verification.py'
        evidence = directory / 'runs'
        stdout_file = directory / ('runner-' + attempt + '.stdout.log')
        stderr_file = directory / ('runner-' + attempt + '.stderr.log')
        with stdout_file.open('w') as stdout, stderr_file.open('w') as stderr:
            process = subprocess.Popen([sys.executable, str(runner), '--config', str(config_path), '--output-root', str(evidence), '--no-index'], stdout=stdout, stderr=stderr, cwd=ROOT)
            deadline = time.monotonic()+850
            while process.poll() is None:
                if list(evidence.glob('*/stdout.log')) and load(task_id)['state'] == 'building':
                    update(task_id, state='running')
                if time.monotonic() > deadline:
                    process.kill()
                    raise TimeoutError('Runner controller exceeded 850 seconds; inspect logs')
                time.sleep(0.3)
        if process.returncode not in (0, 2):
            raise ValueError('Runner failed before a validated result: '+stderr_file.read_text()[-2000:])
        summary = json.loads(stdout_file.read_text())
        result_path = Path(summary['result']).resolve()
        if evidence.resolve() not in result_path.parents:
            raise ValueError('Runner declared a result outside the task evidence folder')
        result = json.loads(result_path.read_text(encoding='utf-8'))
        update(task_id, state='completed', result=result, result_path=str(result_path), runner_exit_code=process.returncode)
    except Exception as error:
        update(task_id, state='blocked', error=str(error))
    finally:
        WORKER.release()


def logs(task_id):
    directory = folder(task_id)
    # Explicit read-only allowlist. No caller-supplied filesystem path.
    files = list(directory.glob('runs/*/*.log')) + list(directory.glob('runner*.log')) + list(directory.glob('pi.stderr.log'))
    return {p.relative_to(directory).as_posix(): p.read_text(encoding='utf-8', errors='replace')[-24000:] for p in files}


def artifact(task_id, name):
    task = load(task_id)
    if task['state'] != 'completed' or name not in {item['name'] for item in task['result']['outputs']}:
        raise ValueError('Only recorded outputs from completed tasks are downloadable')
    root = Path(task['result_path']).parent / 'artifacts'
    path = (root / name).resolve(strict=True)
    if root.resolve() not in path.parents or path.is_symlink():
        raise ValueError('Output path escaped evidence directory')
    if digest(path.read_bytes()) != next(item['sha256'] for item in task['result']['outputs'] if item['name'] == name):
        raise ValueError('Output changed since verification')
    return path
