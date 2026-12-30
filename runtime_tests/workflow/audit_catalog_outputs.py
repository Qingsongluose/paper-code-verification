"""Check saved artifacts beyond nonempty-file checks, without executing their contents."""
import argparse
import json
import math
import re
import struct
from pathlib import Path
from runtime_tests.workflow.interactive import write


def audit(directory,index):
    draft=json.loads((directory/'pi-proposal.json').read_text(encoding='utf-8'))['draft']
    results=sorted((directory/'runs').glob('*/result.json'))
    if not results: return dict(status='not_run')
    result=json.loads(results[-1].read_text(encoding='utf-8'))
    artifacts=results[-1].parent/'artifacts'; checks=[]
    def record(name,ok,detail): checks.append(dict(check=name,passed=bool(ok),detail=detail))
    budget=result['resource_limits']['timeout_seconds']
    elapsed=result['execution']['run_seconds']
    record('Execution stayed within time budget',elapsed is not None and elapsed<=budget and not result['execution']['timed_out'],
           dict(seconds=elapsed,limit_seconds=budget))
    def option(step,flag): return step['argv'][step['argv'].index(flag)+1]
    try:
        if index==1:
            text=(artifacts/draft['expected_outputs'][0]).read_text()
            record('LIBLINEAR model header',all(key in text for key in ('solver_type','nr_class','nr_feature','\nw\n')),'Header and weight section present')
        elif index==2:
            rows=[line.split() for line in (artifacts/draft['expected_outputs'][0]).read_text().splitlines()]
            record('30 rows x 2 finite coordinates',len(rows)==30 and all(len(row)==2 and all(math.isfinite(float(x)) for x in row) for row in rows),dict(rows=len(rows),columns=sorted(set(map(len,rows)))))
        elif index in (3,4,5,6):
            flag={3:'-vector-size',4:'-dim',5:'--representation-size',6:'--dimensions'}[index]
            dimensions=int(option(draft['steps'][-1],flag))
            path=next(artifacts/name for name in draft['expected_outputs'] if not name.endswith('.bin'))
            rows=[line.split() for line in path.read_text().splitlines()]
            if index==3:
                count=14
            else:
                header=rows.pop(0); count=int(header[0])
                record('Vector header dimension',int(header[1])==dimensions,dict(header=header,requested_dimension=dimensions))
                if index in (5,6):
                    record('34 karate nodes',count==34,count)
                    # Both registered karate fixtures use node IDs 1 through 34.
                    ids=[row[0] for row in rows if row]
                    wanted={str(node) for node in range(1,35)}
                    record('Each karate node has one vector',len(ids)==34 and set(ids)==wanted,
                           dict(unique_nodes=len(set(ids)),missing=sorted(wanted-set(ids)),unexpected=sorted(set(ids)-wanted)))
            record('Vector rows and finite components',len(rows)==count and all(len(row)==dimensions+1 and all(math.isfinite(float(x)) for x in row[1:]) for row in rows),dict(rows=len(rows),expected=count,dimensions=dimensions))
            if index==4:
                binary=next(artifacts/name for name in draft['expected_outputs'] if name.endswith('.bin'))
                magic,version=struct.unpack('<ii',binary.read_bytes()[:8])
                record('fastText binary header',magic==793712314 and version==12,dict(magic=magic,version=version,source='fastText/src/fasttext.cc'))
        else:
            path=artifacts/'mr.p'
            record('Preprocessing artifact retained',path.is_file() and path.stat().st_size>0,dict(bytes=path.stat().st_size if path.exists() else 0,contents_deserialized=False))
            log=(results[-1].parent/'stdout.log').read_text(encoding='utf-8',errors='replace')
            epoch=re.search(r'epoch:\s*1,\s*training time:\s*([0-9.]+) secs, train perf:\s*([0-9.]+) %, val perf:\s*([0-9.]+) %',log)
            fold=re.search(r'cv:\s*0, perf:\s*([^\s]+)',log)
            record('Completed training and validation',bool(epoch),epoch.groups() if epoch else 'No completed epoch in stdout')
            score=float(fold.group(1)) if fold else float('nan')
            record('Finite fold-zero test result',math.isfinite(score) and 0<=score<=1,
                   dict(test_score=score if math.isfinite(score) else None,metric_scope='Small input execution check'))
    except (OSError,ValueError,IndexError,StopIteration,struct.error) as error:
        record('Read expected artifact',False,str(error))
    return dict(status='checked',artifact_checks_passed=all(c['passed'] for c in checks),checks=checks,
                execution_outcome=result['outcome'],execution=result['execution'],result=str(results[-1]))


def main():
    parser=argparse.ArgumentParser(); parser.add_argument('root',type=Path); args=parser.parse_args()
    records={}
    for index in range(1,8):
        directory=args.root/f'PCV-{index:02}'
        if (directory/'pi-proposal.json').exists():
            result=audit(directory,index); records[f'PCV-{index:02}']=result
            write(directory/'output-audit.json',result)
    write(args.root/'output-audit.json',records)
    print(json.dumps(records,ensure_ascii=False,indent=2))


if __name__=='__main__': main()
