"""Save original/fixed C++ regression results; keep them separate from training."""
import json
import subprocess
import time
from pathlib import Path
from runtime_tests.runner.run_verification import find_docker
from runtime_tests.workflow.investigate_fasttext_initialization import DEFAULT_OUTPUT, ROOT, write


def main():
    directory = DEFAULT_OUTPUT / 'initialization-tests'
    directory.mkdir(exist_ok=False)
    source = ROOT / 'runtime_tests/workflow/fasttext_initialization_regression.cpp'
    records = []
    for label, image in [('original', 'capstone-pi-catalog-fasttext:trial'),
                         ('fixed', 'capstone-fasttext:init-fixed-20261104')]:
        command = [str(find_docker()), 'run', '--rm', '--network', 'none', '--cpus', '1',
                   '--memory', '512m', '--pids-limit', '128',
                   '--mount', f'type=bind,source={source},target=/regression.cpp,readonly', image,
                   'sh', '-lc', 'c++ -std=c++17 -pthread -Isrc /regression.cpp *.o -o /tmp/init-test && /tmp/init-test']
        started = time.monotonic()
        process = subprocess.run(command, capture_output=True, text=True, timeout=180)
        record = dict(label=label, image=image, command=command, exit_code=process.returncode,
                      elapsed_seconds=round(time.monotonic() - started, 3), stdout=process.stdout,
                      stderr=process.stderr, scope='Synthetic NaN-sentinel coverage/RNG test, not training')
        records.append(record)
        write(directory / f'{label}.json', record)
        print(json.dumps(record), flush=True)
    write(directory / 'summary.json', records)
    if records[1]['exit_code'] != 0:
        raise SystemExit('Patched initialization regression failed')


if __name__ == '__main__':
    main()
