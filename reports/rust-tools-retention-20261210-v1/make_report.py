"""Read the two terminal attempts and write the diagnostic receipt."""
import collections
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'runs/rust-tools-retention-episode-20261210-v1'
OUT = Path(__file__).resolve().parent


def load(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def arm(name):
    folder = BASE / name / 'attempt'
    result = load(folder / 'result.json')
    manifest = load(folder / 'evidence/manifest.json')
    timing = load(folder / 'timing.json')
    controller = load(folder / 'episode/controller.json')
    messages = load(folder / 'evidence/messages.json')
    assistants = [m for m in messages if m.get('type') == 'assistant']
    ids = [m['id'] for m in assistants]
    assert len(ids) == len(set(ids)) == result['assistant_requests']
    stages = []
    for row in result['episode_turns']:
        stage = {'turn_id': row['turn_id'], 'status': row['status'],
                 'quality': row['quality'] if row['status'] == 'graded' else None,
                 'acceptance_checks': row.get('acceptance_checks_executed'),
                 'upstream_tests': row.get('regression_counts'),
                 'observed_token_delta': row.get('observed_token_delta')}
        path = folder / 'episode' / row['turn_id'] / 'evidence/receipt.json'
        if path.exists():
            receipt = load(path)
            capture = load(path.parents[1] / 'capture.json')
            assert capture['status'] == 'captured' and capture['pause_confirmed'] and capture['unpause_confirmed']
            stage.update(client_seconds=receipt['client_seconds'],
                         cumulative_observed_tokens=receipt['cumulative_usage']['observed_tokens'],
                         normalized_token_delta=receipt['normalized_token_delta'],
                         assistant_ids=receipt['terminal_fence']['assistant_ids'],
                         user_id=receipt['terminal_fence']['user_id'], idle_id=receipt['terminal_fence']['idle_id'],
                         capture_seconds=capture['seconds'])
        stages.append(stage)
    audit_path = folder / 'evidence/retention-audit.jsonl'
    audit = [json.loads(line) for line in audit_path.read_text().splitlines()] if audit_path.exists() else []
    projected = [row for row in audit if row.get('status') == 'projected']
    network_times = {kind: load(BASE / name / 'network' / (kind + '-time.json'))['seconds']
                     for kind in ('setup', 'cleanup')}
    return {'arm': name, 'operational': result['operational'], 'usage_complete': result['usage_complete'],
            'quality': result['quality'], 'graded_pass_stages': sum(s['quality'] is True for s in stages),
            'captured_stages': sum('user_id' in s for s in stages), 'planned_stages': 3,
            'failure_classification': 'planned_observed_token_threshold' if name == 'native' else manifest.get('error'),
            'worker_error': manifest.get('error'), 'controller_error': result.get('error'),
            'observed_tokens': result['observed_tokens'],
            'known_observed_tokens_lower_bound': result['known_observed_tokens'],
            'session_token_components': result['session_tokens'],
            'assistant_requests': len(ids), 'assistant_ids': ids,
            'incomplete_assistant_ids': [m['id'] for m in assistants if not m.get('time', {}).get('completed') or m.get('error')],
            'complete_episode_client_seconds': result['phases']['agent_interval_seconds'],
            'completed_turn_client_seconds_sum': sum(s.get('client_seconds', 0) for s in stages),
            'episode_controller_seconds': controller['seconds'], 'full_workflow_seconds': timing['seconds'],
            'network_seconds': network_times,
            'full_arm_with_network_seconds': timing['seconds'] + sum(network_times.values()),
            'stages': stages,
            'cleanup': {'container_removed': result['container_cleanup_proven'], 'private_state_removed': result['state_removed']},
            'retention': {'audit_status_counts': dict(collections.Counter(row.get('status') for row in audit)),
                          'reason_counts': dict(collections.Counter(row.get('reason') for row in audit if row.get('reason'))),
                          'projected_callbacks': len(projected),
                          'unique_incoming_context_hashes': len({row['original_messages_sha256'] for row in projected}),
                          'unique_projected_context_hashes': len({row['projected_messages_sha256'] for row in projected}),
                          'archived_exchange_occurrences_across_callbacks': sum(row['archived_groups'] for row in projected),
                          'unique_archive_references': sorted({ref for row in projected for ref in row['archive_refs']}),
                          'history_tool_calls': sum(t['name'] == 'code_tools_code_history' for t in result['tools']),
                          'callback_elapsed_ms_sum': sum(row.get('elapsed_ms', 0) for row in audit),
                          'scope': 'Context-hook audit events. Actual paid provider request serialization and token attribution are not observed.'},
            'failed_tool_calls': result['failed_tool_calls'], 'failed_commands': result['failed_commands']}


def main():
    protocol = load(BASE / 'sealed/protocol.json')
    rows = [arm(name) for name in ('native', 'rust')]
    paths = [BASE / name for name in ('admission.json', 'native-classification.json', 'second-arm-policy.json', 'pair-ledger.json',
                                     'catalog/readiness.json', 'catalog/binding.json', 'setup/receipt.json')]
    for name in ('native', 'rust'):
        folder = BASE / name / 'attempt'
        paths.extend(folder / relative for relative in ('result.json', 'timing.json', 'container-remove.json',
            'evidence/manifest.json', 'evidence/messages.json', 'evidence/session.json', 'evidence/binding.json',
            'episode/controller.json', 'episode/outcomes.json'))
        paths.extend(sorted((folder / 'episode').glob('*/capture.json')))
        paths.extend(sorted((folder / 'episode').glob('*/evidence/receipt.json')))
        if (folder / 'evidence/retention-audit.jsonl').exists():
            paths.append(folder / 'evidence/retention-audit.jsonl')
    receipt = {'schema': 'cami-retention-terminal-diagnostic/1',
        'conclusion': 'Rust completed and passed all three stages. Native reached the declared token threshold during turn 3 after two passing stages. A complete-episode efficacy ratio is unavailable.',
        'scope': protocol['scope'], 'protocol_sha256': sha(BASE / 'sealed/protocol.json'),
        'measurement_commit': protocol['git_commit'], 'product_commit': 'b629df5f021d97eec4f9785458872277f0625f26',
        'author_commit': protocol['author_commit'], 'model': protocol['model'], 'image': protocol['image'],
        'limits': protocol['limits'], 'arms': rows,
        'pair_clock_ledger': load(BASE / 'pair-ledger.json'),
        'report_generator_sha256': sha(Path(__file__)),
        'ordinary_complete_episode_time_ratio': None, 'ordinary_complete_episode_token_ratio': None,
        'tool_attributable_provider_tokens': None,
        'artifact_pins': {str(path.relative_to(ROOT)): sha(path) for path in paths},
        'limitations': ['One disclosed authored diagnostic pair with fixed native then Rust order. No heldout, production or confirmatory efficacy claim.',
            'Native turn 3 was submitted without a sealed terminal snapshot and remains ungraded. Its total usage is unknown beyond the final observed lower bound.',
            'Native complete-episode client latency is unavailable. Full workflow and controller wall times remain measured.',
            'Observed normalized token components are not provider-attested billing. Hidden retries and exact provider tool/schema token attribution remain unknown.',
            'Projected callback counts come from retention audit events. Actual provider serialization was captured only by separate zero-model controls.',
            'The candidate combines replacement named-context tools and working-set retention; this pair does not isolate a causal retention-only effect.',
            'Runner outcomes retain a fallback costs string on graded rows; captured receipts provide the authoritative complete stage usage. No costs are treated as zero.',
            'Large explicit recall pages can encounter the native OpenCode output cap; smaller pages and continuation remain available.'],
        'status': 'terminal; no further model runs or product improvements authorized in this scope'}
    (OUT / 'receipt.json').write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + '\n')
    for name in ('protocol.json', 'seal.json', 'episode.json'):
        shutil.copyfile(BASE / 'sealed' / name, OUT / name)
    print(json.dumps({'receipt': str(OUT / 'receipt.json'), 'arms': [{k: row[k] for k in ('arm', 'graded_pass_stages', 'observed_tokens', 'known_observed_tokens_lower_bound', 'complete_episode_client_seconds', 'full_workflow_seconds')} for row in rows]}, indent=2))


if __name__ == '__main__':
    main()
