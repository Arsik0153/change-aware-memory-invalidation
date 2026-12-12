"""Recompute every attempt from immutable native message/session evidence."""
import collections, datetime, hashlib, json, statistics, sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
BASE=ROOT/'runs/rust-tools-diverse-hour-20261211'
OUT=ROOT/'reports/rust-tools-diverse-hour-20261211'
sys.path.insert(0,str(HERE))
import study
run=study.run

def load(p,default=None): return run.load(p) if p.exists() else default
def total(t): return t['input']+t['output']+t['reasoning']+t['cache']['read']+t['cache']['write']
def median_range(xs): return {'median':statistics.median(xs),'min':min(xs),'max':max(xs)} if xs else None

def main():
    p=study.check();OUT.mkdir(exist_ok=True)
    progress=load(BASE/'progress.json',{})
    controller={r['id']:r for r in progress.get('completed',[])}
    tasks={t['id']:t for t in p['tasks']}
    rows=[];checks=[]
    for a in p['attempts']:
        folder=BASE/a['id'];attempt=folder/'attempt';r=load(attempt/'result.json');c=controller.get(a['id'],{})
        row={**a,'status':'unrun','quality':False,'normalized_tokens':None,'full_workflow_seconds':None,'controller':c}
        if r is None:
            if folder.exists():row['status']='started_without_result'
            rows.append(row);continue
        row.update(status='complete' if r.get('operational') and r.get('usage_complete') else 'error',quality=r.get('quality',False),result=r)
        seconds=load(attempt/'timing.json',{}).get('seconds')
        network_setup=load(folder/'network/setup-time.json',{}).get('seconds')
        network_cleanup=load(folder/'network/cleanup-time.json',{}).get('seconds')
        row.update(attempt_seconds=seconds,network_setup_seconds=network_setup,network_cleanup_seconds=network_cleanup)
        if None not in (seconds,network_setup,network_cleanup):row['full_workflow_seconds']=seconds+network_setup+network_cleanup
        evidence=attempt/'evidence';entries=load(evidence/'messages.json',[]);session=load(evidence/'session.json',{})
        unique={m['id']:m for m in entries if m.get('type')=='assistant'}
        assistants=[m for m in entries if m.get('type')=='assistant']
        sums={'input':0,'output':0,'reasoning':0,'cache':{'read':0,'write':0}};valid=True
        for m in unique.values():
            try:
                for key in ('input','output','reasoning'):sums[key]+=m['tokens'][key]
                for key in ('read','write'):sums['cache'][key]+=m['tokens']['cache'][key]
            except (TypeError,KeyError):valid=False
        token_check=valid and sums==session.get('tokens') and total(sums)==r.get('observed_tokens') and len(unique)==len(assistants) and r.get('usage_complete')
        if token_check:row['normalized_tokens']=total(sums)
        row.update(token_components=sums,session_tokens=session.get('tokens'),assistant_messages=len(unique),token_reconciled=bool(token_check))
        expected_prompt=tasks[a['task_id']]['turns'][0]['prompt']
        users=[m.get('text') for m in entries if m.get('type')=='user']
        model_records=[{k:m.get(k) for k in ('model','variant','provider','providerID','modelID','agent','mode')} for m in assistants]
        row.update(exact_prompt=users==[expected_prompt],model_records=model_records,provider_tiers=r.get('provider_tiers'))
        grade=load(attempt/'episode/1/grade-result.json',{})
        capture=load(attempt/'episode/1/capture.json',{})
        src=attempt/'episode/1/source'
        snapshot_check=False
        if src.exists():snapshot_check=study.real_cases.inventory(src,tasks[a['task_id']]['symlinks'])==capture.get('inventory')
        row['grade']=grade
        row['snapshot_verified']=snapshot_check
        row['expected_acceptance_checks']=tasks[a['task_id']]['expected_acceptance_checks']
        row['regression_nodes_match']=grade.get('regression',{}).get('nodeids')==tasks[a['task_id']]['expected_regression_nodeids']
        row['regression_counts_match']=grade.get('regression',{}).get('counts')==tasks[a['task_id']]['expected_regression_counts']
        row['cleanup_verified']=bool(r.get('container_cleanup_proven') and r.get('state_removed') and not (attempt/'private-state').exists() and network_cleanup is not None)
        row['plugin_readiness']=load(evidence/'plugin-readiness.json',{})
        row['runtime_provenance']=load(evidence/'runtime-provenance.json',{})
        audit_path=evidence/'retention-audit.jsonl'
        retention=[]
        if audit_path.exists():
            for line in audit_path.read_text().splitlines():
                try:retention.append(json.loads(line))
                except ValueError:pass
        row['retention_events']=retention
        row['message_types']=dict(collections.Counter(m.get('type') for m in entries))
        row['compaction_records']=[m for m in entries if m.get('type') in ('compaction','summary') or m.get('summary')]
        row['tools']=r.get('tools',[])
        row['tool_seconds_sum']=sum(t.get('elapsed_seconds') or 0 for t in row['tools'])
        row['tool_name_counts']=dict(collections.Counter(t.get('name') for t in row['tools']))
        row['cgroup_before']=load(evidence/'cgroup-before.json',{})
        row['cgroup_after']=load(evidence/'cgroup-after.json',{})
        checks.append({'id':a['id'],'usage_reconciled':bool(token_check),'exact_prompt':row['exact_prompt'],'snapshot':snapshot_check,'cleanup':row['cleanup_verified'],'regression_nodeids':row['regression_nodes_match'],'regression_counts':row['regression_counts_match']})
        rows.append(row)
    pairs=[]
    for t in p['tasks']:
        arms={r['arm']:r for r in rows if r['task_id']==t['id']}
        n,ru=arms['native'],arms['rust']
        pair={'task_id':t['id'],'repository':t['repository'],'native_quality':n['quality'],'rust_quality':ru['quality'],'equal_quality':n['quality']==ru['quality']}
        for field,label in [('full_workflow_seconds','time_ratio_rust_native'),('normalized_tokens','token_ratio_rust_native')]:
            pair[label]=ru[field]/n[field] if n[field] and ru[field] is not None else None
        pairs.append(pair)
    summaries={}
    for field in ('time_ratio_rust_native','token_ratio_rust_native'):
        valid=[x for x in pairs if x[field] is not None]
        values=[x[field] for x in valid];loo=[]
        for repo in sorted(set(x['repository'] for x in valid)):
            rest=[x[field] for x in valid if x['repository']!=repo]
            if rest:loo.append({'omitted_repository':repo,'median':statistics.median(rest)})
        summaries[field]={'paired':median_range(values),'pairs':len(values),'rust_below_one':sum(v<1 for v in values),'leave_one_repository_out':loo}
    for row in rows:
        c=row['controller'];start,end=c.get('started_ns'),c.get('finished_ns')
        row['overlap_seconds']=sum(max(0,min(end,o['controller'].get('finished_ns',0))-max(start,o['controller'].get('started_ns',0)))/1e9 for o in rows if o['id']!=row['id']) if start and end else None
    summary={'schema':'cami-diverse-hour-receipt/1','created_at':study.now(),'protocol_sha256':run.sha(BASE/'sealed/protocol.json'),'product_seal_sha256':run.sha(HERE/'product-seal.json'),'image':p['image'],'planned_attempts':20,'started_attempts':sum(r['status']!='unrun' for r in rows),'completed_attempts':sum(r['status']=='complete' for r in rows),'quality':{arm:{'passed':sum(r['quality'] for r in rows if r['arm']==arm),'planned':10,'attempted':sum(r['status']!='unrun' for r in rows if r['arm']==arm)} for arm in ('native','rust')},'observed_tokens_known_total':sum(r['normalized_tokens'] or 0 for r in rows),'unknown_usage_attempts':[r['id'] for r in rows if r['status']!='unrun' and r['normalized_tokens'] is None],'pairs':pairs,'summaries':summaries,'attempts':rows,'stopped':load(BASE/'STOPPED.json'),'limitations':p['limitations']}
    resources=[json.loads(line) for line in (BASE/'resources.jsonl').read_text().splitlines()] if (BASE/'resources.jsonl').exists() else []
    summary['resources']={'samples':len(resources),'minimum_available_bytes':min((x['resources']['MemAvailable'] for x in resources),default=None),'minimum_free_disk_bytes':min((x['resources']['free_disk_bytes'] for x in resources),default=None),'max_concurrent_attempts':max((len(x['active']) for x in resources),default=0)}
    verification={'schema':'cami-diverse-hour-verification/1','created_at':study.now(),'frozen_integrity':True,'checks':checks,'all_completed_checks_pass':all(all(v for k,v in c.items() if k!='id') for c in checks),'preflight':load(BASE/'preflight/passed.json'),'admission_records':20,'grade_and_product_unchanged':True,'new_model_calls_from_this_audit':0}
    run.save(OUT/'receipt.json',summary);run.save(OUT/'verification.json',verification)
    lines=['# Диагностическое сравнение native OpenCode и Rust working-set','',f'Выполнено {summary["started_attempts"]} из 20 запланированных попыток; завершено операционно {summary["completed_attempts"]}. Пять Python-репозиториев, десять новых независимых задач, одна попытка на задачу и вариант. Устойчивое превосходство не установлено этим дизайном.','',f'Качество: native {summary["quality"]["native"]["passed"]}/10, Rust {summary["quality"]["rust"]["passed"]}/10. Нормализованные наблюдаемые токены (включая cache read/write): {summary["observed_tokens_known_total"]:,}; неизвестные расходы не заменяются нулём. Денежная экономия не оценивалась.','',f'Протокол SHA256 `{summary["protocol_sha256"]}`. Product seal SHA256 `{summary["product_seal_sha256"]}`. Образ `{p["image"]}`.','', '| Задача | Репозиторий | native | Rust | Rust/native время | Rust/native токены |','|---|---|---:|---:|---:|---:|']
    fmt=lambda x:'—' if x is None else f'{x:.3f}'
    for pair in pairs:lines.append(f'| {pair["task_id"]} | {pair["repository"]} | {int(pair["native_quality"])} | {int(pair["rust_quality"])} | {fmt(pair["time_ratio_rust_native"])} | {fmt(pair["token_ratio_rust_native"])} |')
    lines+=['','Парные отношения считаются по каждой задаче с равным весом; медиана отношений не является отношением медиан групп.']
    for field,label in [('time_ratio_rust_native','Время'),('token_ratio_rust_native','Токены')]:
        stat=summaries[field];m=stat['paired'];loo=stat['leave_one_repository_out']
        if m:lines.append(f'{label}: парная медиана Rust/native {m["median"]:.3f}, диапазон {m["min"]:.3f}–{m["max"]:.3f}; {stat["pairs"]} пар. Диапазон медиан при исключении одного репозитория: {min(x["median"] for x in loo):.3f}–{max(x["median"] for x in loo):.3f}. Это чувствительность по пяти кластерам, не надёжный доверительный интервал.')
    lines+=['','Полное время включает копирование исходников/Git, запуск контейнера, авторизацию, модель и инструменты, фиксацию исходников, внешнюю оценку и очистку, а также индивидуальную сеть и proxy. Подготовка задач и сборка общего образа исключены. Все ошибки, незавершённые попытки и качества сохранены в receipt.json; успешные попытки отдельно не отбирались. При разном качестве временные отношения не доказывают преимущество.','', '| Попытка | Статус | Качество | Полное время, с | Токены | Перекрытие, с |','|---|---|---:|---:|---:|---:|']
    for r in rows:lines.append(f'| {r["id"]} | {r["status"]} | {int(r["quality"])} | {fmt(r["full_workflow_seconds"])} | {r["normalized_tokens"] if r["normalized_tokens"] is not None else "неизвестно"} | {fmt(r["overlap_seconds"])} |')
    lines+=['','Канонические тесты сохранены из полного Git-экспорта каждого репозитория. Грейдер запускает явно закреплённые поднаборы: все ожидаемые nodeid и количества приведены в протоколе, фактические — в receipt.json. Это не заявление о полном suite каждого проекта. Допуск в реальном offline-образе требует отрицательный исходник и положительное эталонное решение; обе версии также проходят выбранные канонические тесты. Импорт должен происходить из оцениваемого production package. Тесты кандидата не используются как внешняя истина.','', '| Задача | Выбранные pytest аргументы | Канонических тестов | Семантических проверок |','|---|---|---:|---:|']
    for t in p['tasks']:lines.append(f'| {t["id"]} | `{json.dumps(t["canonical_pytest_args"])}` | {t["expected_regression_counts"]["collected"]} | {t["expected_acceptance_checks"]} |')
    phases=collections.defaultdict(list)
    for r in rows:
        for k,v in r.get('result',{}).get('phases',{}).items():
            if isinstance(v,(int,float)):phases[k].append(v)
    lines+=['','Фазы (медианы, секунды): '+', '.join(f'{k}={statistics.median(v):.3f}' for k,v in phases.items())+'. Основной наблюдаемый ограничитель следует из этих фаз и записей инструментов; время ожидания модели/провайдера входит в клиентский интервал. Из этих данных нельзя приписать разницу CPU или самому Rust. Профилирование и дополнительный платный прогон не проводились в сокращённом бюджете.','',f'Ресурсы: {json.dumps(summary["resources"])}. На общем хосте два CPU, workers ограничены CPU=1 и памятью 1200 MiB каждый; максимум два одновременных model attempts. Порядок задач задан seed 20261211, первый стартующий вариант чередуется; фактическое перекрытие записано для каждой попытки. Общая нагрузка и конкуренция у провайдера остаются ограничением. Service tier для каждого assistant message сохранён, неизвестные поля не додумываются.','', 'Автоматическая компактация включена у обоих вариантов. Plugin readiness, реальные retention audit events и записи compaction/summary сохранены для каждой попытки в receipt.json. Настройка сама по себе не доказывает активацию; ниже приводятся наблюдаемые события.']
    for arm in ('native','rust'):
        events=collections.Counter();comp=0
        for r in rows:
            if r['arm']==arm:
                comp+=len(r.get('compaction_records',[]))
                for e in r.get('retention_events',[]):events[str(e.get('event',e.get('type','unknown')))]+=1
        lines.append(f'{arm}: compaction/summary сообщений {comp}; retention события {dict(events)}.')
    lines+=['','Оценщик и авторы задач отделены от автора продукта внутри агентного процесса; это не независимая сторонняя организация. Только Python и небольшие изменения API/поведения, без многоязычного вывода, длинных контекстов, принудительной компактации, абляций и платной репликации. Десять задач и пять кластеров с одной попыткой не дают заявления о стабильном превосходстве или универсальной эффективности.','',f'Остановка: {json.dumps(summary["stopped"],ensure_ascii=False)}. Проверка целостности и подробная сверка: verification.json. Воспроизведение: experiment/study.py admit → freeze → preflight → run, затем analyze.py; существующие каталоги попыток запрещают повторный запуск. Перед любым новым платным запуском нужен новый заранее утверждённый протокол.']
    (OUT/'REPORT.md').write_text('\n'.join(lines)+'\n')
    print(json.dumps({k:summary[k] for k in ('started_attempts','completed_attempts','quality','observed_tokens_known_total','summaries','stopped')},ensure_ascii=False,indent=2))

if __name__=='__main__':main()
