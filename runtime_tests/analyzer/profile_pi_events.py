"""Time a real Pi JSON event stream using a saved, unchanged analysis prompt."""
import argparse
import hashlib
import json
import os
import subprocess
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen
from runtime_tests.analyzer.response_contract import validate_response
from runtime_tests.analyzer.validate_pi_draft import evidence_pack


class EventAudit:
    def __init__(self):
        self.events = []
        self.assistant_messages = []
        self.first_event_seconds = None
        self.first_thinking_seconds = None
        self.first_text_seconds = None
        self.last_thinking_seconds = None
        self.last_text_seconds = None
        self.settled_seconds = None
        self.tool_execution_count = 0

    def consume(self, event, elapsed):
        self.events.append({'elapsed_seconds': elapsed, 'event': event})
        if self.first_event_seconds is None:
            self.first_event_seconds = elapsed
        if event.get('type') == 'message_update':
            delta = event.get('assistantMessageEvent', {})
            kind = delta.get('type')
            if delta.get('delta') and kind in ('thinking_delta', 'text_delta'):
                label = 'thinking' if kind == 'thinking_delta' else 'text'
                if getattr(self, f'first_{label}_seconds') is None:
                    setattr(self, f'first_{label}_seconds', elapsed)
                setattr(self, f'last_{label}_seconds', elapsed)
        if event.get('type') == 'message_end' and event.get('message', {}).get('role') == 'assistant':
            self.assistant_messages.append(event['message'])
        if event.get('type') == 'agent_settled':
            self.settled_seconds = elapsed
        if event.get('type') == 'tool_execution_start':
            self.tool_execution_count += 1

    def summary(self):
        result = {key: getattr(self, key) for key in ('first_event_seconds', 'first_thinking_seconds',
                  'first_text_seconds', 'last_thinking_seconds', 'last_text_seconds', 'settled_seconds', 'tool_execution_count')}
        result['assistant_message_count'] = len(self.assistant_messages)
        result['messages'] = [{'usage': m.get('usage'), 'stop_reason': m.get('stopReason'),
                               'thinking_characters': sum(len(b.get('thinking', '')) for b in m.get('content', []) if b.get('type') == 'thinking'),
                               'text_characters': sum(len(b.get('text', '')) for b in m.get('content', []) if b.get('type') == 'text')}
                              for m in self.assistant_messages]
        result['thinking_interval_seconds'] = round(self.last_thinking_seconds - self.first_thinking_seconds, 3) if self.first_thinking_seconds is not None else None
        result['text_interval_seconds'] = round(self.last_text_seconds - self.first_text_seconds, 3) if self.first_text_seconds is not None else None
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-trial', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--timeout', type=int, default=600)
    parser.add_argument('--thinking-off', action='store_true', help='Trial-only Pi config maps off to Ollama reasoning_effort=none; no permanent settings changes')
    args = parser.parse_args()
    if args.output.exists() or args.timeout <= 0:
        parser.error('Use a new output and positive timeout')
    old = json.loads(args.source_trial.read_text(encoding='utf-8'))
    pack = evidence_pack(Path(old['repository']), old['allowed_files'])
    if old.get('prompt_evidence_ids'):
        pack['allowed_evidence_ids'] = set(old['prompt_evidence_ids'])
    for name, digest in old['source_hashes'].items():
        if hashlib.sha256((Path(old['repository']) / name).read_bytes()).hexdigest() != digest:
            raise ValueError('Source file changed since reference trial')
    prompt = old['prompt_text']
    if hashlib.sha256(prompt.encode()).hexdigest() != old['prompt_sha256']:
        raise ValueError('Saved prompt hash mismatch')
    with urlopen(old['base_url'].rstrip('/') + '/api/tags', timeout=15) as response:
        tags = json.load(response)
    current_model = next(m for m in tags['models'] if m['name'] in (old['model'], old['model'] + ':latest'))
    if current_model['digest'] != old['model_info']['digest']:
        raise ValueError('School model digest changed; cannot perform unchanged-model trial')
    revision = subprocess.check_output(['git', '-C', old['repository'], 'rev-parse', 'HEAD'], text=True).strip()
    if revision != old['git_revision']:
        raise ValueError('Repository revision changed since reference trial')
    with urlopen(old['base_url'].rstrip('/') + '/api/ps', timeout=15) as response:
        model_state_before = json.load(response)
    audit = EventAudit()
    errors, stderr, raw_lines = [], [], []
    args.output.parent.mkdir(parents=True, exist_ok=True)
    record = {'created_at': datetime.now(timezone.utc).isoformat(), 'reference_trial': str(args.source_trial.resolve()),
              'prompt_sha256': old['prompt_sha256'], 'prompt_text': prompt, 'explicit_instruction': old['explicit_instruction'],
              'repository': old['repository'], 'allowed_files': old['allowed_files'], 'source_hashes': old['source_hashes'],
              'git_revision': revision, 'server_model_state_before': model_state_before,
              'prompt_evidence_ids': old.get('prompt_evidence_ids'), 'model': old['model'], 'model_info': current_model,
              'provider': old['provider'], 'base_url': old['base_url'], 'allowed_tools': [],
              'transport_mode': 'pi_json_events', 'timeout_seconds': args.timeout,
              'thinking_control': 'reasoning_effort=none via temporary model mapping' if args.thinking_off else 'unchanged provider configuration',
              'approved_for_execution': False, 'docker_executed': False}
    started = time.monotonic()
    def save():
        record.update(elapsed_seconds=round(time.monotonic() - started, 3), event_metrics=audit.summary(), event_errors=errors)
        args.output.write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    with tempfile.TemporaryDirectory(prefix='pcv-pi-profile-') as temp:
        file = Path(temp) / 'prompt.md'
        file.write_text(prompt, encoding='utf-8')
        cli = Path.home() / 'AppData/Roaming/npm/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js'
        command = ['node', str(cli), '--provider', old['provider'], '--model', old['model'],
                   '--no-tools', '--no-session', '--no-extensions', '--no-skills', '--no-context-files',
                   '--mode', 'json', '@' + str(file)]
        if old.get('explicit_instruction'):
            command.append(old['explicit_instruction'])
        environment = os.environ.copy()
        if args.thinking_off:
            original_config = json.loads((Path.home() / '.pi/agent/models.json').read_text(encoding='utf-8'))
            provider = original_config['providers'][old['provider']]
            selected = next(model for model in provider['models'] if model['id'] == old['model'])
            selected.update(reasoning=True, thinkingLevelMap={'off': 'none'})
            selected.setdefault('compat', {})['supportsReasoningEffort'] = True
            provider['models'] = [selected]
            isolated = Path(temp) / 'agent'
            isolated.mkdir()
            (isolated / 'models.json').write_text(json.dumps({'providers': {old['provider']: provider}}), encoding='utf-8')
            environment['PI_CODING_AGENT_DIR'] = str(isolated)
            command.extend(['--thinking', 'off'])
            record['temporary_model_overrides'] = {'reasoning': True, 'thinkingLevelMap': {'off': 'none'},
                                                   'compat': {'supportsReasoningEffort': True}}
        record['cli_flags'] = command[2:]
        save()
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=environment)
        def read_stdout():
            with args.output.with_suffix('.events.jsonl').open('w', encoding='utf-8') as log:
                for line in process.stdout:
                    decoded = line.decode('utf-8', errors='replace')
                    raw_lines.append(decoded)
                    elapsed = round(time.monotonic() - started, 3)
                    try:
                        event = json.loads(decoded)
                        if not isinstance(event, dict):
                            raise ValueError('Pi event is not an object')
                        audit.consume(event, elapsed)
                        log.write(json.dumps({'elapsed_seconds': elapsed, 'event': event}, ensure_ascii=False) + '\n')
                    except ValueError as error:
                        errors.append({'elapsed_seconds': elapsed, 'error': str(error), 'raw': decoded})
                    log.flush()
        def read_stderr():
            for line in process.stderr:
                stderr.append(line.decode('utf-8', errors='replace'))
        threads = [threading.Thread(target=read_stdout), threading.Thread(target=read_stderr)]
        for thread in threads:
            thread.start()
        deadline = started + args.timeout
        last_progress = started
        timed_out = False
        while process.poll() is None:
            now = time.monotonic()
            if now >= deadline:
                process.kill()
                timed_out = True
                break
            if now - last_progress >= 30:
                save()
                print(json.dumps({'elapsed_seconds': record['elapsed_seconds'], 'first_thinking_seconds': audit.first_thinking_seconds,
                                  'first_text_seconds': audit.first_text_seconds}, ensure_ascii=False), flush=True)
                last_progress = now
            time.sleep(0.1)
        process.wait()
        for thread in threads:
            thread.join(timeout=10)
        final_message = audit.assistant_messages[-1] if audit.assistant_messages else {}
        raw_response = ''.join(b.get('text', '') for b in final_message.get('content', []) if b.get('type') == 'text')
        record.update(exit_code=process.returncode, timed_out=timed_out, stderr=''.join(stderr),
                      stdout=''.join(raw_lines), raw_response=raw_response)
        record.update(validate_response(pack, raw_response))
        if timed_out or process.returncode or errors or audit.settled_seconds is None or audit.tool_execution_count or final_message.get('stopReason') != 'stop':
            record['validation'] = {'passed': False, 'errors': ['Pi stream did not finish cleanly; inspect event_metrics, stop reason, timeout and errors']}
        save()
    print(json.dumps({'output': str(args.output), 'elapsed_seconds': record['elapsed_seconds'], 'event_metrics': record['event_metrics'],
                      'validation': record['validation']}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
