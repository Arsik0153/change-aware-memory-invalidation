"""Recompute the fresh completion diagnostic from terminal, sanitized artifacts."""
import collections
import gzip
import hashlib
import html
import importlib.util
import json
import os
from pathlib import Path
import shutil
import tarfile

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
BASE = ROOT / 'runs/rust-tools-retention-completion-20261210-v2'


def load(path):
    return json.loads(path.read_text())


def sha(path):
    payload = os.readlink(path).encode() if path.is_symlink() else path.read_bytes()
    return hashlib.sha256(payload).hexdigest()


def arm(name):
    # Preserve the reviewed per-stage extraction, then independently verify raw usage.
    spec = importlib.util.spec_from_file_location('previous_report', OUT.parent / 'rust-tools-retention-20261210-v1/make_report.py')
    previous = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(previous)
    previous.BASE = BASE
    result = previous.arm(name)
    folder = BASE / name / 'attempt'
    messages = load(folder / 'evidence/messages.json')
    assistants = {m['id']: m for m in messages if m.get('type') == 'assistant'}
    assert len(assistants) == result['assistant_requests']
    parts = {'input': 0, 'output': 0, 'reasoning': 0, 'cache': {'read': 0, 'write': 0}}
    missing = []
    for identity, message in assistants.items():
        usage = message.get('tokens')
        if not usage or not all(k in usage for k in ('input', 'output', 'reasoning', 'cache')):
            missing.append(identity)
            continue
        for key in ('input', 'output', 'reasoning'):
            parts[key] += usage[key]
        for key in ('read', 'write'):
            parts['cache'][key] += usage['cache'][key]
    assert parts == result['session_token_components']
    aggregate = sum(parts[k] for k in ('input', 'output', 'reasoning')) + sum(parts['cache'].values())
    assert aggregate == result['known_observed_tokens_lower_bound']
    if result['usage_complete']:
        assert not missing and not result['incomplete_assistant_ids'] and aggregate == result['observed_tokens']
    result['assistant_ids_missing_usage'] = missing
    result['raw_deduplicated_components'] = parts
    result['failed_command_details'] = []
    result['failed_tool_details'] = []
    for identity, message in assistants.items():
        for part in message.get('content', []):
            if part.get('type') != 'tool':
                continue
            state = part.get('state', {})
            if state.get('status') == 'error':
                result['failed_tool_details'].append({'assistant_id': identity, 'tool_id': part.get('id'),
                                                      'name': part.get('name'), 'state': state})
            exit_code = state.get('metadata', {}).get('exit')
            if part.get('name') == 'shell' and exit_code is not None and exit_code != 0:
                output = state.get('content', state.get('output', ''))
                text = '\n'.join(item.get('text', '') for item in output if isinstance(item, dict)) if isinstance(output, list) else str(output)
                timestamps = part.get('time', {})
                elapsed = (timestamps['completed'] - timestamps['ran']) / 1000 if all(k in timestamps for k in ('completed', 'ran')) else None
                classification = 'candidate shell command failed; full costs retained'
                if 'No module named black' in text:
                    classification = 'optional formatter unavailable (black missing); not a test failure; full costs retained'
                elif "chunks() got an unexpected keyword argument 'chunk_size'" in text:
                    classification = 'two candidate-authored tests failed because their mock callback rejected forwarded chunk_size kwargs; agent repaired its own mock within the same session; all costs retained'
                result['failed_command_details'].append({
                    'assistant_id': identity, 'tool_id': part.get('id'), 'command': state.get('input'),
                    'exit_code': exit_code, 'observed_tool_seconds': elapsed,
                    'classification': classification,
                    'output_excerpt': text[-1200:],
                })
    assert len(result['failed_command_details']) == result['failed_commands']
    assert len(result['failed_tool_details']) == result['failed_tool_calls']
    result['failure_classification'] = load(folder / 'evidence/manifest.json').get('error')
    samples = [json.loads(line) for line in (BASE / f'{name}-resources.jsonl').read_text().splitlines()]
    result['resource_monitor'] = {
        'sample_count': len(samples), 'sample_interval_seconds': 5,
        'minimum_available_bytes': min(s['resources']['MemAvailable'] for s in samples),
        'minimum_free_disk_bytes': min(s['resources']['free_disk_bytes'] for s in samples),
        'maximum_swap_used_bytes': max(s['resources']['SwapTotal'] - s['resources']['SwapFree'] for s in samples),
        'maximum_load_1m': max(s['resources']['loadavg'][0] for s in samples),
        'guard_breach_count': sum('guard_breach' in s for s in samples),
    }
    raw = load(folder / 'result.json')
    result['provider_tier_counts_from_worker_ledger'] = dict(collections.Counter(raw.get('provider_tiers', [])))
    result['summed_assistant_wall_seconds'] = sum((message['time']['completed'] - message['time']['created']) / 1000 for message in assistants.values() if message.get('time', {}).get('completed'))
    result['tool_calls_by_name'] = dict(collections.Counter(t['name'] for t in raw['tools']))
    result['summed_tool_wall_seconds'] = sum(t.get('elapsed_seconds') or 0 for t in raw['tools'])
    result['tool_time_limit'] = 'Sum of observed tool durations may overlap; this is descriptive, not isolated causal profiling.'
    return result


