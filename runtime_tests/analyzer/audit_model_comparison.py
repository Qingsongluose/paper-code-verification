"""Diagnostic inspection only; fenced JSON is never promoted to approval."""
import json
import subprocess
from pathlib import Path
from urllib.request import urlopen
from runtime_tests.analyzer.validate_pi_draft import evidence_pack, validate_draft

root = Path(__file__).resolve().parents[3]
folder = Path(__file__).with_name('pi_drafts') / 'model-comparison-2026-10-09'
pack = evidence_pack(root / 'runtime_tests/repos/CNN_sentence', ['README.md'])
rows = []
for path in sorted(folder.glob('*trial1.json')):
    record = json.loads(path.read_text(encoding='utf-8'))
    raw = record.get('stdout', '').strip()
    diagnostic = None
    if raw.startswith('```json\n') and raw.endswith('\n```'):
        try:
            diagnostic = validate_draft(pack, json.loads(raw[8:-4]))
        except json.JSONDecodeError:
            pass
    rows.append({'file': path.name, 'model': record['model'], 'elapsed_seconds': record['elapsed_seconds'],
                 'strict_validation': record['validation'], 'fenced_json_diagnostic_only': diagnostic,
                 'explicit_instruction': record.get('explicit_instruction'), 'prompt_sha256': record['prompt_sha256'],
                 'approved_for_execution': False})
target = folder / 'comparison-audit.json'
target.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
with urlopen('http://localhost:11434/api/tags', timeout=15) as response:
    tags = json.load(response)
environment = {'ollama_model_tags': tags, 'controlled_parameters': {'num_ctx': 8192, 'num_predict': 4096, 'temperature': 0, 'seed': 42},
               'gpu_inventory': subprocess.check_output(['nvidia-smi', '--query-gpu=name,memory.total', '--format=csv'], text=True),
               'pi_version': '0.99.1', 'ollama_version': '0.35.1'}
log = Path.home() / 'AppData/Local/Ollama/server.log'
environment['relevant_server_log_lines'] = [line for line in log.read_text(encoding='utf-8', errors='replace').splitlines()
    if any(term in line for term in ('n_ctx_slot =', 'slot context shift', 'truncated =', 'CUDA0 model buffer', 'offloaded', 'tg ='))]
(folder / 'environment-evidence.json').write_text(json.dumps(environment, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
for row in rows:
    print(json.dumps(row, ensure_ascii=False))
