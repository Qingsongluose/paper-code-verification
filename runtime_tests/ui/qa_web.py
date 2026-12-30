"""Run program checks without starting model or Docker trials."""
import json
from pathlib import Path
import re
import subprocess
import sys


def main():
    root=Path(__file__).resolve().parents[2]
    modules=['runtime_tests.'+package+'.'+path.stem
             for package in ('analyzer','workflow','ui')
             for path in sorted((root/'runtime_tests'/package).glob('test_*.py'))]
    command=[sys.executable,'-m','unittest']+modules
    tested=subprocess.run(command,cwd=root,capture_output=True,text=True,encoding='utf-8',errors='replace')
    match=re.search(r'Ran (\d+) tests?',tested.stderr)
    syntax=subprocess.run(['node','--check',str(root/'runtime_tests/ui/catalog.js')],cwd=root,capture_output=True,text=True)
    record=dict(scope='Program checks; no real model or Docker trials',command=command,
                tests=int(match.group(1)) if match else None,exit_code=tested.returncode,
                stdout=tested.stdout,stderr=tested.stderr,
                javascript=dict(exit_code=syntax.returncode,stdout=syntax.stdout,stderr=syntax.stderr))
    target=root/'runtime_tests/ui/qa/program-checks.json'
    target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(tested.stderr.strip())
    print('JavaScript syntax:', 'passed' if syntax.returncode==0 else syntax.stderr)
    print('Evidence:',target)
    raise SystemExit(0 if tested.returncode==syntax.returncode==0 else 1)


if __name__=='__main__': main()
