"""Independently recompute the frozen small experiment, retaining every outcome."""
import collections
import hashlib
import json
import math
from pathlib import Path
import statistics

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BASE = ROOT / 'runs/rust-tools-fresh-small-20261210'
OUT = ROOT / 'reports/rust-tools-fresh-small-20261210'


def load(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def usage(messages):
    assert len({m['id'] for m in messages}) == len(messages), 'duplicate messages'
    assistants = [m for m in messages if m['type'] == 'assistant']
    missing = []
    result = dict(input=0, output=0, reasoning=0, cache_read=0, cache_write=0)
    for message in assistants:
        value = message.get('tokens', {})
        parts = {k: value.get(k) for k in ('input','output','reasoning')}
        parts.update(cache_read=value.get('cache',{}).get('read'),cache_write=value.get('cache',{}).get('write'))
        if not all(type(v) in (int,float) and math.isfinite(v) and v >= 0 for v in parts.values()):
            missing.append(message['id'])
            continue
        for key, number in parts.items():
            result[key] += number
    return result, assistants, missing


def analyze(attempt, protocol):
    folder = BASE / attempt['id']
    path = folder / 'attempt/result.json'
    if not path.exists():
        return {**attempt, 'status':'unrun-or-no-terminal', 'path':str(folder)}
    raw = load(path)
    result = {**attempt, 'status':'terminal', 'operational':raw['operational'], 'quality':raw['quality'],
              'usage_complete':raw['usage_complete'], 'observed_tokens':raw.get('observed_tokens'),
              'known_observed_tokens':raw.get('known_observed_tokens'), 'stages':raw.get('episode_turns',[])}
    evidence = folder / 'attempt/evidence'
    messages = load(evidence / 'messages.json')
    parts, assistants, missing = usage(messages)
    assert all(m.get('model')==protocol['model'] for m in assistants), 'model or effort mismatch'
    result.update(token_components=parts,assistant_count=len(assistants),missing_usage_ids=missing,
                  compaction_records=sum(m['type']=='compaction' for m in messages))
    if result['usage_complete']:
        assert not missing and sum(parts.values()) == raw['observed_tokens']
        session = load(evidence/'session.json')['tokens']
        assert parts == {'input':session['input'],'output':session['output'],'reasoning':session['reasoning'],
                         'cache_read':session['cache']['read'],'cache_write':session['cache']['write']}
    prompts = [m['text'] for m in messages if m['type']=='user']
    plan = load(BASE/'sealed/episode.json')
    assert prompts == [t['prompt'] for t in plan['turns'][:len(prompts)]]
    result['stage_summaries']=[]
    for index in (1,2):
        stage=folder/'attempt/episode'/str(index)
        if not (stage/'evidence/messages.json').exists():
            continue
        prefix=load(stage/'evidence/messages.json')
        assert prefix == messages[:len(prefix)], 'history changed across stages'
        if index == 1:
            assert 'pop_many' not in json.dumps(prefix), 'future method leaked into stage1'
        captured=load(stage/'capture.json')
        for name, metadata in captured['inventory'].items():
            source=stage/'source'/name
            data=__import__('os').readlink(source).encode() if source.is_symlink() else source.read_bytes()
            assert hashlib.sha256(data).hexdigest()==metadata['sha256']
        stage_receipt=load(stage/'evidence/receipt.json')
        grading=load(stage/'grade-result.json') if (stage/'grade-result.json').exists() else {}
        if grading.get('quality'):
            expected=protocol['tasks'][index-1]
            assert grading['acceptance_checks_executed']==expected['expected_acceptance_checks']
            assert grading['regression']['counts']==expected['expected_regression_counts']
            assert grading['regression']['nodeids']==expected['expected_regression_nodeids']
        result['stage_summaries'].append({'stage':index,'quality':grading.get('quality'),
            'acceptance_checks':grading.get('acceptance_checks_executed'),
            'upstream':grading.get('regression',{}).get('counts'),
            'observed_token_delta':stage_receipt.get('observed_token_delta'),
            'client_seconds':stage_receipt.get('client_seconds')})
    result['tools']=dict(collections.Counter(t['name'] for t in raw.get('tools',[])))
    result['failed_commands']=raw.get('failed_commands')
    result['failed_tools']=raw.get('failed_tool_calls')
    result['command_errors']=[]
    failed_ids={t['id'] for t in raw.get('tools',[]) if t.get('success') is False}
    for message in messages:
        for item in message.get('content',[]):
            if item.get('type')=='tool' and item.get('id') in failed_ids:
                state=item.get('state',{})
                result['command_errors'].append({'tool':item.get('name'),
                    'input':state.get('input'), 'metadata':state.get('metadata'),
                    'output':state.get('content')})
    result['provider_tiers']=dict(collections.Counter(raw.get('provider_tiers',[])))
    result['client_seconds']=raw.get('phases',{}).get('agent_interval_seconds')
    result['full_workflow_seconds']=load(folder/'attempt/timing.json')['seconds']
    result['network_seconds']=sum(load(folder/'network'/f'{name}-time.json')['seconds'] for name in ('setup','cleanup'))
    result['full_seconds']=result['full_workflow_seconds']+result['network_seconds']
    result['cleanup']=bool(raw.get('container_cleanup_proven') and raw.get('state_removed'))
    retention=evidence/'retention-audit.jsonl'
    records=[json.loads(line) for line in retention.read_text().splitlines()] if retention.exists() else []
    result['retention_status']=dict(collections.Counter(r.get('status') for r in records))
    result['retention_reasons']=dict(collections.Counter(r.get('reason') for r in records if r.get('reason')))
    result['retention_refs']=len({ref for r in records for ref in r.get('archive_refs',[])})
    samples=[json.loads(line) for line in (BASE/f'{attempt["id"]}-resources.jsonl').read_text().splitlines()]
    result['resource_min_MiB']=min(r['resources']['MemAvailable'] for r in samples)/1024**2
    result['guard_events']=sum('guard_stop' in r for r in samples)
    result['max_load1']=max(r['resources']['loadavg'][0] for r in samples)
    return result


def main():
    protocol=load(BASE/'sealed/protocol.json')
    assert sha(BASE/'sealed/protocol.json')==load(BASE/'sealed/seal.json')['sha256']
    rows=[analyze(a,protocol) for a in protocol['attempts']]
    complete=all(r['status']=='terminal' and r['operational'] and r['quality'] and r['usage_complete'] and r['cleanup'] for r in rows)
    summaries={}
    paired={}
    for field in ('full_seconds','client_seconds','observed_tokens'):
        summaries[field]={}
        for arm in ('native','rust'):
            values=[r[field] for r in rows if r['arm']==arm and r.get(field) is not None]
            summaries[field][arm]={'n':len(values),'median':statistics.median(values) if values else None,
                                  'min':min(values) if values else None,'max':max(values) if values else None}
        if complete:
            ratios=[]
            for repetition in range(1,6):
                pair={r['arm']:r for r in rows if r['repetition']==repetition}
                ratios.append(pair['rust'][field]/pair['native'][field])
            wins=sum(r<1 for r in ratios)
            paired[field]={'rust_over_native':ratios,'median_ratio':statistics.median(ratios),'rust_wins':wins,
                           'one_sided_sign_p':sum(math.comb(5,k) for k in range(wins,6))/32}
    directional=complete and all(paired[f]['rust_wins']==5 for f in ('full_seconds','observed_tokens'))
    receipt={'schema':'cami-postfreeze-small-results/1','protocol_sha256':sha(BASE/'sealed/protocol.json'),
             'complete_equal_quality_series':complete,'preregistered_directional_gate_passed':directional,
             'rows':rows,'summaries':summaries,'paired':paired,'limitations':protocol['limitations'],
             'preparation':{'product_sealed_at':load(HERE/'product-seal.json')['created_at'],
                            'execution_started_ns':load(BASE/'execution-start.json')['time_ns'],
                            'admission_real_model_calls':0,'upstream_tests_per_stage':500},
             'observed_token_limit':'OpenCode-normalized totals, not raw provider billing; unknown hidden retries remain unknown.'}
    receipt['totals']={'observed_tokens':sum(r.get('observed_tokens') or 0 for r in rows),
                       'full_seconds':sum(r.get('full_seconds',0) for r in rows),
                       'successful_stages':sum(s['quality'] is True for r in rows for s in r.get('stage_summaries',[]))}
    if complete:
        receipt['median_reduction_percent']={field:100*(1-summaries[field]['rust']['median']/summaries[field]['native']['median'])
                                              for field in ('full_seconds','observed_tokens')}
    OUT.mkdir(exist_ok=True)
    (OUT/'receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
    text=['# Новые небольшие задачи: cachetools\n',
          'Продукт заморожен до написания задач. Две последовательные API-задачи, пять свежих сессий на вариант; порядок меняется между парами. Автоматическое сжатие OpenCode включено у обеих сторон.\n',
          f'Полная серия с одинаковым качеством: **{"да" if complete else "нет"}**. Заранее заданный критерий устойчивого направления на этой нагрузке: **{"выполнен" if directional else "не выполнен"}**.\n',
          '| Метрика | Native: медиана [min; max] | Rust: медиана [min; max] |','|---|---:|---:|']
    for field,label in [('full_seconds','Полное время, с'),('client_seconds','Ожидание клиента, с'),('observed_tokens','Наблюдаемые токены, включая кэш')]:
        values=[]
        for arm in ('native','rust'):
            s=summaries[field][arm]
            values.append(f'{s["median"]:.1f} [{s["min"]:.1f}; {s["max"]:.1f}]' if s['n'] else 'нет данных')
        text.append(f'| {label} | {values[0]} | {values[1]} |')
    if complete:
        text+=['',f'В парном сравнении Rust быстрее в {paired["full_seconds"]["rust_wins"]}/5 повторах; '
               f'меньше наблюдаемых токенов в {paired["observed_tokens"]["rust_wins"]}/5. '
               f'Односторонний sign-test: время p={paired["full_seconds"]["one_sided_sign_p"]:.5f}, '
               f'токены p={paired["observed_tokens"]["one_sided_sign_p"]:.5f}.',
               f'Снижение медиан: время {receipt["median_reduction_percent"]["full_seconds"]:.1f}%; '
               f'токены {receipt["median_reduction_percent"]["observed_tokens"]:.1f}%. '
               'Это отношение медиан двух групп; отдельные парные отношения сохранены в receipt.json.',
               'Заранее заданный критерий выполнен.' if directional else
               'Заранее заданный критерий не выполнен: устойчивое преимущество этим опытом не подтверждено. Численную разницу медиан нельзя переносить на любые задачи.']
    text+=['\n## Все попытки\n','| Пара | Вариант | Качество | Полное время, с | Токены |','|---|---|---|---:|---:|']
    for row in rows:
        text.append(f'| {row["repetition"]} | {row["arm"]} | {row.get("quality",False)} | {row.get("full_seconds",0):.3f} | {row.get("observed_tokens")} |')
    text+=['\n## Исполнение и проверка\n',
           f'Всего наблюдаемых токенов: {receipt["totals"]["observed_tokens"]:,}. Успешных этапов: {receipt["totals"]["successful_stages"]}/20.',
           f'Модель: `{protocol["model"]["providerID"]}/{protocol["model"]["id"]}#{protocol["model"]["variant"]}`. Исходный commit cachetools: `{protocol["tasks"][0]["base_commit"]}`.',
           f'SHA-256 протокола: `{receipt["protocol_sha256"]}`.',
           '\n| Вариант | Ошибок команд | Compaction | Retention projected |','|---|---:|---:|---:|']
    for arm in ('native','rust'):
        group=[r for r in rows if r['arm']==arm]
        text.append(f'| {arm} | {sum(r.get("failed_commands") or 0 for r in group)} | '
                    f'{sum(r.get("compaction_records",0) for r in group)} | '
                    f'{sum(r.get("retention_status",{}).get("projected",0) for r in group)} |')
    text+=['\n## Границы вывода\n',
           '- Один новый проект, две простые связанные задачи. Пять повторов не заменяют несколько независимых проектов.',
           '- Эти задачи написал оценщик после заморозки продукта; независимого слепого набора от третьей стороны нет. Продукт не дорабатывался по ним.',
           '- Полный canonical upstream suite: 500 тестов на каждом этапе, плюс 44/98 накопленных внешних проверок. Кандидатские тесты не заменяют внешнюю оценку.',
           '- Native сохраняет родные read/grep/glob и batching; Rust заменяет операции чтения/поиска и имеет opt-in retention. Shell/patch доступны обоим. Автосжатие включено, но его фактическая активация зависит от длины сессии.',
           '- Наблюдаемые токены включают кэш. Полные платные provider request bodies и скрытые retries не доступны; денежная стоимость не вычислялась.',
           '- В общем образе установлен pytest, но отсутствует tox: некоторые агенты сначала пробовали tox и получали ошибку. Эти попытки не удалены из времени и токенов. Это одинаковое ограничение среды, но дополнительный источник разброса; все внешние проверки запускались через установленный pytest.',
           '- Runtime и бинарник переиспользованы; новая подготовка fixture/image и проверок учтена отдельно от повторяемой работы. Полное время каждой попытки включает запуск, модель, инструменты, snapshots, оценку, сеть и cleanup.',
           '- Ни одна попытка не заменялась лучшей. Все результаты, ошибки, стадии, инструменты, активации retention и ресурсы доступны в receipt.json.',
           '\nВоспроизвести расчёт: `python3 experiments/rust-tools-fresh-small-20261210/report.py`. Протокол: `runs/rust-tools-fresh-small-20261210/sealed/protocol.json`.\n']
    (OUT/'REPORT.md').write_text('\n'.join(text))
    print(json.dumps({'complete':complete,'directional_gate':directional,'summary':summaries,'paired':paired},indent=2))


if __name__=='__main__':
    main()
