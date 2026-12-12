"""Independent union audit: preserve raw labels and explicitly amended quality."""
import collections
import datetime
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import statistics

ROOT=Path(__file__).resolve().parents[2]
HERE=Path(__file__).resolve().parent
OLD=ROOT/'runs/rust-tools-diverse-hour-20261211'
NEW=ROOT/'runs/rust-tools-diverse-hour-20261211-continuation'
OUT=ROOT/'reports/rust-tools-diverse-hour-20261211/parent-final'
def load(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def summarize(v):return {'n':len(v),'median':statistics.median(v),'min':min(v),'max':max(v)}

def main():
    spec=importlib.util.spec_from_file_location('continuation',HERE/'continue.py')
    continuation=importlib.util.module_from_spec(spec);spec.loader.exec_module(continuation)
    amendment=continuation.check();p=load(OLD/'sealed/protocol.json')
    readmit=load(amendment['independent_readmission']['path'])
    actual_counts={r['id']:r['outcome']['acceptance_checks_executed'] for r in readmit['rows'] if r['label']=='reference'}
    tasks={t['id']:t for t in p['tasks']}
    rows=[]
    for a in p['attempts']:
        candidates=[base/a['id'] for base in (OLD,NEW) if (base/a['id']).exists()]
        assert len(candidates)==1,('missing or duplicate attempt',a['id'])
        folder=candidates[0];attempt=folder/'attempt';r=load(attempt/'result.json');task=tasks[a['task_id']]
        assert all(r.get(k) for k in ('operational','usage_complete','container_cleanup_proven','state_removed')),a['id']
        messages=load(attempt/'evidence/messages.json')
        assert len({m['id'] for m in messages})==len(messages)
        assistant=[m for m in messages if m['type']=='assistant']
        assert all(m.get('model')==p['intent']['model'] for m in assistant)
        assert [m['text'] for m in messages if m['type']=='user']==[task['turns'][0]['prompt']]
        parts=dict(input=0,output=0,reasoning=0,cache_read=0,cache_write=0)
        for m in assistant:
            t=m['tokens'];values={k:t[k] for k in ('input','output','reasoning')}
            values.update(cache_read=t['cache']['read'],cache_write=t['cache']['write'])
            assert all(type(v) in (int,float) and math.isfinite(v) and v>=0 for v in values.values())
            for k,v in values.items():parts[k]+=v
        session=load(attempt/'evidence/session.json')['tokens']
        assert parts==dict(input=session['input'],output=session['output'],reasoning=session['reasoning'],cache_read=session['cache']['read'],cache_write=session['cache']['write'])
        assert sum(parts.values())==r['observed_tokens']
        stage=attempt/'episode/1'
        assert load(stage/'evidence/messages.json')==messages
        inventory=continuation.study.real_cases.inventory(stage/'source',task['symlinks'])
        assert inventory==load(stage/'capture.json')['inventory']
        grade=load(stage/'grade-result.json');process=load(stage/'grade-process.json')
        regression=grade['regression']
        nodes_match=regression['nodeids']==task['expected_regression_nodeids']
        counts_match=regression['counts']==task['expected_regression_counts']
        quality=bool(grade['quality'] and process['returncode']==0 and grade['acceptance_checks_executed']==actual_counts[a['task_id']] and nodes_match and counts_match)
        corrected=r['quality']!=quality
        if corrected:assert a['task_id']=='boltons-slug-limit' and r['quality'] is False and quality is True
        setup=load(folder/'network/setup-time.json')['seconds'];cleanup=load(folder/'network/cleanup-time.json')['seconds']
        assert not (attempt/'private-state').exists()
        progress=load(folder.parent/'progress.json')
        control=next(x for x in progress['completed'] if x['id']==a['id'])
        retention_file=attempt/'evidence/retention-audit.jsonl'
        retention=[json.loads(line) for line in retention_file.read_text().splitlines()] if retention_file.exists() else []
        tools=r.get('tools',[])
        rows.append({**a,'repository':task['repository'],'phase':'original' if folder.parent==OLD else 'continuation',
          'folder':str(folder),'original_wrapper_quality':r['quality'],'semantic_quality':quality,'quality_label_corrected':corrected,
          'acceptance_checks':grade['acceptance_checks_executed'],'expected_original':task['expected_acceptance_checks'],'expected_readmitted':actual_counts[a['task_id']],
          'regression_counts':regression['counts'],'regression_nodeids_match':nodes_match,'regression_counts_match':counts_match,'acceptance_error':grade.get('acceptance_error'),
          'full_seconds':load(attempt/'timing.json')['seconds']+setup+cleanup,'client_seconds':r['phases']['agent_interval_seconds'],
          'tokens':r['observed_tokens'],'token_components':parts,'assistant_calls':len(assistant),'failed_commands':r.get('failed_commands'),'failed_tools':r.get('failed_tool_calls'),
          'tools':dict(collections.Counter(t['name'] for t in tools)),'tool_seconds_sum':sum(t.get('elapsed_seconds') or 0 for t in tools),'phases':r['phases'],
          'retention_status':dict(collections.Counter(x.get('status') for x in retention)),'retention_reasons':dict(collections.Counter(x.get('reason') for x in retention)),
          'compaction_records':sum(m['type']=='compaction' for m in messages),'provider_tiers':dict(collections.Counter(r.get('provider_tiers',[]))),
          'start_ns':control.get('started_ns'),'finish_ns':control.get('finished_ns'),'controller_timing_missing':control.get('started_ns') is None or control.get('finished_ns') is None,'source_snapshot_verified':True,'usage_verified':True,'prompt_model_verified':True,'cleanup_verified':True,
          'raw_result_sha256':sha(attempt/'result.json'),'messages_sha256':sha(attempt/'evidence/messages.json')})
    assert len(rows)==20
    pairs=[]
    for t in p['tasks']:
        group={r['arm']:r for r in rows if r['task_id']==t['id']};n=group['native'];r=group['rust']
        pairs.append({'task':t['id'],'repository':t['repository'],'native_quality':n['semantic_quality'],'rust_quality':r['semantic_quality'],
          'native_seconds':n['full_seconds'],'rust_seconds':r['full_seconds'],'time_ratio':r['full_seconds']/n['full_seconds'],
          'native_tokens':n['tokens'],'rust_tokens':r['tokens'],'token_ratio':r['tokens']/n['tokens']})
    paired={}
    for k in ('time_ratio','token_ratio'):
        paired[k]={**summarize([x[k] for x in pairs]),'rust_wins':sum(x[k]<1 for x in pairs),
          'median_reduction_percent':100*(1-statistics.median(x[k] for x in pairs)),
          'leave_one_repository_out':[{'omitted':repo,'median':statistics.median(x[k] for x in pairs if x['repository']!=repo)} for repo in sorted({x['repository'] for x in pairs})]}
    arms={arm:{'quality_pass':sum(r['semantic_quality'] for r in rows if r['arm']==arm),
      'original_wrapper_quality_pass':sum(r['original_wrapper_quality'] for r in rows if r['arm']==arm),
      **{key:summarize([r[key] for r in rows if r['arm']==arm]) for key in ('full_seconds','tokens','tool_seconds_sum')},
      'retention_projected':sum(r['retention_status'].get('projected',0) for r in rows if r['arm']==arm),
      'compactions':sum(r['compaction_records'] for r in rows if r['arm']==arm),
      'failed_commands':sum(r['failed_commands'] or 0 for r in rows if r['arm']==arm)} for arm in ('native','rust')}
    resources=[json.loads(line) for base in (OLD,NEW) for line in (base/'resources.jsonl').read_text().splitlines()]
    wall_start=datetime.datetime.fromisoformat(p['intent']['created_at']).timestamp()
    summary={'schema':'cami-parent-union-audit/1','created_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
      'original_protocol_sha256':sha(OLD/'sealed/protocol.json'),'amendment_sha256':sha(NEW/'amendment.json'),
      'planned_tasks':10,'attempts':rows,'pairs':pairs,'paired':paired,'arms':arms,
      'original_attempts':12,'continuation_attempts':8,'paid_reruns':0,'total_tokens':sum(r['tokens'] for r in rows),
      'wall_minutes_from_product_seal_to_last_finish':(max(r['finish_ns'] for r in rows if r['finish_ns'] is not None)/1e9-wall_start)/60,
      'all_semantic_quality_pass':all(r['semantic_quality'] for r in rows),
      'original_experiment_had_integrity_failure':True,'post_start_amendment':True,'stable_superiority_established':False,
      'resource_min_available_MiB':min(x['resources']['MemAvailable'] for x in resources)/2**20,
      'maximum_concurrent_attempts':max(len(x['active']) for x in resources),
      'limitations':['Only five Python repositories, ten modest one-turn tasks, one run per arm; no broad or repeatability inference.',
        'Selected canonical upstream tests, not full test suites. One Windows-specific test excluded before execution.',
        'Original admission raced with author finalization before freeze; boltons-slug-limit expected18 but frozen grader20. Both arms passed actual20. Raw false labels retained; correction supported by frozen output and independent post-stop admission.',
        'Continuation retains original eight unrun attempts with unchanged task protocols; pause/phase may affect provider timing. No selective retries.',
        'Original wave6 wrapper timestamps missing after controller stop; exact core timings and separate network durations preserved. No fabricated overlap or wrapper timestamps.',
        'Tool integration effect, not proof of Rust CPU advantage. No separate ablation or long-turn retention/compaction efficacy claim.',
        'Normalized OpenCode tokens including cache, not provider billing; hidden retries and remote model changes not attested.',
        'Concurrent paired runs on shared two-CPU server; remote provider contention uncontrolled.']}
    OUT.mkdir(exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(summary,indent=2)+'\n')
    verification={'protocol_and_amendment_seals_verified':True,'product_and_evaluators_unchanged_after_original_freeze':True,
      'twenty_unique_attempts_no_paid_reruns':True,'all_prompts_models_usage_snapshots_cleanup_checked':True,
      'all_base_negative_reference_positive_rechecks_passed':True,'corrected_quality_labels':[r['id'] for r in rows if r['quality_label_corrected']],
      'not_a_pristine_preregistered_study':True,'receipt_sha256':sha(OUT/'receipt.json')}
    (OUT/'verification.json').write_text(json.dumps(verification,indent=2)+'\n')
    lines=['# Десять новых задач: итог с явным исправлением процедуры','',
      '**Диагностический результат. Исходная процедура имела ошибку допуска оценщика; исправление после старта раскрыто ниже. Устойчивое превосходство не доказано.**','',
      f'Все 20 запланированных запусков выполнены: 12 до остановки, 8 после отдельного зафиксированного дополнения. Платных перезапусков: 0. Пять Python-проектов; по одной попытке каждой версии на задачу.',
      f'Качество по фактически выполненным проверкам: native {arms["native"]["quality_pass"]}/10, Rust {arms["rust"]["quality_pass"]}/10. Исходные автоматические отметки: {arms["native"]["original_wrapper_quality_pass"]}/10 и {arms["rust"]["original_wrapper_quality_pass"]}/10; две ошибочные отметки сохранены в receipt.json.',
      f'Медиана парного отношения Rust/native: время {paired["time_ratio"]["median"]:.4f} (снижение {paired["time_ratio"]["median_reduction_percent"]:.1f}%), токены {paired["token_ratio"]["median"]:.4f} (снижение {paired["token_ratio"]["median_reduction_percent"]:.1f}%). Победы: {paired["time_ratio"]["rust_wins"]}/10 по времени и {paired["token_ratio"]["rust_wins"]}/10 по токенам.',
      'Это медианы десяти отношений на одинаковых задачах, не отношение суммарных затрат и не отношение медиан двух разных групп. Все попытки включены, без отбора успешных.',
      'Практический вывод: устойчивое преимущество не установлено. При исключении sortedcontainers обе медианы отношений становятся больше 1: результат чувствителен к составу задач. Это проверка чувствительности, а не повод исключать этот проект из основного расчёта.',
      f'Всего наблюдаемых токенов: {summary["total_tokens"]:,}. От фиксации продукта до завершения последней попытки: {summary["wall_minutes_from_product_seal_to_last_finish"]:.1f} мин. Подготовка и пауза не включены в индивидуальную задержку задачи, но включены в это календарное время.','',
      '| Задача | Native, с | Rust, с | Native токены | Rust токены | Качество N/R |','|---|---:|---:|---:|---:|---|']
    for x in pairs:lines.append(f'| {x["task"]} | {x["native_seconds"]:.1f} | {x["rust_seconds"]:.1f} | {x["native_tokens"]} | {x["rust_tokens"]} | {int(x["native_quality"])}/{int(x["rust_quality"])} |')
    lines+=['','## Ошибка подготовки и исправление','',
      'Автор оценщика добавил две проверки boltons-slug-limit, пока выполнялся исходный допуск. Финальная версия оценщика была заморожена до модельных запусков, но в метаданные попало старое число 18 вместо 20. Поэтому оба правильных решения получили false от внешней обёртки, хотя сам оценщик выполнил 20 проверок и исходные 33 теста успешно.',
      'Серия остановлена после 12 попыток. Родительский исполнитель заново проверил исходники и эталоны всех десяти задач в изолированной среде: обнаружено только это расхождение счётчика. Исходные данные не изменялись. В отдельном дополнении разрешены исключительно оставшиеся восемь ранее запланированных запусков с исходными заданиями, оценщиками и настройками. Повторных модельных попыток не было.',
      'Исправленная оценка качества вычислена из сохранённого вывода замороженного оценщика и независимого допуска; исходные ложные отметки также сохранены. Это прозрачное исправление процедуры после старта, а не утверждение, что исходный опыт прошёл без ошибок.','',
      '## Проверки и границы вывода','',
      '- Проверены контрольные суммы продукта, оценщиков и протоколов, точные запросы и модель/effort, уникальность сообщений, пересчёт токенов, хеши снимков исходников и очистка каждого окружения.',
      '- Проверяются выбранные части исходных тестов и внешние проверки новой семантики. Полный набор тестов каждого проекта не запускался оценщиком; один Windows-специфичный тест исключён заранее.',
      '- Автосжатие OpenCode включено у обеих сторон. Реальная активация приведена ниже. Отсутствие срабатывания означает отсутствие проверки этого механизма.',
      '- Наблюдаемые токены включают кэш. Денежная стоимость и скрытые повторы провайдера неизвестны.',
      '- Один запуск на задачу не оценивает повторяемость; пять репозиториев и связанные задачи дают мало независимых единиц. Leave-one-repository-out в receipt.json — проверка чувствительности, не доверительный интервал.',
      '- Пары выполнялись параллельно на общем сервере. Итог относится к интеграции целиком и этим десяти задачам, а не к любому проекту или скорости языка Rust.',
      '- У двух попыток шестой пары после остановки управляющего процесса отсутствуют внешние timestamps запуска/завершения. Их точные внутренние длительности и отдельные длительности сетевой подготовки/очистки сохранены; неизвестные внешние timestamps не восстанавливались догадками.',
      f'- Compaction native/Rust: {arms["native"]["compactions"]}/{arms["rust"]["compactions"]}; retention projected у Rust: {arms["rust"]["retention_projected"]}.',
      f'- Медиана суммы времени инструментов native/Rust: {arms["native"]["tool_seconds_sum"]["median"]:.3f}/{arms["rust"]["tool_seconds_sum"]["median"]:.3f} с. Это не профиль CPU: сумма может перекрываться; основную задержку следует сопоставлять с client_seconds и фазами в receipt.json.',
      '',f'Исходный протокол SHA256: `{summary["original_protocol_sha256"]}`.',f'Дополнение SHA256: `{summary["amendment_sha256"]}`.',
      '',f'Повторить независимый расчёт: `python3 {HERE/"report.py"}`.']
    (OUT/'REPORT.md').write_text('\n'.join(lines)+'\n')
    print(json.dumps({k:summary[k] for k in ('paired','arms','total_tokens','wall_minutes_from_product_seal_to_last_finish','all_semantic_quality_pass')},indent=2))

if __name__=='__main__':main()
