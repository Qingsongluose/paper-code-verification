"""Build the explicit source-fix image and execute the saved failing Pi command."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

from runtime_tests.runner.run_verification import find_docker
from runtime_tests.workflow.investigate_fasttext_initialization import ROOT, WORKSPACE, SAVED, DEFAULT_OUTPUT, read, write
from runtime_tests.workflow.prepare_fasttext_initialization_fix import main as prepare_patch

BASE = 'capstone-pi-catalog-fasttext:trial'
BASE_ID = 'sha256:f819b43910f30f19a1dc0893f51d858c1d2a814f350008eeb1900bafb2ceed25'
FIXED = 'capstone-fasttext:init-fixed-20261104'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT / 'runner-check')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    docker = str(find_docker())
    actual = json.loads(subprocess.check_output([docker, 'image', 'inspect', BASE], text=True))[0]['Id']
    if actual != BASE_ID:
        raise RuntimeError('Original image changed; revalidate the baseline before applying this fix')
    prepare_patch()
    context = ROOT / 'runtime_tests/docker/fasttext-init-fixed'
    build_command = [docker, 'build', '--network', 'none', '--pull=false', '-t', FIXED, str(context)]
    started = time.monotonic()
    with (args.output / 'patch-build.log').open('w', encoding='utf-8') as log:
        process = subprocess.run(build_command, stdout=log, stderr=subprocess.STDOUT, timeout=600)
    build_seconds = round(time.monotonic() - started, 3)
    manifest = dict(original_image=BASE, original_image_id=actual,
                    patch_sha256=hashlib.sha256((context / 'initialization.patch').read_bytes()).hexdigest(),
                    build_command=build_command, build_exit_code=process.returncode, build_seconds=build_seconds,
                    build_context=str(context), original_repository_edited=False,
                    scope='Explicitly patched source; not an unmodified upstream result or a new Pi trial')
    write(args.output / 'patch-build.json', manifest)
    if process.returncode:
        raise SystemExit('Patch build failed; execution not started')
    manifest['fixed_image_id'] = json.loads(subprocess.check_output([docker, 'image', 'inspect', FIXED], text=True))[0]['Id']
    write(args.output / 'patch-build.json', manifest)
    config = copy.deepcopy(read(SAVED / 'runner-config.json'))
    config.update(image=FIXED, repository_path=str(WORKSPACE / 'runtime_tests/repos/fastText'),
                  dockerfile=str(context / 'Dockerfile'))
    config['modifications'].append(dict(kind='compatibility', description=
        'Applied initialization.patch to src/densematrix.cc inside a separate image: initialize all ten RNG blocks and the final remainder for every worker count. Patch/build hashes in patch-build.json.'))
    write(args.output / 'config.json', config)
    command = [sys.executable, '-m', 'runtime_tests.runner.run_verification', '--config', str(args.output / 'config.json'),
               '--skip-build', '--no-index', '--output-root', str(args.output / 'runs')]
    with (args.output / 'runner.log').open('w', encoding='utf-8') as log:
        process = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, timeout=240)
    results = list((args.output / 'runs').glob('*/result.json'))
    print(json.dumps(dict(returncode=process.returncode, results=[str(p) for p in results]), indent=2))
    raise SystemExit(process.returncode)


if __name__ == '__main__':
    main()
