"""Save read-only remote Ollama metadata through an existing SSH tunnel."""
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

base = 'http://127.0.0.1:11435'
model = 'pcv-kxsun-qwen36-27b-8k'
record = {'captured_at': datetime.now(timezone.utc).isoformat(), 'connection': 'Existing localhost SSH tunnel',
          'base_url': base, 'model': model, 'pi_version': '0.99.1', 'docker_executed': False}
for endpoint in ('version', 'tags', 'ps'):
    with urlopen(base + '/api/' + endpoint, timeout=15) as response:
        record[endpoint] = json.load(response)
request = Request(base + '/api/show', data=json.dumps({'model': model}).encode(), headers={'Content-Type': 'application/json'})
with urlopen(request, timeout=15) as response:
    info = json.load(response)
record['show'] = {key: info.get(key) for key in ('parameters', 'model_info', 'details', 'capabilities')}
folder = Path(__file__).with_name('pi_drafts') / 'model-comparison-2026-10-09'
folder.mkdir(parents=True, exist_ok=True)
(folder / 'school-environment-evidence.json').write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print(json.dumps({'version': record['version'], 'loaded_models': record['ps']}, ensure_ascii=False))