def main():
    rows = [arm(name) for name in ('native', 'rust')]
    old = load(OUT.parent / 'rust-tools-retention-20261210-v1/receipt.json')
    protocol = load(BASE / 'sealed/protocol.json')
    complete = all(r['operational'] and r['quality'] and r['usage_complete'] and r['graded_pass_stages'] == 3 for r in rows)
    ratios = {}
    for field in ('full_arm_with_network_seconds', 'full_workflow_seconds', 'complete_episode_client_seconds', 'observed_tokens'):
        ratios[field] = rows[0][field] / rows[1][field] if complete else None
    reductions = {key: (1 - 1 / ratio) * 100 if ratio is not None else None for key, ratio in ratios.items()}
    archive = ROOT / 'output/rust-tools-retention-completion-20261210-v2-evidence.tar.gz'
    paths = []
    for path in sorted(BASE.rglob('*')):
        if not path.is_file() and not path.is_symlink():
            continue
        relative = path.relative_to(BASE)
        if 'private-state' in relative.parts or 'workspace' in relative.parts or path.suffix == '.private':
            continue
        paths.append(path)
    pins = {str(p.relative_to(ROOT)): sha(p) for p in paths}
    with archive.open('wb') as output, gzip.GzipFile(filename='', fileobj=output, mode='wb', mtime=0) as compressed, tarfile.open(fileobj=compressed, mode='w') as bundle:
        for path in paths:
            info = bundle.gettarinfo(path, arcname=str(path.relative_to(ROOT)))
            info.uid = info.gid = info.mtime = 0
            info.uname = info.gname = ''
            if path.is_symlink():
                bundle.addfile(info)
            else:
                with path.open('rb') as source:
                    bundle.addfile(info, source)
    receipt = {
        'schema': 'cami-retention-completion-diagnostic/1', 'status': 'terminal; one fresh pair only; no further iteration',
        'scope': protocol['scope'], 'complete_equal_quality_pair': complete,
        'conclusion': 'Both fresh arms completed and passed all three cumulative stages.' if complete else 'Fresh diagnostic did not establish a complete equal-quality pair; ratios unavailable.',
        'protocol_sha256': sha(BASE / 'sealed/protocol.json'), 'measurement_commit': protocol['git_commit'],
        'product_commit': 'b629df5f021d97eec4f9785458872277f0625f26', 'author_commit': protocol['author_commit'],
        'model': protocol['model'], 'image': protocol['image'], 'rust_sha256': protocol['rust_sha256'],
        'opencode_sha256': protocol['opencode_sha256'], 'timeout_seconds': protocol['timeout_seconds'],
        'observed_token_budget': protocol['observed_token_budget'], 'limits': protocol['limits'],
        'arms': rows, 'native_over_rust_ratios': ratios, 'rust_reduction_percent': reductions,
        'token_definition': 'input + output + reasoning + cache.read + cache.write, disjoint OpenCode-normalized components summed once per unique assistant ID across the entire session. Repeated cache history is counted again; cumulative stage totals are not added again.',
        'twofold_full_workflow_observed': complete and ratios['full_arm_with_network_seconds'] >= 2,
        'twofold_total_normalized_tokens_observed': complete and ratios['observed_tokens'] >= 2,
        'original_tool_attributable_twofold_goal_established': False,
        'tool_attributable_provider_tokens': None,
        'prior_pair_separate': {'receipt_sha256': sha(OUT.parent / 'rust-tools-retention-20261210-v1/receipt.json'),
                                'arms': [{k: r[k] for k in ('arm', 'graded_pass_stages', 'observed_tokens', 'known_observed_tokens_lower_bound', 'full_workflow_seconds', 'full_arm_with_network_seconds')} for r in old['arms']],
                                'known_combined_tokens_lower_bound': sum(r['known_observed_tokens_lower_bound'] for r in old['arms']),
                                'full_workflow_seconds_sum': sum(r['full_workflow_seconds'] for r in old['arms']),
                                'description': 'Prior censored native and completed Rust remain separate; neither is reused as one side of the fresh pair. Prior full token total remains unknown.'},
        'pair_clock_ledger': load(BASE / 'pair-ledger.json'), 'artifact_pins': pins,
        'evidence_archive': {'path': str(archive.relative_to(ROOT)), 'sha256': sha(archive), 'bytes': archive.stat().st_size},
        'generator_sha256': sha(Path(__file__)),
        'limitations': [
            'One authored development episode, fixed native then Rust order, no repeated runs or holdout. This reports one observation and cannot establish general superiority or reproducible 2x efficacy.',
            'Compares the Rust integration (replacement context tools plus optional working-set retention) with native OpenCode tools, not language execution speed or a retention-only causal effect.',
            'Both use unchanged frozen runtime/configuration, optimized release, batching/native execute, model alias/effort, prompts, BASE, resource limits and oracle. Fresh session/workspace per arm, no oracle exposure or retries by the experiment controller.',
            'Full workflow includes source copying/Git, startup, auth, all model/tool work, archive IO, capture, offline canonical grading and cleanup. Network setup/cleanup shown separately and also included in full_arm_with_network_seconds. Shared runtime/build preparation was reused and is not new per-arm work.',
            'Client span excludes startup/auth/offline grading; includes every turn, IPC/pause/export/ACK and retention overhead. It is not interchangeable with full workflow.',
            'Provider-normalized usage is observed, not provider-attested monetary billing. Hidden retries and exact serialized provider tool/schema token attribution remain unknown. No tool-only token reduction claim.',
            'The pinned OpenCode normalizer maps missing or nonfinite raw provider fields to zero. usage_complete proves completeness of exported normalized session accounting, not completeness of raw-provider fields or billing.',
            'Local session/workspace starts fresh. Remote provider prompt caches are not reset or controlled; all disclosed cache.read/cache.write components remain counted, and fixed execution order can affect latency.',
            'Latency is the entire agent workflow with remote model requests and local tools; summed tool timings/load are descriptive. No isolated profiler run or Rust-only CPU limiter was measured.',
            'Resource monitoring samples every five seconds; short peaks between samples may be missed. Other shared-server services remained running.',
        ],
    }
    (OUT / 'receipt.json').write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + '\n')
    for name in ('protocol.json', 'seal.json', 'episode.json'):
        shutil.copyfile(BASE / 'sealed' / name, OUT / name)
    markdown(receipt)
    print(json.dumps({'complete': complete, 'ratios': ratios, 'reductions_percent': reductions, 'archive': str(archive)}))


