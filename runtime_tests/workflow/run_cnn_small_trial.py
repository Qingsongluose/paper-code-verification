"""Test smaller CNN data without changing architecture, runtime or dependencies."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

from runtime_tests.runner.run_verification import find_docker
from runtime_tests.workflow import catalog_proposal as catalog
from runtime_tests.workflow.interactive import write

ROOT = catalog.ROOT


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--compiled',action='store_true')
    args=parser.parse_args()
    label='cnn-small-compiled' if args.compiled else 'cnn-small-data'
    output = ROOT / ('runtime_tests/workflow/interactive_tasks/catalog-followup-2026-11-04/'+label)
    output.mkdir(parents=True, exist_ok=False)
    context = ROOT / 'runtime_tests/docker/cnn-small'
    image = 'capstone-cnn:small-compiled-20261104' if args.compiled else 'capstone-cnn:small-data-20261104'
    command = [str(find_docker()), 'build', '--pull=false', '-t', image]
    if args.compiled: command+=['-f',str(context/'Dockerfile.compiled')]
    else: command+=['--network','none']
    command.append(str(context))
    started = time.monotonic()
    with (output / 'build.log').open('w', encoding='utf-8') as log:
        build = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=600)
    write(output / 'build.json', dict(command=command, exit_code=build.returncode,
                                    seconds=round(time.monotonic()-started, 3)))
    if build.returncode:
        raise SystemExit('Fixture image failed to build')
    prior = ROOT / 'runtime_tests/workflow/interactive_tasks/seven-catalog-2026-10-22/PCV-07'
    config = json.loads((prior / 'runner-config.json').read_text())
    config.update(image=image, dockerfile=str(context / 'Dockerfile'))
    if args.compiled:
        config['dockerfile']=str(context/'Dockerfile.compiled')
        old='mode=FAST_COMPILE,device=cpu,floatX=float32,linker=py'
        new='mode=FAST_RUN,device=cpu,floatX=float32,linker=cvm'
        if config['container_command'].count(old)!=1: raise ValueError('Expected original CNN runtime flags')
        config['container_command']=config['container_command'].replace(old,new)
        config['dependencies']=config['dependencies']+['g++ (Debian Buster archive)']
        config['modifications'].append(dict(kind='environment',description=
            'Install g++ from the Debian 10 archive and use Theano FAST_RUN/cvm; same small input, model, batch size and resource limits as the Python-path control.'))
    config['stdout_checks'] += ['epoch: 1,', 'cv: 0, perf:']
    config['modifications'] += [dict(kind='test_material', description=
        'Use first 167 rows per class (334 total); split index modulo ten: 300 train/validation rows and 34 test rows, seed 3435. Same 300-dimensional embeddings, 100 feature maps, batch 50, one fold/epoch and original resource limits.')]
    write(output / 'config.json', config)
    with (output / 'runner.log').open('w', encoding='utf-8') as log:
        process = subprocess.run([sys.executable, '-m', 'runtime_tests.runner.run_verification', '--config',
                                  str(output / 'config.json'), '--skip-build', '--no-index', '--output-root',
                                  str(output / 'runs')], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, timeout=240)
    print(json.dumps(dict(returncode=process.returncode, directory=str(output))), flush=True)


if __name__ == '__main__':
    main()
