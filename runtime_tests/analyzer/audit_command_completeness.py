"""Recheck saved trials without overwriting their historical validation."""
import json
from pathlib import Path
from runtime_tests.analyzer.validate_pi_draft import evidence_pack, validate_draft, VALIDATION_RULE_VERSION

folder = Path(__file__).with_name('pi_drafts') / 'model-comparison-2026-10-09'
records = []
for path in sorted(folder.glob('school-*.json')):
    record = json.loads(path.read_text(encoding='utf-8'))
    output = record.get('agent_output')
    diagnostic_only = False
    if not isinstance(output, dict):
        raw = (record.get('stdout') or '').strip()
        if raw.startswith('```json\n') and raw.endswith('\n```'):
            try:
                output = json.loads(raw[8:-4])
                diagnostic_only = True
            except json.JSONDecodeError:
                continue
        else:
            continue
    pack = evidence_pack(Path(record['repository']), record['allowed_files'])
    if record.get('prompt_evidence_ids') is not None:
        pack['allowed_evidence_ids'] = set(record['prompt_evidence_ids'])
    updated = validate_draft(pack, output)
    records.append({'file': path.name, 'historical_validation': record['validation'],
                    'current_validation': updated, 'elapsed_seconds': record['elapsed_seconds'],
                    'approved_for_execution': False, 'diagnostic_only': diagnostic_only,
                    'claim_count': len(output.get('claims', [])),
                    'command_claim_count': sum(claim.get('type') == 'command' for claim in output.get('claims', []) if isinstance(claim, dict)),
                    'candidate_bounded_smoke_test': output.get('candidate_bounded_smoke_test')})
target = folder / 'command-completeness-reaudit.json'
target.write_text(json.dumps({'rule_version': VALIDATION_RULE_VERSION, 'records': records}, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
for row in records:
    print(json.dumps(row, ensure_ascii=False))
