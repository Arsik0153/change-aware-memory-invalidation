"""Independent post-incident admission; never modifies frozen inputs or old results."""
import datetime
import hashlib
import json
from pathlib import Path
import subprocess
import time

ROOT=Path(__file__).resolve().parents[2]
ORIGINAL=ROOT/'runs/rust-tools-diverse-hour-20261211/sealed/protocol.json'
OUT=ROOT/'reports/rust-tools-diverse-hour-20261211/parent-readmission'
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def main():
    p=json.loads(ORIGINAL.read_text())
    OUT.mkdir(exist_ok=False)
    rows=[]
    for task in p['tasks']:
        for label,workspace,expected in [('base',task['fixture'],False),('reference',p['references'][task['id']]['path'],True)]:
            target=OUT/task['id']/label;target.mkdir(parents=True)
            before=sha(task['grader'])
            assert before==task['asset_hashes'][task['grader']]
            argv=['docker','run','--rm','--pull=never','--network=none','--user=65534:65534','--cap-drop=ALL','--security-opt=no-new-privileges','--read-only','--memory=512m','--cpus=1','--pids-limit=128','--tmpfs','/tmp:rw,nosuid,nodev,size=128m','--workdir','/','--env','PYTHONDONTWRITEBYTECODE=1','--mount',f'type=bind,src={workspace},dst=/workspace,readonly','--mount',f'type=bind,src={task["grader"]},dst=/grader.py,readonly','--entrypoint','python',p['image'],'-I','/grader.py',task['id'],'--workspace','/workspace']
            started=time.monotonic();proc=subprocess.run(argv,capture_output=True,text=True,timeout=120)
            assert sha(task['grader'])==before
            (target/'process.json').write_text(json.dumps({'argv':argv,'returncode':proc.returncode,'stdout':proc.stdout,'stderr':proc.stderr,'seconds':time.monotonic()-started},indent=2)+'\n')
            result=json.loads(proc.stdout)
            assert result['quality']==expected and result['acceptance']==expected
            assert result['regression']['counts']==task['expected_regression_counts']
            assert result['regression']['nodeids']==task['expected_regression_nodeids']
            record={'id':task['id'],'label':label,'grader_sha256':before,'outcome':result,'frozen_expected_acceptance_checks':task['expected_acceptance_checks']}
            (target/'outcome.json').write_text(json.dumps(record,indent=2)+'\n');rows.append(record)
            print(task['id'],label,'checks',result['acceptance_checks_executed'],'expected',task['expected_acceptance_checks'],flush=True)
    summary={'created_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'original_protocol_sha256':sha(ORIGINAL),'rows':rows,'mismatches':[{'task':r['id'],'frozen':r['frozen_expected_acceptance_checks'],'actual':r['outcome']['acceptance_checks_executed']} for r in rows if r['label']=='reference' and r['outcome']['acceptance_checks_executed']!=r['frozen_expected_acceptance_checks']]}
    (OUT/'receipt.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(json.dumps(summary['mismatches']))
if __name__=='__main__':main()
