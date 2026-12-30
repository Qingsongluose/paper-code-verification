"""Native Ollama diagnostic; not a Pi trial and not an approval."""
import argparse
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    source = Path(__file__).resolve().parents[3] / 'runtime_tests/repos/liblinear/README'
    lines = source.read_text(encoding='utf-8').splitlines()
    records = []
    model = 'pcv-kxsun-qwen36-27b-8k'
    for count in (30, 90):
        prompt = 'Extract explicitly documented single-line build or run commands only. Return JSON {"commands":[]}; no invented commands.\n' + '\n'.join(lines[:count])
        payload = {'model': model, 'messages': [{'role': 'user', 'content': prompt}],
                   'stream': True, 'think': False, 'format': 'json', 'keep_alive': '2m',
                   'options': {'num_ctx': 8192, 'num_predict': 512, 'temperature': 0, 'seed': 42}}
        started = time.monotonic()
        item = {'source_lines': [1, count], 'prompt': prompt, 'settings': {k: v for k, v in payload.items() if k != 'messages'},
                'prompt_sha256': hashlib.sha256(prompt.encode()).hexdigest(), 'content': '', 'first_content_seconds': None}
        try:
            request = Request('http://127.0.0.1:11435/api/chat', data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json'})
            with urlopen(request, timeout=120) as response:
                for line in response:
                    event = json.loads(line)
                    content = event.get('message', {}).get('content', '')
                    if content and item['first_content_seconds'] is None:
                        item['first_content_seconds'] = round(time.monotonic() - started, 3)
                    item['content'] += content
                    if event.get('done'):
                        item['server_metrics'] = {key: event.get(key) for key in ('done_reason', 'total_duration', 'load_duration', 'prompt_eval_count', 'prompt_eval_duration', 'eval_count', 'eval_duration')}
                        metrics = item['server_metrics']
                        duration = metrics.get('eval_duration') or 0
                        item['output_tokens_per_second'] = round(metrics['eval_count'] / (duration / 1e9), 3) if duration and metrics.get('eval_count') else None
        except (OSError, ValueError) as error:
            item['error'] = str(error)
        item['client_elapsed_seconds'] = round(time.monotonic() - started, 3)
        records.append(item)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps({'created_at': datetime.now(timezone.utc).isoformat(), 'kind': 'native_api_diagnostic_not_pi',
                                          'approved_for_execution': False, 'docker_executed': False, 'records': records}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps({k: v for k, v in item.items() if k not in ('prompt', 'content', 'settings')}, ensure_ascii=False), flush=True)
    # Release only the dedicated project alias, never stop the shared service.
    request = Request('http://127.0.0.1:11435/api/generate', data=json.dumps({'model': model, 'keep_alive': 0}).encode(), headers={'Content-Type': 'application/json'})
    with urlopen(request, timeout=30) as response:
        response.read()


if __name__ == '__main__':
    main()
