"""Replay saved fastText commands with isolated, schema-validated evidence."""
import argparse
import copy
import json
import math
import struct
import subprocess
import sys
from pathlib import Path

from runtime_tests.runner.run_verification import find_docker

ROOT = Path(__file__).resolve().parents[2]
WORKSPACE = ROOT.parent
SAVED = ROOT / 'runtime_tests/workflow/interactive_tasks/seven-catalog-2026-10-22/PCV-04'
DEFAULT_OUTPUT = ROOT / 'runtime_tests/workflow/interactive_tasks/fasttext-initialization-2026-11-04'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def changed_option(command, flag, value):
    parts = command.split()
    if flag in parts:
        index = parts.index(flag)
        if value is None:
            del parts[index:index + 2]
        else:
            parts[index + 1] = str(value)
    elif value is not None:
        parts.extend([flag, str(value)])
    return ' '.join(parts)


def check_outputs(result_path, expected_dim):
    directory = result_path.parent / 'artifacts'
    checks = []
    for path in sorted(directory.iterdir()):
        if path.suffix == '.vec':
            lines = path.read_text().splitlines()
            if not lines:
                checks.append(dict(file=path.name, passed=False, error='Empty vector file'))
                continue
            header = [int(x) for x in lines[0].split()]
            rows = [line.split() for line in lines[1:]]
            valid = header[1] == expected_dim and len(rows) == header[0] and all(
                len(row) == expected_dim + 1 and all(math.isfinite(float(x)) for x in row[1:])
                for row in rows)
            checks.append(dict(file=path.name, passed=valid, rows=len(rows), header=header))
        if path.suffix == '.bin':
            with path.open('rb') as handle:
                raw_header = handle.read(8)
            if len(raw_header) != 8:
                checks.append(dict(file=path.name, passed=False, error='Binary file shorter than its header'))
                continue
            header = list(struct.unpack('<ii', raw_header))
            checks.append(dict(file=path.name, passed=header == [793712314, 12], header=header))
    return checks


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--phase', choices=['baseline', 'patched'], required=True)
    parser.add_argument('--image', help='Required patched image tag for patched phase')
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    phase_dir = args.output / args.phase
    phase_dir.mkdir(exist_ok=True)
    baseline = read(SAVED / 'runner-config.json')
    old = read(WORKSPACE / 'runtime_tests/evidence/automated-runs/PCV-04-2026-09-18T003523Z/result.json')
    old_command = old['commands']['run'].split('sh -lc "', 1)[1].removesuffix('"')
    # Only take the first training command from the saved Pi plan.
    failed = baseline['container_command'].split(' && ', 1)[0]
    cases = []
    if args.phase == 'baseline':
        cases.extend((f'historical-image-repeat-{i}', old['environment']['container_image'], old_command, 20, True)
                     for i in range(1, 3))
        cases.append(('historical-command-new-image', baseline['image'], old_command, 20, True))
        cases.extend((f'failed-command-repeat-{i}', baseline['image'], failed, 2, False) for i in range(1, 4))
        for name, flag, value, dim in [
            ('dimension-only', '-dim', 20, 20), ('epochs-only', '-epoch', 25, 2),
            ('learning-rate-only', '-lr', 0.5, 2), ('word-pairs-only', '-wordNgrams', 2, 2),
            ('bucket-removed-only', '-bucket', None, 2),
        ]:
            cases.append((name, baseline['image'], changed_option(failed, flag, value), dim, False))
    else:
        if not args.image:
            parser.error('--image is required for patched trials')
        cases.extend((f'failed-command-fixed-repeat-{i}', args.image, failed, 2, False) for i in range(1, 4))
        cases.append(('historical-command-fixed', args.image, old_command, 20, True))
    images = {}
    docker = str(find_docker())
    for image in sorted({case[1] for case in cases}):
        inspected = subprocess.check_output([docker, 'image', 'inspect', image], text=True)
        info = json.loads(inspected)[0]
        fingerprint = subprocess.check_output([
            docker, 'run', '--rm', '--network', 'none', '--cpus', '1', '--memory', '512m',
            '--pids-limit', '128', image, 'sh', '-lc',
            'sha256sum src/densematrix.cc src/args.cc ./fasttext smoke.train; c++ --version | head -1'
        ], text=True, timeout=30)
        images[image] = dict(id=info['Id'], fingerprint=fingerprint)
    environment = dict(images=images, reason='Record exact images, code, compiler and training-input hashes before comparing commands.')
    environment_path = phase_dir / 'environment.json'
    if environment_path.exists() and read(environment_path) != environment:
        raise RuntimeError('Image or input changed since the recorded phase; use a new output directory')
    if not environment_path.exists():
        write(environment_path, environment)
    records = []
    for name, image, command, dim, historical in cases:
        directory = phase_dir / name
        directory.mkdir(exist_ok=True)
        config = copy.deepcopy(baseline)
        config.update(image=image, container_command=command,
                      repository_path=str(WORKSPACE / 'runtime_tests/repos/fastText'), stdout_checks=[])
        names = ['smoke-model.bin', 'predictions.txt'] if historical else ['smoke_model.bin', 'smoke_model.vec']
        config['required_artifacts'] = [dict(name=name, observation='Controlled initialization investigation output') for name in names]
        config['modifications'] = [dict(kind='test_scope', description=f'Controlled diagnostic {name}; fixed limits and saved command; no Pi invocation.')]
        if args.phase == 'patched':
            config['modifications'].append(dict(kind='compatibility', description='Explicit source fix for full DenseMatrix initialization; separate patched image. See patch and before/after evidence.'))
        results = list((directory / 'runs').glob('*/result.json'))
        if not results:
            if (directory / 'runs').exists():
                raise RuntimeError(f'Incomplete prior execution at {directory}; review logs before retrying')
            write(directory / 'config.json', config)
            with (directory / 'runner.log').open('w', encoding='utf-8') as log:
                process = subprocess.run([
                    sys.executable, '-m', 'runtime_tests.runner.run_verification', '--config', str(directory / 'config.json'),
                    '--skip-build', '--no-index', '--output-root', str(directory / 'runs')
                ], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, timeout=240)
            write(directory / 'process.json', dict(returncode=process.returncode))
            results = list((directory / 'runs').glob('*/result.json'))
        elif read(directory / 'config.json') != config:
            raise RuntimeError(f'Existing configuration differs at {directory}')
        if len(results) != 1:
            raise RuntimeError(f'Expected one result in {directory}; inspect runner.log')
        result = read(results[0])
        record = dict(case=name, image=image, image_id=images[image]['id'], command=command,
                      outcome=result['outcome'], execution=result['execution'],
                      outputs=result['outputs'], output_checks=check_outputs(results[0], dim), result=str(results[0]))
        records.append(record)
        write(phase_dir / 'summary.json', records)
        print(json.dumps({key: record[key] for key in ['case', 'outcome', 'execution', 'output_checks']}), flush=True)


if __name__ == '__main__':
    main()
