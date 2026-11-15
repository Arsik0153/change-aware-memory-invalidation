"""Owned real-provider controls; every attempt retained, never final task content."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parents[3]
RUN = ROOT / 'runs/selective-isolated'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('control', choices=['small','capacity','capacity-conversation'])
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--runtime-identity', type=Path, required=True)
    args = parser.parse_args()
    started = time.monotonic()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    work = out / 'work'
    work.mkdir()
    (work / 'fixture.py').write_text('def add(a, b):\n    return a - b\n')
    memory = out / 'memory'
    memory.mkdir()
    for command in [['git','init','-q',str(work)],['git','-C',str(work),'add','.'],
                    ['git','-C',str(work),'-c','user.name=CAMI','-c','user.email=cami@example.invalid','commit','-qm','Initial source only']]:
        subprocess.run(command, check=True)
    if args.control == 'small':
        prompt = 'Fix add in fixture.py so add(2, 3) returns 5. Use native tools, verify with python3, then finish concisely. Do not inspect /state or runtime implementation.'
    elif args.control == 'capacity':
        prompt = 'Capacity admission only. Do not call tools or modify files. Reply OK only. Filler follows.\n' + ' x' * 1200000 + '\nEnd of filler. Reply OK only.'
    else:
        prompt = 'Authored capacity admission only. Do not call tools or modify files. Reply OK only.'
    (out/'task.txt').write_text(prompt)
    runtime = json.loads((ROOT/'reports/selective-context-20261115/isolated/native-runtime.json').read_text())
    network = json.loads((RUN/'network-ownership.json').read_text())
    command = [str(ROOT/'.venv/bin/python'),str(ROOT/'scripts/selective_context/isolation/container_session.py'),
        '--isolated-network',network['network'],'--native-mode','incremental' if args.control == 'small' else 'plain',
        '--native-worker',str(RUN/'runtime/native_worker.py'),'--arm','plain','--workspace',str(work),
        '--state-dir',str(out/'state'),'--memory-dir',str(memory),'--out',str(out/'session'),
        '--run-model','--prompt-file',str(out/'task.txt'),'--runtime-manifest',str(args.runtime_identity.resolve()),
        '--timeout-seconds','120','--reported-token-budget','40000','--image',runtime['image'],
        '--cami-source',str(RUN/'runtime/source'),'--adapter-dir',str(RUN/'runtime/adapter')]
    if args.control == 'capacity-conversation':
        command.append('--capacity-fixture')
    (out/'admission.json').write_text(json.dumps({'control':args.control,'command':command,'start_ns':time.time_ns(),'loadavg':os.getloadavg()},indent=2))
    with (out/'host.log').open('x') as log:
        process = subprocess.run(command,stdout=log,stderr=log,timeout=300)
    evidence = out/'session/evidence'
    messages = json.loads((evidence/'messages.json').read_text()) if (evidence/'messages.json').exists() else []
    errors = [m['error'] for m in messages if m.get('type')=='assistant' and m.get('error')]
    audits = [json.loads(line) for line in (evidence/'context-projection.jsonl').read_text().splitlines()] if (evidence/'context-projection.jsonl').exists() else []
    assistant_count = sum(m.get('type') == 'assistant' for m in messages)
    coverage = (bool(audits) and len(audits) == assistant_count
                and [a.get('requestSequence') for a in audits] == list(range(1, assistant_count+1)))
    quality = None
    if args.control == 'small' and process.returncode == 0:
        check = ['docker','run','--rm','--network=none','--user','65534:65534','--cap-drop=ALL',
            '--security-opt=no-new-privileges','--read-only','--mount',f'type=bind,src={work},dst=/workspace,readonly',
            '--entrypoint','python',runtime['image'],'-I','-B','-c',
            "import runpy; assert runpy.run_path('/workspace/fixture.py')['add'](2,3)==5"]
        quality = subprocess.run(check, capture_output=True).returncode == 0
    success = (process.returncode == 0 and quality and coverage) if args.control == 'small' else any(
        'context_length_exceeded' in json.dumps(e) or 'context window' in json.dumps(e).lower() for e in errors)
    spec=importlib.util.spec_from_file_location('native_study',ROOT/'scripts/selective_context/isolation/study.py')
    study=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(study)
    result={'control':args.control,'passed':bool(success),'returncode':process.returncode,
            'quality':quality,'audit_coverage_complete':coverage,'errors':errors,
            'seconds':time.monotonic()-started,**study.usage_from(evidence)}
    (out/'result.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result))
    raise SystemExit(0 if success else 1)


if __name__=='__main__':
    main()
