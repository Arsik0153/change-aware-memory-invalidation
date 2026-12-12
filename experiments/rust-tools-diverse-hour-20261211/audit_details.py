"""Post-freeze verification-only supplement. Does not change grading or primary analysis."""
import collections, json, statistics
from pathlib import Path
import study
run=study.run

def main():
    p=study.check();out=study.ROOT/'reports/rust-tools-diverse-hour-20261211'
    receipt=run.load(out/'receipt.json');verification=run.load(out/'verification.json')
    expected=p['intent']['model'];checks=[];retention=collections.Counter();reasons=collections.Counter();compaction=collections.Counter()
    model_ok=True
    cpu_records=[]
    for a in receipt['attempts']:
        if a['status']=='unrun':continue
        folder=study.BASE/a['id'];attempt=folder/'attempt';evidence=attempt/'evidence'
        messages=run.load(evidence/'messages.json') if (evidence/'messages.json').exists() else []
        models=[m.get('model') for m in messages if m.get('type')=='assistant']
        binding=run.load(evidence/'binding.json') if (evidence/'binding.json').exists() else {}
        exact_model=bool(models) and all(m==expected for m in models) and binding.get('model')==expected
        model_ok &= exact_model
        absent=[]
        launch=attempt/'launch.json'
        if launch.exists():
            argv=run.load(launch)['argv'];name=argv[argv.index('--name')+1]
            absent.append({'kind':'container','name':name,'absent':run.call(['docker','container','inspect',name])['returncode']!=0})
        owner=folder/'network/network-ownership.json'
        if owner.exists():
            record=run.load(owner)
            for kind,key in [('container','proxy'),('network','network')]:
                absent.append({'kind':kind,'name':record[key],'absent':run.call(['docker',kind,'inspect',record[key]])['returncode']!=0})
        statuses=collections.Counter()
        for event in a.get('retention_events',[]):
            status=event.get('status','unknown');statuses[status]+=1;retention[status]+=1
            reasons[event.get('reason','unspecified')]+=1
        compact=[m for m in messages if m.get('type') in ('compaction','summary') or m.get('summary')]
        compaction[a['arm']]+=len(compact)
        before=a.get('cgroup_before',{});after=a.get('cgroup_after',{})
        def stat(source):
            return {k:int(v) for k,v in (line.split() for line in source.get('cpu.stat','').splitlines())}
        bs,es=stat(before),stat(after)
        cpu_records.append({'id':a['id'],'cpu_seconds':(es.get('usage_usec',0)-bs.get('usage_usec',0))/1e6,'throttled_seconds':(es.get('throttled_usec',0)-bs.get('throttled_usec',0))/1e6,'memory_peak_bytes':after.get('memory.peak'),'memory_events':after.get('memory.events')})
        checks.append({'id':a['id'],'assistant_model_effort_exact':exact_model,'binding_model':binding.get('model'),'assistant_messages':len(models),'owned_resources':absent,'retention_status_counts':dict(statuses),'compaction_summary_messages':len(compact),'full_workflow_snapshot_sha256':{str(x.relative_to(attempt)):run.sha(x) for x in [attempt/'timing.json',attempt/'result.json',attempt/'episode/1/capture.json',evidence/'messages.json',evidence/'session.json'] if x.exists()}})
    refs=[]
    for key,value in p['references'].items():
        task=next(t for t in p['tasks'] if t['id']==key)
        refs.append({'task_id':key,'unchanged':study.real_cases.inventory(value['path'],task['symlinks'])==value['inventory']})
    phases={arm:collections.defaultdict(list) for arm in ('native','rust')}
    for a in receipt['attempts']:
        if a['status']=='unrun':continue
        for key,value in a.get('result',{}).get('phases',{}).items():
            if isinstance(value,(int,float)):phases[a['arm']][key].append(value)
    aggregates={}
    for arm in ('native','rust'):
        selected=[a for a in receipt['attempts'] if a['arm']==arm and a['status']!='unrun']
        times=[a['full_workflow_seconds'] for a in selected if a['full_workflow_seconds'] is not None]
        tokens=[a['normalized_tokens'] for a in selected if a['normalized_tokens'] is not None]
        aggregates[arm]={'full_workflow_seconds_total':sum(times),'full_workflow_seconds_median':statistics.median(times) if times else None,'full_workflow_seconds_range':[min(times),max(times)] if times else None,'normalized_tokens_total':sum(tokens),'normalized_tokens_median':statistics.median(tokens) if tokens else None,'normalized_tokens_range':[min(tokens),max(tokens)] if tokens else None,'attempts_with_time':len(times),'attempts_with_usage':len(tokens),'failed_tool_calls':sum(a.get('result',{}).get('failed_tool_calls') or 0 for a in selected),'failed_commands':sum(a.get('result',{}).get('failed_commands') or 0 for a in selected),'assistant_messages':sum(a.get('assistant_messages',0) for a in selected)}
    starts=[a['controller'].get('started_ns') for a in receipt['attempts'] if a['controller'].get('started_ns')]
    ends=[a['controller'].get('finished_ns') for a in receipt['attempts'] if a['controller'].get('finished_ns')]
    wall_seconds=(max(ends)-min(starts))/1e9 if starts and ends else None
    phase_summary={arm:{key:statistics.median(values) for key,values in groups.items()} for arm,groups in phases.items()}
    supplement={'created_at':study.now(),'method':'Post-freeze read-only verification supplement; frozen grading, primary metric and schedule unchanged.','script_sha256':run.sha(Path(__file__)),'all_models_and_efforts_exact':model_ok,'retention_status_counts':dict(retention),'retention_reasons':dict(reasons),'compaction_summary_messages':dict(compaction),'checks':checks,'references':refs,'all_owned_resources_absent':all(x['absent'] for c in checks for x in c['owned_resources']),'phase_medians_by_arm':phase_summary,'cgroup_records':cpu_records,'aggregates_by_arm':aggregates,'attempt_schedule_wall_seconds':wall_seconds}
    verification['supplement']=supplement
    run.save(out/'verification.json',verification)
    receipt['verification_supplement']={key:supplement[key] for key in ('script_sha256','all_models_and_efforts_exact','retention_status_counts','compaction_summary_messages','all_owned_resources_absent','aggregates_by_arm','attempt_schedule_wall_seconds')}
    run.save(out/'receipt.json',receipt)
    lines=['','Дополнительная проверка фактической конфигурации и очистки: все наблюдаемые assistant-модели и session binding совпадают с openai/gpt-6.1-sol, variant=high: '+str(model_ok)+'.','Статусы retention по реальному полю status: '+json.dumps(dict(retention),ensure_ascii=False)+'. Причины: '+json.dumps(dict(reasons),ensure_ascii=False)+'. Compaction/summary сообщения: '+json.dumps(dict(compaction))+'. В предыдущей автоматически сформированной строке unknown означает отсутствие поля event; фактические status приведены здесь.','Все ресурсы, названные в собственных launch/network ownership receipts, отсутствуют: '+str(supplement['all_owned_resources_absent'])+'. Эталонные решения также сверены с закреплёнными inventory: '+str(all(x['unchanged'] for x in refs))+'.','Суммарные и групповые показатели (не заменяют парную медиану): '+json.dumps(aggregates,ensure_ascii=False)+'. Полное календарное время расписания попыток '+str(wall_seconds)+' с; сумма времен параллельных workflows отличается от календарного времени.',
    'Медианы фаз по вариантам: '+json.dumps(phase_summary,ensure_ascii=False)+'.',
    'Ошибки внутренних инструментов и ненулевые коды команд также сохранены по каждой попытке и суммированы выше; они не исключают попытку из времени или расхода. Качество определяется внешним грейдером.',
    'CPU и память контейнеров сверены по cgroup-before/after; записи cpu_seconds, throttled_seconds, memory.peak и memory.events приведены в verification.json. Это позволяет отличить вычисление на хосте от полного клиентского ожидания, но не определяет скрытую работу провайдера.','Аудит дополнен после заморозки отдельным audit_details.py (SHA256 '+supplement['script_sha256']+'); он не меняет первичные метрики, задачи, оценивание или расписание. Все исходные audit events сохранены.']
    report=out/'REPORT.md';report.write_text(report.read_text()+'\n'.join(lines)+'\n')
    print(json.dumps({k:supplement[k] for k in ('all_models_and_efforts_exact','retention_status_counts','compaction_summary_messages','all_owned_resources_absent','phase_medians_by_arm')},indent=2))

if __name__=='__main__':main()
