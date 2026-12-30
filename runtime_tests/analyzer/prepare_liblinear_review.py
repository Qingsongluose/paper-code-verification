"""Prepare a review bundle; never impersonate human approval or run Docker."""
import argparse
import hashlib
import json
from pathlib import Path
from runtime_tests.analyzer.response_contract import validate_response
from runtime_tests.analyzer.validate_pi_draft import evidence_pack
from runtime_tests.workflow.workflow import create_task, analyze_task, attach_pi_draft, checked_config


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repair', type=Path, required=True)
    parser.add_argument('--output-directory', type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[3]
    repair = json.loads(args.repair.read_text(encoding='utf-8'))
    original = json.loads(Path(repair['original_trial']).read_text(encoding='utf-8'))
    repo = Path(original['repository'])
    pack = evidence_pack(repo, original['allowed_files'])
    if original.get('prompt_evidence_ids'):
        pack['allowed_evidence_ids'] = set(original['prompt_evidence_ids'])
    for name, digest in original['source_hashes'].items():
        if hashlib.sha256((repo / name).read_bytes()).hexdigest() != digest:
            raise ValueError('Original evidence changed; review cannot be prepared')
    checked = validate_response(pack, json.dumps(repair['final_check']['agent_output']))
    if not checked['validation']['passed']:
        raise ValueError('Repaired draft failed fresh evidence validation')
    folder = args.output_directory
    folder.mkdir(parents=True, exist_ok=False)
    draft = folder / 'source_checked_draft.json'
    draft.write_text(json.dumps(checked['agent_output'], ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    store = folder / 'tasks.json'
    task = create_task(repo, 'LIBLINEAR', store)
    task = analyze_task(task['task_id'], store)
    task = attach_pi_draft(task['task_id'], draft, original['allowed_files'], store)
    config_path, config = checked_config(task, root / 'workflow/runtime_tests/runner/configs/PCV-01.json')
    bundle = {'task_id': task['task_id'], 'task_store': str(store.resolve()), 'state': task['state'],
              'approval': None, 'docker_executed': False, 'source_validation': checked['validation'],
              'source_scope': 'Original prompt README lines 1-90 only; corrected claim citation freshly checked.',
              'execution_config': str(config_path), 'config_sha256': hashlib.sha256(config_path.read_bytes()).hexdigest(),
              'container_command': config['container_command'], 'limits': config['resource_limits'],
              'review_note': 'Existing manually prepared train+predict plan, not automatically generated from Pi. Needs explicit human confirmation; no approval fabricated.'}
    (folder / 'review_bundle.json').write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(bundle, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
