"""Read-only concise progress for the fixed study, without interpreting partial metrics."""
import json
from pathlib import Path
import sqlite3
import time

ROOT=Path(__file__).resolve().parents[2]
RUN=ROOT/'runs/selective-final/attempts'
REPORT=ROOT/'reports/selective-context-20261115/final'


def progress():
    protocol=json.loads((REPORT/'protocol.json').read_text())
    done=0
    current=None
    quality={'plain':0,'selective':0}
    observed={'plain':0,'selective':0}
    for item in protocol['attempts']:
        target=RUN/item['id']
        if (target/'timing.json').exists():
            done+=1
            databases=list(target.glob('journals/*/events.sqlite'))
            if len(databases)==1:
                db=sqlite3.connect(f'file:{databases[0]}?mode=ro',uri=True)
                try:
                    row=db.execute("select data from events where kind='terminal' order by seq desc limit 1").fetchone()
                    if row:
                        terminal=json.loads(row[0])
                        quality[item['arm']]+=terminal['quality']=='pass'
                        observed[item['arm']]+=1
                finally:
                    db.close()
        elif target.exists():
            receipt=target/'start.json'
            elapsed=(time.time_ns()-json.loads(receipt.read_text())['time_ns'])/1e9 if receipt.exists() else None
            current={'id':item['id'],'task':item['task_id'],'elapsed_seconds':round(elapsed) if elapsed else None}
    return {'completed':done,'scheduled':len(protocol['attempts']),'quality_pass_so_far':quality,'scored_so_far':observed,'current':current}


if __name__=='__main__':
    print(json.dumps(progress(),ensure_ascii=False))
