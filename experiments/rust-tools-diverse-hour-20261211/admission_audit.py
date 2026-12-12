"""Read-only post-stop admission integrity audit, no model/provider access."""
import json
from pathlib import Path
import study
run=study.run

def main():
    p=study.check();folder=study.BASE/'post-stop-admission-audit';folder.mkdir(exist_ok=False)
    results=[]
    for t in p['tasks']:
        image=t['runtime_image'];ref=p['references'][t['id']]['path']
        for label,workspace in [('base',t['fixture']),('reference',ref)]:
            target=folder/t['id']/label;target.mkdir(parents=True)
            before=run.sha(t['grader'])
            argv=['docker','run','--rm','--pull=never','--network=none','--user=65534:65534','--cap-drop=ALL','--security-opt=no-new-privileges','--read-only','--memory=512m','--cpus=1','--pids-limit=128','--tmpfs','/tmp:rw,nosuid,nodev,size=128m','--workdir','/','--env','PYTHONDONTWRITEBYTECODE=1','--mount',f'type=bind,src={workspace},dst=/workspace,readonly','--mount',f'type=bind,src={t["grader"]},dst=/grader.py,readonly','--entrypoint','python',image,'-I','/grader.py',t['id'],'--workspace','/workspace']
            process=run.call(argv,timeout=120);run.save(target/'process.json',process)
            outcome=json.loads(process['stdout']);run.save(target/'outcome.json',outcome)
            row={'task_id':t['id'],'label':label,'grader_sha256':before,'grader_unchanged_during_audit':before==run.sha(t['grader']),'quality':outcome['quality'],'checks':outcome['acceptance_checks_executed'],'expected_frozen_checks':t['expected_acceptance_checks'],'counts_match':outcome['regression']['counts']==t['expected_regression_counts'],'nodeids_match':outcome['regression']['nodeids']==t['expected_regression_nodeids']}
            if label=='reference':row['admission_count_match']=row['checks']==t['expected_acceptance_checks']
            results.append(row);print(json.dumps(row),flush=True)
    run.save(folder/'results.json',{'created_at':study.now(),'script_sha256':run.sha(Path(__file__)),'real_model_calls':0,'purpose':'Audit stale admission against final sealed grader. Does not revise frozen quality or protocol.','results':results})

if __name__=='__main__':main()
