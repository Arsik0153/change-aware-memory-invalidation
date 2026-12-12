"""Prove base-negative/reference-positive behavior in the real offline runtime."""
import json,subprocess
from pathlib import Path
HERE=Path(__file__).resolve().parent
IMAGE='sha256:e84fabb04fc671ebc051ba72b18d67635e099482534390c64f11b1e6873af41d'
def main():
 results=[]
 for task in json.loads((HERE/'tasks.json').read_text()):
  for label,workspace in [('base',task['export']['fixture']),('reference',task['reference'])]:
   args=['docker','run','--rm','--pull=never','--network=none','--user=65534:65534','--cap-drop=ALL','--security-opt=no-new-privileges','--read-only','--memory=512m','--cpus=1','--pids-limit=128','--tmpfs','/tmp:rw,nosuid,nodev,size=128m','--workdir','/workspace','--mount',f'type=bind,src={workspace},dst=/workspace,readonly','--mount',f'type=bind,src={HERE / "grade.py"},dst=/grader.py,readonly','--entrypoint','python',IMAGE,'-I','/grader.py',task['id'],'--workspace','/workspace']
   result=subprocess.run(args,capture_output=True,text=True,timeout=100)
   row=dict(task_id=task['id'],label=label,returncode=result.returncode,stdout=result.stdout,stderr=result.stderr)
   try: row['result']=json.loads(result.stdout)
   except Exception: pass
   results.append(row)
   (HERE/'admission.json').write_text(json.dumps(results,indent=2)+'\n')
   print(task['id'],label,result.returncode,row.get('result',{}).get('acceptance_error'),row.get('result',{}).get('regression',{}).get('counts'),flush=True)
 if any('result' not in row or row['result']['quality'] != (row['label']=='reference') or row['result']['regression']['returncode'] for row in results): raise SystemExit(1)
if __name__=='__main__':main()
