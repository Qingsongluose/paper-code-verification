"""Explicit reviewed LIBLINEAR prerequisites, not an automatic shell interpreter."""
import argparse
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def check(repository, config_path, dockerfile):
    config = json.loads(config_path.read_text(encoding='utf-8'))
    checks = []
    def add(name, passed, detail):
        checks.append({'name': name, 'passed': passed, 'detail': detail})
    configured_repo = (ROOT / 'workflow' / config['repository_path']).resolve()
    add('config_repository_match', configured_repo == repository.resolve(), str(configured_repo))
    revision = subprocess.check_output(['git', '-C', str(repository), 'rev-parse', 'HEAD'], text=True).strip()
    add('pinned_revision', revision == config['revision'], revision)
    for name in ['Makefile', 'train.c', 'predict.c', 'linear.cpp', 'newton.cpp', 'blas/Makefile', 'heart_scale']:
        file = repository / name
        add('file:' + name, file.is_file() and file.stat().st_size > 0, str(file))
    makefile = (repository / 'Makefile').read_text(encoding='utf-8')
    recipe = dockerfile.read_text(encoding='utf-8')
    add('build_before_run', 'all: train predict' in makefile and 'RUN make -j2' in recipe,
        'Makefile builds train and predict; Dockerfile compiles before running. Binaries need not exist on host.')
    add('working_directory', 'WORKDIR /workspace/liblinear' in recipe and 'COPY . .' in recipe,
        'Repository copied to /workspace/liblinear; bundled heart_scale is relative to this directory.')
    add('system_dependencies', 'build-essential' in recipe, 'C/C++ compiler and make installed during image build; availability verified only by build.')
    expected = './train heart_scale /evidence/heart_scale.model && ./predict heart_scale /evidence/heart_scale.model /evidence/predictions.txt'
    add('reviewed_execution_command', config['container_command'] == expected,
        'Explicit existing smoke-test plan: train then predict, evidence output paths adapted; not an unmodified model command.')
    limits = config['resource_limits']
    add('bounded_cpu_plan', limits == {'cpus': 1, 'memory_mb': 512, 'pids': 128, 'network': 'none', 'timeout_seconds': 180},
        'CPU-only small included dataset; no GPU, pretrained weights, or runtime download required for this selected test.')
    try:
        result = subprocess.run(['docker', 'info', '--format', '{{.ServerVersion}}'], capture_output=True, text=True, timeout=15)
        add('docker_engine', result.returncode == 0, result.stdout.strip() or result.stderr.strip())
    except (OSError, subprocess.TimeoutExpired) as error:
        add('docker_engine', False, str(error))
    return {'created_at': datetime.now(timezone.utc).isoformat(), 'project': 'LIBLINEAR',
            'repository': str(repository), 'checks': checks, 'passed': all(c['passed'] for c in checks),
            'config_sha256': hashlib.sha256(config_path.read_bytes()).hexdigest(),
            'dockerfile_sha256': hashlib.sha256(dockerfile.read_bytes()).hexdigest(),
            'human_approved': False, 'docker_executed': False,
            'limits': limits, 'scope': 'Prerequisites for the explicit bundled-data smoke test only; no paper-result reproduction.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = check(ROOT / 'runtime_tests/repos/liblinear', ROOT / 'workflow/runtime_tests/runner/configs/PCV-01.json',
                   ROOT / 'workflow/runtime_tests/docker/liblinear/Dockerfile')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
