"""Read-only source probe in the newly built image; no repository edits."""
import json
import subprocess
from runtime_tests.workflow.catalog_proposal import ROOT
from runtime_tests.workflow.interactive import write
from runtime_tests.runner.run_verification import find_docker

directory=ROOT/'runtime_tests/workflow/interactive_tasks/seven-catalog-2026-10-22/PCV-04/parameter-diagnostics'
source=ROOT/'runtime_tests/workflow/fasttext_init_probe.cpp'
command=[str(find_docker()),'run','--rm','--network','none','--cpus','1','--memory','512m','--pids-limit','128',
         '--mount',f'type=bind,source={source},target=/probe.cpp,readonly','capstone-pi-catalog-fasttext:trial',
         'sh','-lc','c++ -std=c++17 -pthread -Isrc /probe.cpp *.o -o /tmp/initialization-probe && /tmp/initialization-probe']
process=subprocess.run(command,capture_output=True,text=True,timeout=180)
record=dict(command=command,exit_code=process.returncode,stdout=process.stdout,stderr=process.stderr,
            scope='Synthetic initialization sentinel test, not paper training or model-generated plan')
write(directory/'initialization-probe.json',record)
print(json.dumps(record))
