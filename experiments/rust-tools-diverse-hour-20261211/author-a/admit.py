import json,subprocess,sys
from pathlib import Path
H=Path(__file__).resolve().parent
rows=[]
for t in json.loads((H/'tasks.json').read_text()):
 for kind,p in [('base',t['export']['fixture']),('reference',t['reference'])]:
  cmd=['docker','run','--rm','--network=none','--read-only','--memory=512m','--cpus=1','--tmpfs','/tmp:rw,size=128m','-e','PYTHONDONTWRITEBYTECODE=1','-v',p+':/workspace:ro','-v',str(H/'grade.py')+':/grader.py:ro','-w','/workspace','--entrypoint','python','sha256:e84fabb04fc671ebc051ba72b18d67635e099482534390c64f11b1e6873af41d','-I','/grader.py',t['id'],'--workspace','/workspace']
  r=subprocess.run(cmd,capture_output=True,text=True,timeout=80)
  try:o=json.loads(r.stdout)
  except Exception:o={'stdout':r.stdout,'stderr':r.stderr,'returncode':r.returncode}
  rows.append(dict(id=t['id'],kind=kind,result=o));(H/'author-admission.json').write_text(json.dumps(rows,indent=2)+'\n')
  print(t['id'],kind,o.get('quality'),o.get('acceptance_error'),o.get('regression',{}).get('counts'),o.get('stderr'),flush=True)
