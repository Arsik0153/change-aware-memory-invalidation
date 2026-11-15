"""Create and remove only explicitly recorded owned internal study networks."""
import json
import os
from pathlib import Path
import subprocess
import uuid

ROOT=Path(__file__).resolve().parents[3]
RUN=ROOT/'runs/selective-isolated'
IMAGE='sha256:831dd0832e451b8d9a36f27054b8274266534ed534aed49665c4f6442898f237'


def docker(*args):
    return subprocess.check_output(['docker',*map(str,args)],text=True).strip()


def start():
    RUN.mkdir(parents=True,exist_ok=True)
    ownership=RUN/'network-ownership.json'
    if ownership.exists():
        raise ValueError('owned network receipt already exists; inspect before restart')
    nonce=uuid.uuid4().hex
    name='cami-selective-owned-'+nonce
    proxy='cami-selective-proxy-'+nonce
    logs=RUN/'proxy-evidence'
    logs.mkdir()
    os.chown(logs,65534,65534)
    logs.chmod(0o700)
    docker('network','create','--internal','--label','cami.selective.owned=true',name)
    record={'network':name,'proxy':proxy,'image':IMAGE,'nonce':nonce}
    ownership.write_text(json.dumps(record,indent=2))
    docker('run','--detach','--pull=never','--name',proxy,'--label','cami.selective.owned=true',
           '--user','65534:65534','--cap-drop=ALL','--security-opt=no-new-privileges',
           '--read-only','--memory=256m','--pids-limit=64','--cpus=1',
           '--mount',f'type=bind,src={ROOT / "scripts/selective_context/isolation/allowlist_proxy.py"},dst=/proxy.py,readonly',
           '--mount',f'type=bind,src={logs},dst=/evidence',
           '--entrypoint','python',IMAGE,'-B','/proxy.py')
    docker('network','connect','--alias','provider-proxy',name,proxy)
    print(json.dumps(record))


def stop():
    record=json.loads((RUN/'network-ownership.json').read_text())
    for kind,key in [('container','proxy'),('network','network')]:
        observed=json.loads(docker(kind,'inspect',record[key]))[0]
        labels=observed.get('Config',{}).get('Labels',{}) if kind=='container' else observed.get('Labels',{})
        if labels.get('cami.selective.owned')!='true' or record['nonce'] not in record[key]:
            raise ValueError('ownership check failed')
    docker('rm','--force',record['proxy'])
    docker('network','rm',record['network'])


if __name__=='__main__':
    import sys
    {'start':start,'stop':stop}[sys.argv[1]]()
