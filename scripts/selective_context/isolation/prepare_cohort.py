"""Fork unaffected source tasks; exclude every exposed task from the interrupted study."""
import importlib.util
import json
from pathlib import Path
import shutil

ROOT=Path(__file__).resolve().parents[3]
RUN=ROOT/'runs/selective-isolated'
REPORT=ROOT/'reports/selective-context-20261115/isolated'


def main():
    REPORT.mkdir(parents=True,exist_ok=True)
    previous=ROOT/'reports/selective-context-20261115/final'
    exposed=set(json.loads((previous/'interrupted.json').read_text())['exposed_task_ids'])
    old=json.loads((previous/'task-manifest-admitted.json').read_text())['tasks']
    tasks=[]
    for item in old:
        if item['id'] in exposed:
            continue
        target=RUN/'admission'/item['id']
        shutil.copytree(Path(item['folder']),target,ignore=shutil.ignore_patterns('*admission.log'))
        task={**item,'folder':str(target)}
        tasks.append(task)
    (REPORT/'admission-attempts.json').write_text(json.dumps(tasks,indent=2))
    spec=importlib.util.spec_from_file_location('source_cohort',ROOT/'scripts/selective_context/prepare_final.py')
    prepare=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(prepare)
    prepare.RUN=RUN
    prepare.REPORT=REPORT
    for item in old:
        if item['id'] in exposed:
            prepare.EXCLUDE.add(item['gold'][:10])
    prepare.main()
    (REPORT/'cohort-exclusion.json').write_text(json.dumps({'excluded_exposed_tasks':sorted(exposed),'basis':'All started task IDs in interrupted native study; excluded before any isolated final model request.'},indent=2))


if __name__=='__main__':
    main()
