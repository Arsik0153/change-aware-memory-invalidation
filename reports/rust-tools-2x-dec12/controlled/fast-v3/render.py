"""Aggregate-only public rendering; raw requests and source remain private."""
import collections
import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
OUT = Path(__file__).resolve().parent
RUN = ROOT / 'runs/dec12-source-v3-screen'
data = json.loads((RUN / 'analysis.json').read_text())
workflow = json.loads((RUN / 'workflow.json').read_text())
rows, groups = [], collections.defaultdict(list)
for source in data['rows']:
    row = {key: source[key] for key in ('arm', 'route', 'case', 'client_seconds', 'shared_arm_startup_seconds', 'outcome', 'inventory_valid', 'schemas_match_frozen', 'tool_rounds', 'provider_stub_requests', 'first_response', 'final_response', 'tool_union_seconds', 'generated_call_tokens_proxy_once', 'fallback_rounds')}
    row['fatal_tool_errors'] = source['summary']['failed_tool_calls']
    row['failed_shell_commands'] = source['summary']['failed_commands']
    row['tool_fields_tokens_estimate'] = sum(value['repeated_tool_fields_tokens_proxy'] for value in source['counts']['requests'])
    row['full_raw_request_tokens_estimate'] = sum(value['actual_raw_body_tokens_proxy'] for value in source['counts']['requests'])
    row['raw_request_bytes'] = sum(value['raw_bytes'] for value in source['timeline'])
    row['controller_failure'] = row['route'] == 'native-direct' and row['case'] in ('tiny', 'ordinary')
    rows.append(row)
    groups[row['route']].append(row)
summary = {route: {'traces': len(items), 'first_correct': sum(item['first_response']['correct'] for item in items),
    'final_correct': sum(item['final_response']['correct'] for item in items), 'tool_rounds': sum(item['tool_rounds'] for item in items),
    'tool_union_seconds': sum(item['tool_union_seconds'] for item in items),
    'tool_fields_tokens_estimate': sum(item['tool_fields_tokens_estimate'] for item in items),
    'generated_call_tokens_estimate_once': sum(item['generated_call_tokens_proxy_once'] for item in items)} for route, items in groups.items()}
receipt = {'schema': 'cami-v3-public-screen/1', 'rows': rows, 'summary': summary, 'capture_proof': data['capture_proof'],
    'workflow': workflow, 'oracle_seconds': data['oracle_seconds'], 'real_model_calls': 0, 'real_credentials_read': False,
    'provider_billed_tokens': None, 'actual_tool_attributable_provider_tokens': None, 'efficacy_claim_allowed': False,
    'controller_failures_retained': ['native-direct tiny: escaped-space regex rejected', 'native-direct ordinary: escaped-space regex rejected']}
receipt['validation_convention'] = {'strict_original_byte_span_or_explicit_absence': 34, 'native_presented_lines_only': 1,
    'native_line_endings_attested': False, 'required_trailing_terminator_excluded': True,
    'schema_validation': 'post-send actual request comparison; hook expected-match field was null', 'all_input_pins_unchanged': 110}
(OUT / 'receipt.json').write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + '\n')
labels = {'native-shell': 'OpenCode: компактная оболочка', 'v2-best': 'Rust V2: имя из запроса', 'v3-query': 'Rust V3: буквальный поиск',
          'v2-query': 'V2: тот же буквальный запрос', 'native-direct': 'OpenCode: прямые инструменты'}
main = ['native-shell', 'v2-best', 'v3-query']
document = ['<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Проверка V3 без модели</title><body style="margin:0;background:transparent;color:var(--foreground,#192638);font:14px system-ui,sans-serif"><article style="max-width:728px;width:100%"><h1 style="font-size:21px;margin:0 0 8px">V3: получение исходника без модели</h1><p style="line-height:1.45;margin:0 0 14px">Восемь заранее выбранных случаев. Итоговые исходники и заявленные диапазоны проверены. <strong>Реальных вызовов модели: 0.</strong></p>']
colors = ['var(--chart-1,#3776bd)', 'var(--chart-2,#a56a21)', 'var(--chart-3,#248575)']
for metric, title, unit in [('tool_union_seconds', 'Сумма времени выполнения инструментов', ' с'), ('tool_fields_tokens_estimate', 'Переданные поля инструментов: оценка токенов', '')]:
    maximum = max(summary[route][metric] for route in main)
    document.append('<section style="margin:16px 0"><h2 style="font-size:16px;margin:0 0 8px">' + title + '</h2>')
    for route, color in zip(main, colors):
        value = summary[route][metric]
        text = f'{value:.3f}'.replace('.', ',') if unit else f'{value:,}'.replace(',', ' ')
        document.append(f'<div style="margin:8px 0"><div style="display:flex;justify-content:space-between;gap:12px"><span>{labels[route]}</span><strong>{text}{unit}</strong></div><div style="height:11px;width:{value/maximum*100:.2f}%;background:{color};margin-top:3px;border-radius:2px"></div></div>')
    document.append('</section>')
document.append('<section style="font-size:13px;line-height:1.6;margin:14px 0"><strong>Первый ответ корректен / раунды инструментов</strong><br>' + '<br>'.join(f'{labels[route]}: {summary[route]["first_correct"]}/8 · {summary[route]["tool_rounds"]} раундов' for route in main) + '</section>')
document.append('<p style="font-size:12px;line-height:1.45;color:var(--muted-foreground,#606d80)">Это авторский повтор вызовов, а не самостоятельное решение модели. Семь случаев относятся к одному проекту. Оценка o200k_base не является атрибуцией токенов провайдера.</p><p style="font-size:12px;line-height:1.45;color:var(--muted-foreground,#606d80)">Два дополнительных прямых вызова grep завершились ошибкой контроллера и восстановлением; они сохранены и не считаются конкурентной прямой веткой. Подробности и все строки — в README.md и receipt.json.</p></article></body></html>')
(OUT / 'comparison.html').write_text(''.join(document))
