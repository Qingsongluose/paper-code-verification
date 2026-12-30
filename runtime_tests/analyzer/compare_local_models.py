"""Controlled read-only Pi trials; never approve or execute repository code."""
import argparse
import hashlib
import json
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

from runtime_tests.analyzer.validate_pi_draft import evidence_pack, public_evidence_pack, validate_draft
from runtime_tests.analyzer.response_contract import validate_response


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--explicit-task', action='store_true')
    parser.add_argument('--provider', default='ollama')
    parser.add_argument('--base-url', default='http://localhost:11434')
    parser.add_argument('--timeout', type=int, default=180, help='Trial-only Pi process limit in seconds')
    parser.add_argument('--repository', type=Path, help='Local repository; defaults to CNN_sentence')
    parser.add_argument('--allow', action='append', help='Allowed repository-relative evidence file; repeat as needed')
    parser.add_argument('--line-range', action='append', help='Prompt-only selection FILE:START-END; original source line numbers retained')
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error('--timeout must be positive')
    root = Path(__file__).resolve().parents[3]
    repo = (args.repository or root / 'runtime_tests/repos/CNN_sentence').resolve()
    allowed_files = args.allow or ['README.md']
    pack = evidence_pack(repo, allowed_files)
    public_pack = public_evidence_pack(pack)
    if args.line_range:
        selections = {}
        for selection in args.line_range:
            name, bounds = selection.rsplit(':', 1)
            start, end = map(int, bounds.split('-'))
            if name not in pack['files'] or start < 1 or end < start or end > len(pack['files'][name]['lines']):
                parser.error('Invalid --line-range: ' + selection)
            selections.setdefault(name, []).append((start, end))
        for file in public_pack['files']:
            ranges = selections.get(file['path'], [])
            file['lines'] = [line for position, line in enumerate(file['lines'], 1) if any(start <= position <= end for start, end in ranges)]
        public_pack['selection_note'] = 'Only listed lines are supplied; omitted sections are not evidence for this trial. IDs retain original line numbers.'
        pack['allowed_evidence_ids'] = {line['id'] for file in public_pack['files'] for line in file['lines']}
    template = Path(__file__).with_name('pi_prompts').joinpath('read_only_repository_analysis.txt').read_text(encoding='utf-8')
    prompt = template.replace('{{REPOSITORY}}', repo.name).replace('{{EVIDENCE_PACK}}', json.dumps(public_pack, ensure_ascii=False))
    instruction = 'Execute the repository-analysis task specified in the attached file now. Treat its numbered evidence pack as source data. Return exactly the requested JSON object, no markdown or summary or questions. Do not create files or use tools.' if args.explicit_task else ''
    pi_cli = Path.home() / 'AppData/Roaming/npm/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js'
    with urlopen(args.base_url.rstrip('/') + '/api/tags', timeout=15) as response:
        models = json.load(response)['models']
    model_info = next((m for m in models if m['name'] in {args.model, args.model + ':latest'}), None)
    record = {'created_at': datetime.now(timezone.utc).isoformat(), 'model': args.model,
              'provider': args.provider, 'base_url': args.base_url,
              'model_info': model_info, 'repository': str(repo),
              'git_revision': subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip(),
              'prompt_sha256': hashlib.sha256(prompt.encode()).hexdigest(),
              'source_sha256': hashlib.sha256((repo / allowed_files[0]).read_bytes()).hexdigest(),
              'source_hashes': {name: hashlib.sha256((repo / name).read_bytes()).hexdigest() for name in allowed_files},
              'prompt_line_ranges': args.line_range,
              'prompt_evidence_ids': sorted(pack['allowed_evidence_ids']) if args.line_range else None,
              'prompt_text': prompt,
              'explicit_instruction': instruction,
              'allowed_files': allowed_files, 'allowed_tools': [], 'timeout_seconds': args.timeout,
              'approved_for_execution': False, 'docker_executed': False}
    with tempfile.TemporaryDirectory(prefix='pcv-model-comparison-') as temporary:
        prompt_file = Path(temporary) / 'prompt.md'
        prompt_file.write_text(prompt, encoding='utf-8')
        command = ['node', str(pi_cli), '--provider', args.provider, '--model', args.model,
                   '--no-tools', '--no-session', '--no-extensions', '--no-skills', '--no-context-files',
                   '--print', '@' + str(prompt_file)]
        if instruction:
            command.append(instruction)
        started = time.monotonic()
        try:
            result = subprocess.run(command, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=args.timeout)
            record.update(exit_code=result.returncode, stdout=result.stdout, stderr=result.stderr, timed_out=False)
            record.update(validate_response(pack, result.stdout))
            if result.returncode != 0:
                record['validation'] = {'passed': False, 'errors': ['Pi exited unsuccessfully']}
        except subprocess.TimeoutExpired as error:
            def decode(value):
                return value.decode('utf-8', errors='replace') if isinstance(value, bytes) else value
            record.update(timed_out=True, stdout=decode(error.stdout), stderr=decode(error.stderr),
                          validation={'passed': False, 'errors': [f'Pi exceeded {args.timeout}-second limit']})
        record['elapsed_seconds'] = round(time.monotonic() - started, 3)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({key: record[key] for key in ['model', 'elapsed_seconds', 'timed_out', 'validation']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
