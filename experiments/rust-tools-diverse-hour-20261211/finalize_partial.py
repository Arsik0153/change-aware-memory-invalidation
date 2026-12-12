"""Label the stopped original series without changing any frozen run/grader outputs."""
import collections, json
from pathlib import Path
import study
run=study.run

def main():
    p=study.check();out=study.ROOT/'reports/rust-tools-diverse-hour-20261211'
    receipt=run.load(out/'receipt.json');verification=run.load(out/'verification.json')
    affected=[]
    for a in receipt['attempts']:
        if a['status']=='unrun':continue
        raw=a.get('grade',{})
        a['observed_semantic_and_canonical_pass']=bool(raw.get('quality'))
        a['frozen_wrapper_quality']=a['quality']
        a['admission_count_consistent']=raw.get('acceptance_checks_executed')==a.get('expected_acceptance_checks') if raw.get('quality') else None
        if raw.get('quality') and not a['quality']:
            affected.append({'id':a['id'],'frozen_wrapper_quality':False,'original_grader_semantic_regression_pass':True,'frozen_expected_checks':a['expected_acceptance_checks'],'actual_successful_checks':raw['acceptance_checks_executed'],'regression_counts':raw['regression']['counts'],'regression_nodeids_match':a['regression_nodes_match'],'classification':'Invalid wrapper rejection from stale admission metadata, not observed model/semantic failure. Original result unchanged.'})
    incident={'classification':'stale-admission-metadata','affected_task':'boltons-slug-limit','expected_checks':18,'actual_final_grader_success_checks':20,'central_reference_admission_utc':'2026-12-11T12:00:39.413124+00:00','final_grader_mtime_utc':'2026-12-11T12:00:48.214133+00:00','protocol_mtime_utc':'2026-12-11T12:01:13.855158+00:00','paid_execution_start_utc':'2026-12-11T12:02:55.189528+00:00','cause':'Final grader was written during central admission. Freeze pinned final bytes but did not bind successful admission to grader hash. Preparation/integration error; no product defect or model failure established.','action':'Stopped new attempts at12 completed. Eight original attempts unrun. Two active attempts finished naturally with usage and cleanup. No paid reruns, replacements, post-result grader or protocol edits.','affected_attempts':affected,'frozen_artifacts_unchanged':True,'regrading_candidates':False}
    receipt.update(study_status='stopped_integrity_failure',complete_requested_study=False,planned_pairs=10,observed_pairs=6,unrun_pairs=4,integrity_incident=incident,validity='Incomplete diagnostic; frozen wrapper metadata invalid for one observed pair. No full ten-task comparison or superiority conclusion.')
    for pair in receipt['pairs']:
        pair['interpretation']='unrun; ratios unknown' if pair['time_ratio_rust_native'] is None else 'descriptive raw timing/usage only; stale admission wrapper metadata' if pair['task_id']=='boltons-slug-limit' else 'observed partial-series descriptive pair; no confirmatory inference'
    observed_quality={arm:{'frozen_wrapper_passes':sum(a['quality'] for a in receipt['attempts'] if a['arm']==arm),'observed_grader_semantic_regression_passes':sum(a.get('observed_semantic_and_canonical_pass',False) for a in receipt['attempts'] if a['arm']==arm),'attempted':6,'planned':10,'unrun':4,'invalid_wrapper_labels':1} for arm in ('native','rust')}
    receipt['quality_interpretation']=observed_quality
    receipt['summaries_scope']='Six observed pairs only, all retained including invalid-wrapper pair; not the planned ten pairs, not successful-only filtering, not evidence of stable superiority.'
    verification.update(overall_requested_study_valid=False,admission_bound_to_final_grader=False,integrity_incident=incident,finalization_script_sha256=run.sha(Path(__file__)))
    # Exact core interval overlap is recoverable even though two wrapper process times were not collected after controller stop.
    cores=[]
    for a in receipt['attempts']:
        f=study.BASE/a['id']/'attempt';start=f/'start.json';timing=f/'timing.json'
        if start.exists() and timing.exists():
            ns=run.load(start)['time_ns'];seconds=run.load(timing)['seconds']
            cores.append({'id':a['id'],'start_ns':ns,'end_ns_from_monotonic_duration':ns+round(seconds*1e9)})
    for c in cores:
        c['overlap_seconds']=sum(max(0,min(c['end_ns_from_monotonic_duration'],o['end_ns_from_monotonic_duration'])-max(c['start_ns'],o['start_ns']))/1e9 for o in cores if c['id']!=o['id'])
    verification['core_workflow_overlap']={'method':'Core worker start wall timestamp + monotonic duration; excludes individual network setup/cleanup. Provider execution/queue overlap unobserved. Wrapper process interval unknown for final2 after stopped controller; never substituted zero.','attempts':cores}
    verification['admission_audit_note']='A read-only audit of final sealed grader on original base/reference fixtures began before parent asked to own it and completed before cancellation could be delivered. No candidate regrade or model calls. Parent independently audits into separate directory.'
    run.save(out/'receipt.json',receipt);run.save(out/'verification.json',verification)
    report=out/'REPORT.md';text=report.read_text()
    text=text.replace('# Диагностическое сравнение native OpenCode и Rust working-set','# Неполная серия: остановка из-за ошибки метаданных допуска',1)
    prefix='''Итог: запрошенные 20 попыток не выполнены. Сохранены 12 завершённых попыток (по 6 на вариант), восемь не запускались. Серия остановлена из-за ошибки подготовки эксперимента; вывода о превосходстве нет.

Для boltons-slug-limit исходный допуск записал 18 проверок, затем автор завершил грейдер с 20 проверками до заморозки. Заморозка закрепила финальные байты, но не связала с ними запись допуска. Оба кандидата фактически прошли 20 семантических и 33 канонических теста, однако неизменённая обёртка требует 18 и выставила quality=false. Это ложный отказ метаданных, а не наблюдаемый провал решения модели. Я не обеспечил привязку допуска к окончательному грейдеру. Исходные результаты, грейдеры, протокол и продукт сохранены.

Замороженные wrapper-оценки: native 5/6 выполненных, Rust 5/6; по одной ошибочной метке и по 4 незапущенных задачи. Исходные семантические и канонические результаты грейдера положительны для 6/6 выполненных в каждом варианте. Это не результат 10/10. Ни один кандидат не переоценивался после остановки.

Таблицы ниже сохраняют все исходные попытки, шесть наблюдаемых пар и четыре пары с неизвестными отношениями. Медианы и диапазоны относятся только к неполной исходной серии; они не заменяют запланированный итог по десяти задачам. Задачи не исключались по исходам, новых платных попыток не было.

'''
    text=text.replace('Качество: native 5/10, Rust 5/10.','Замороженная сводка сохраняет 5 положительных wrapper-меток из 10 плановых на вариант; фактически выполнены 6, детали ложного отказа и незапущенных задач указаны выше.')
    text=text.replace('Семантических проверок |','Закреплённое ожидаемое количество проверок (для slug устарело) |')
    # Avoid an uninformative event-field count now that actual status is audited.
    lines=[]
    for line in text.splitlines():
        if line.startswith(('native: compaction/summary сообщений','rust: compaction/summary сообщений')):continue
        if line.startswith('Статусы retention по реальному полю status:'):
            line=line.split(' В предыдущей автоматически сформированной строке')[0]
        lines.append(line)
    for i,line in enumerate(lines):
        if line.startswith('| ') and '| unrun | 0 |' in line:
            lines[i]=line.replace('| unrun | 0 |','| unrun | — |')
        for pair in receipt['pairs']:
            if pair['time_ratio_rust_native'] is None and line.startswith('| '+pair['task_id']+' |'):
                lines[i]=line.replace('| 0 | 0 |','| — | — |')
    text='\n'.join(lines)+'\n'
    receipt['observed_limiter']={'dominant_phase':'agent_interval_seconds; model/provider request waiting and generation plus tool/client control. Hidden provider queue and inference phases not separable.','phase_medians_seconds':verification['supplement']['phase_medians_by_arm'],'causal_rust_cpu_claim':False}
    run.save(out/'receipt.json',receipt)
    appendix='''
Остановка и восстановление: SIGSTOP запретил новые старты контроллера; обе уже начатые попытки завершились самостоятельно, с exit_code 0, полными usage и cleanup receipts. После этого остановленный контроллер завершён. Его исходный progress сохранён как progress-controller-at-stop.json; итоговый progress дополняет последние две записи из неизменённых result receipts. Точные timestamps процесса-обёртки для этих двух записей неизвестны; интервалы основного workflow отдельно восстановлены из start.json и monotonic timing.json, метод раскрыт в verification.json.

Временная последовательность UTC: допуск slug 12:00:39.413; запись финального грейдера 12:00:48.214; заморозка 12:01:13.855; начало платного исполнения 12:02:55.189. Ошибка возникла до платных запусков; изменения продукта или грейдера после результатов не выполнялись.

Наблюдаемый основной интервал — работа/ожидание модели и провайдера: медиана agent_interval_seconds около 102,64 с у native и 89,80 с у Rust; медиана CPU контейнера около 8,39 и 8,35 с, суммарных инструментов около 5,12 и 4,98 с. Внешняя оценка около 1,5 с. Точный скрытый ограничитель, очередь и вычисление провайдера по этим данным неразделимы; причинный вывод о CPU/Rust не делается.

Статус проверки серии: целостность замороженных файлов подтверждена, но соответствие admission→final grader не подтверждено и для slug опровергнуто. Поэтому общий статус эксперимента — неполный, с ошибкой допуска. Положительные значения отдельных технических checks в verification.json не означают валидность всей серии.
'''
    report.write_text(text.split('\n',1)[0]+'\n\n'+prefix+text.split('\n',1)[1]+appendix)
    print(json.dumps({'status':receipt['study_status'],'attempts':12,'unrun':8,'quality':observed_quality,'affected':affected,'tokens':receipt['observed_tokens_known_total']},ensure_ascii=False,indent=2))

if __name__=='__main__':main()
