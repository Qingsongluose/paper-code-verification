"""Recheck a saved response; ask read-only Pi for targeted claim corrections only."""
import argparse
import copy
import hashlib
import json
import re
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from runtime_tests.analyzer.response_contract import parse_object, validate_response
from runtime_tests.analyzer.validate_pi_draft import evidence_pack


def apply_corrections(draft, corrections, allowed_indices):
    if set(corrections) != {'corrections'} or not isinstance(corrections['corrections'], list):
        raise ValueError('Expected corrections array only')
    output = copy.deepcopy(draft)
    changed = set()
    removals = []
    for item in corrections['corrections']:
        if not isinstance(item, dict) or set(item) != {'index', 'replacement', 'reason'}:
            raise ValueError('Each correction requires index, replacement, reason')
        index = item['index']
        if type(index) is not int or index not in allowed_indices or index in changed:
            raise ValueError('Correction may only target a flagged claim once')
        if not isinstance(item['reason'], str) or not item['reason'].strip():
            raise ValueError('Correction reason is required')
        replacement = item['replacement']
        if replacement is not None and (not isinstance(replacement, dict) or set(replacement) != {'type', 'value', 'evidence_id', 'evidence_quote'}):
            raise ValueError('Replacement must be a complete claim or null')
        changed.add(index)
        if replacement is None:
            removals.append(index)
            output['unresolved_items'].append(f"Removed unsupported claim {index}: {item['reason']}")
        else:
            output['claims'][index] = replacement
    for index in sorted(removals, reverse=True):
        del output['claims'][index]
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--trial', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--max-retries', type=int, choices=[0, 1, 2], default=2)
    parser.add_argument('--timeout', type=int, default=600)
    args = parser.parse_args()
    if args.output.resolve() == args.trial.resolve() or args.output.exists():
        parser.error('Output must be a new file; preserve original trial')
    old = json.loads(args.trial.read_text(encoding='utf-8'))
    pack = evidence_pack(Path(old['repository']), old['allowed_files'])
    if old.get('prompt_evidence_ids'):
        pack['allowed_evidence_ids'] = set(old['prompt_evidence_ids'])
    for name, digest in old['source_hashes'].items():
        if hashlib.sha256((Path(old['repository']) / name).read_bytes()).hexdigest() != digest:
            raise ValueError('Evidence changed since original trial')
    checked = validate_response(pack, old.get('stdout') or '')
    record = {'created_at': datetime.now(timezone.utc).isoformat(), 'original_trial': str(args.trial.resolve()),
              'original_sha256': hashlib.sha256(args.trial.read_bytes()).hexdigest(),
              'initial_check': checked, 'attempts': [], 'approved_for_execution': False, 'docker_executed': False}
    def save():
        record['final_check'] = checked
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    save()
    for attempt in range(args.max_retries):
        if checked['validation']['passed'] or checked['agent_output'] is None:
            break
        indices = {int(match.group(1)) for error in checked['validation']['errors'] if (match := re.match(r'claims\[(\d+)\]', error))}
        if not indices:
            break  # Do not silently regenerate unrelated fields or malformed responses.
        evidence = [line for file in pack['files'].values() for line in file['lines']
                    if not pack.get('allowed_evidence_ids') or line['id'] in pack['allowed_evidence_ids']]
        prompt = ('Correct only the flagged claims using the numbered source below. Do not run commands, use tools, or create files. '
                  'Return exactly one JSON object {"corrections":[{"index":N,"replacement":{type,value,evidence_id,evidence_quote} or null,"reason":"..."}]}. '
                  'Only the listed indices may change. value must be an exact substring of evidence_quote; quote the exact source line. '
                  'If unsupported, use null and explain why. Preserve complete commands.\n' +
                  json.dumps({'flagged_indices': sorted(indices), 'errors': checked['validation']['errors'],
                              'claims': checked['agent_output']['claims'], 'evidence': evidence}, ensure_ascii=False))
        cli = Path.home() / 'AppData/Roaming/npm/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js'
        item = {'attempt': attempt + 1, 'prompt': prompt, 'timeout_seconds': args.timeout, 'allowed_tools': [],
                'provider': old['provider'], 'model': old['model']}
        started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix='pcv-targeted-repair-') as temp:
            file = Path(temp) / 'prompt.md'
            file.write_text(prompt, encoding='utf-8')
            try:
                result = subprocess.run(['node', str(cli), '--provider', old['provider'], '--model', old['model'],
                                         '--no-tools', '--no-session', '--no-extensions', '--no-skills', '--no-context-files',
                                         '--print', '@' + str(file), 'Perform the attached correction task now. Return only its JSON object.'],
                                        capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=args.timeout)
                item.update(stdout=result.stdout, stderr=result.stderr, exit_code=result.returncode)
                if result.returncode:
                    raise ValueError('Pi exited unsuccessfully')
                corrections, metadata = parse_object(result.stdout)
                revised = apply_corrections(checked['agent_output'], corrections, indices)
                checked = validate_response(pack, json.dumps(revised, ensure_ascii=False))
                item.update(corrections=corrections, normalization=metadata, validation=checked['validation'])
            except (ValueError, subprocess.TimeoutExpired) as error:
                item['error'] = str(error)
                if isinstance(error, subprocess.TimeoutExpired):
                    item['timed_out'] = True
                    item['stdout'] = (error.stdout or b'').decode('utf-8', errors='replace') if isinstance(error.stdout, bytes) else error.stdout
        item['elapsed_seconds'] = round(time.monotonic() - started, 3)
        record['attempts'].append(item)
        save()
        print(json.dumps({'attempt': item['attempt'], 'seconds': item['elapsed_seconds'], 'validation': checked['validation']}, ensure_ascii=False), flush=True)
    print(json.dumps({'output': str(args.output), 'validation': checked['validation']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