def markdown(receipt):
    native, rust = receipt['arms']
    rows = [
        ('Качество cumulative snapshots', f"{native['graded_pass_stages']}/3", f"{rust['graded_pass_stages']}/3"),
        ('Полный workflow + сеть, s', f"{native['full_arm_with_network_seconds']:.3f}", f"{rust['full_arm_with_network_seconds']:.3f}"),
        ('Полный workflow без сети, s', f"{native['full_workflow_seconds']:.3f}", f"{rust['full_workflow_seconds']:.3f}"),
        ('Полный client span, s', f"{native['complete_episode_client_seconds']:.3f}" if native['complete_episode_client_seconds'] is not None else 'неизвестен', f"{rust['complete_episode_client_seconds']:.3f}" if rust['complete_episode_client_seconds'] is not None else 'неизвестен'),
        ('Наблюдаемые токены', str(native['observed_tokens']), str(rust['observed_tokens'])),
    ]
    for key in ('input', 'output', 'reasoning'):
        rows.append((key, str(native['session_token_components'][key]), str(rust['session_token_components'][key])))
    for key in ('read', 'write'):
        rows.append(('cache.' + key, str(native['session_token_components']['cache'][key]), str(rust['session_token_components']['cache'][key])))
    rows.extend([('Уникальные assistant IDs', str(native['assistant_requests']), str(rust['assistant_requests'])),
                 ('Ошибки tool / shell commands', f"{native['failed_tool_calls']} / {native['failed_commands']}", f"{rust['failed_tool_calls']} / {rust['failed_commands']}")])
    if receipt['complete_equal_quality_pair']:
        ratios, reductions = receipt['native_over_rust_ratios'], receipt['rust_reduction_percent']
        time_change = reductions['full_arm_with_network_seconds']
        token_change = reductions['observed_tokens']
        verdict = (f"В этой новой завершённой паре Rust integration {'быстрее' if time_change >= 0 else 'медленнее'} Native "
                   f"на {abs(time_change):.1f}% по полному workflow с сетью (Native/Rust {ratios['full_arm_with_network_seconds']:.3f}×); "
                   f"наблюдаемых токенов {'меньше' if token_change >= 0 else 'больше'} на {abs(token_change):.1f}% "
                   f"(Native/Rust {ratios['observed_tokens']:.3f}×). "
                   f"Client span: {ratios['complete_episode_client_seconds']:.3f}×. Оба варианта прошли 3/3 внешних cumulative snapshots.")
    else:
        verdict = 'Новая пара не дала полного равнокачественного результата; обычные ratios остаются неизвестными.'
    table = '| Метрика | Native | Rust |\n|---|---:|---:|\n' + '\n'.join('| ' + ' | '.join(row) + ' |' for row in rows)
    prior = receipt['prior_pair_separate']
    retention = rust['retention']
    retention_summary = (f"Retention audit Rust: {sum(retention['audit_status_counts'].values())} callbacks, "
                         f"{retention['projected_callbacks']} projections, "
                         f"{retention['audit_status_counts'].get('no-op', 0)} no-op (ещё нет закрытого предыдущего turn), "
                         f"{len(retention['unique_archive_references'])} уникальных archive refs, "
                         f"{retention['history_tool_calls']} recall calls. Audit событий context hook не заменяет запись реальных provider requests.")
    tier_summary = (f"Provider service tier: все {native['assistant_requests']} Native и {rust['assistant_requests']} Rust "
                    'assistant requests имеют default в worker ledger до scrub. Отсутствие tier в sanitized messages не трактуется как отсутствие исходной телеметрии.')
    failure_summaries = []
    for row in receipt['arms']:
        for failure in row['failed_command_details']:
            if 'optional formatter unavailable' in failure['classification']:
                cause = 'не установлен необязательный formatter black; это не ошибка тестов'
            elif 'mock callback rejected' in failure['classification']:
                cause = 'два собственных теста упали из-за неверной сигнатуры mock; агент исправил mock и повторил suite: 290 passed'
            else:
                cause = failure['classification']
            failure_summaries.append(f"{row['arm']}: {cause} (наблюдаемый tool span {failure['observed_tool_seconds']:.3f} s).")
    failures_summary = 'Сбои команд: ' + ' '.join(failure_summaries) + ' Все затраты включены; IDs, команды и raw excerpts сохранены в receipt.'
    narrative = [
        '# Завершённое сравнение Rust integration и Native OpenCode', '', verdict, '',
        '[HTML](report.html) · [PNG](chart.png) · [Receipt](receipt.json) · [Protocol](protocol.json) · [Независимый аудит](independent-audit.json)', '', table, '',
        'Ровно одна новая native → Rust pair, без выбора удачной попытки. Те же frozen Requests BASE, три public prompt, gpt-6.1-sol#high, runtime image, release binary и production settings. Одна session/workspace на вариант, без reset. Одинаковые пределы на весь episode: 1800 s, 2 000 000 observed tokens, 64 шага на turn. Native сохраняет родные batching/execute и read/grep/glob; Rust использует replacement tools и working-set plugin. Shell/patch/execute доступны обоим.', '',
        'Формула общего usage: `input + output + reasoning + cache.read + cache.write`. Компоненты непересекающиеся в нормализации OpenCode; каждый уникальный assistant ID суммируется один раз. Повторно переданный cached context считается снова. Tool-only attribution и денежный счёт неизвестны.', '',
        'В этой паре 2× не достигнуто ни по полному времени, ни по общим наблюдаемым токенам. Исходная цель 2× по времени и tool-attributable tokens остаётся недоказанной. Это наблюдение на одном authored episode, не общее доказательство превосходства.', '',
        'Все три snapshots каждого варианта оцениваются только после остановки worker: 91, 182, 273 cumulative assertions и по два canonical upstream tests. Oracle/reference/future prompts не передаются worker. Все ошибки и retries, раскрытые в raw history, сохранены; controller не повторяет попытки.', '',
        f"Прежняя пара сохранена отдельно: Native 2/3, ≥764 841 tokens с одним aborted usage, 674.097 s workflow; Rust 3/3, 549 433 tokens, 601.323 s. Итого прежняя цена ≥{prior['known_combined_tokens_lower_bound']:,} tokens и {prior['full_workflow_seconds_sum']:.3f} s workflow; полный token total неизвестен. Исходный Native нельзя честно продолжить: private DB удалена, usage последнего assistant отсутствует, T3 terminal snapshot нет. Эти старые затраты не входят в новую paired ratio.", '',
        retention_summary, '', tier_summary, '', failures_summary, '',
        'Мониторинг RAM/disk/load каждые 5 s; guards 768 MiB available и 5 GiB free disk. ' + ' '.join(f"{r['arm']}: min available {r['resource_monitor']['minimum_available_bytes'] / 1024**2:.1f} MiB, min disk {r['resource_monitor']['minimum_free_disk_bytes'] / 1024**3:.2f} GiB, max load1 {r['resource_monitor']['maximum_load_1m']:.2f}, guard events {r['resource_monitor']['guard_breach_count']}." for r in receipt['arms']), '',
        *receipt['limitations'], '',
        f"Protocol SHA-256: `{receipt['protocol_sha256']}`. Rust release: `{receipt['rust_sha256']}`. Evidence: [{receipt['evidence_archive']['path']}](../../{receipt['evidence_archive']['path']}), SHA-256 `{receipt['evidence_archive']['sha256']}`. Raw run: `runs/rust-tools-retention-completion-20261210-v2`.", '',
        'Пересчёт без модельных вызовов: `python3 reports/rust-tools-retention-completion-20261210-v2/make_report.py`; график: `uv run --no-project --with matplotlib==3.10.8 python reports/rust-tools-retention-completion-20261210-v2/plot_report.py`.', '',
    ]
    (OUT / 'REPORT.md').write_text('\n'.join(narrative))
    html_table = '<table><tr><th>Метрика</th><th>Native</th><th>Rust</th></tr>' + ''.join('<tr>' + ''.join('<td>' + html.escape(value) + '</td>' for value in row) + '</tr>' for row in rows) + '</table>'
    (OUT / 'report.html').write_text('<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Rust integration vs Native OpenCode</title><style>body{font:16px/1.6 system-ui;background:#f3f5f7;color:#17212b}main{max-width:1120px;margin:32px auto;background:white;padding:32px;border-radius:12px}img{width:100%;height:auto}table{border-collapse:collapse;width:100%}td,th{padding:10px;text-align:left;border-bottom:1px solid #ddd}p{overflow-wrap:anywhere}a{color:#176980}</style><main><h1>Rust integration vs Native OpenCode</h1><p>' + html.escape(verdict) + '</p><img src="chart.png" alt="One fresh pair: quality, full workflow and observed tokens">' + html_table + ''.join('<p>' + html.escape(p) + '</p>' for p in narrative[8:]) + '<p><a href="REPORT.md">Markdown</a> · <a href="receipt.json">Receipt</a> · <a href="protocol.json">Protocol</a> · <a href="independent-audit.json">Independent audit</a></p></main></html>')


if __name__ == '__main__':
    main()
