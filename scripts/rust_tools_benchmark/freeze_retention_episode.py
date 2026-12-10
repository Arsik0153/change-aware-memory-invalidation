"""Seal the single approved working-set development pair; never calls a model."""
import argparse
import json
from pathlib import Path
import shutil

import episode
import real_cases
import run


def copy_file(source, destination, executable=False):
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
    destination.chmod(0o555 if executable else 0o444)
    return destination.resolve()


def freeze(args):
    status = run.call(['git', 'status', '--porcelain', '--untracked-files=no'])
    if status['returncode'] or status['stdout'].strip():
        raise ValueError('commit tracked changes before prospective freeze')
    commit = run.call(['git', 'rev-parse', 'HEAD'])['stdout'].strip()
    author_files = run.call(['git', 'ls-tree', '-r', '--name-only', args.author_commit, '--',
                             str(args.stage_manifest.resolve().parent.relative_to(run.ROOT))])
    if author_files['returncode'] or not author_files['stdout'].strip():
        raise ValueError('author assets need an exact committed identity')
    author_diff = run.call(['git', 'diff', '--exit-code', args.author_commit, '--',
                            str(args.stage_manifest.resolve().parent.relative_to(run.ROOT))])
    if author_diff['returncode']:
        raise ValueError('author assets differ from their reviewed commit')
    tasks = real_cases.load_tasks(args.stage_manifest, args.real_preparation, args.runtime_images)
    plan = run.load(args.manifest)
    plan.update(timeout_seconds=900, observed_token_budget=750000)
    first = episode.validate(plan, {task['id']: task for task in tasks})
    if len(plan['turns']) != 3:
        raise ValueError('only the approved three-turn pair is admitted')
    proof = run.load(args.proof)
    plugin_source = run.ROOT / 'integrations/opencode/working_set_plugin'
    plugin_pins = {path.name: run.sha(path) for path in sorted(plugin_source.iterdir())
                   if path.is_file() and not path.name.endswith('.test.js')
                   and (path.name == 'package.json' or path.suffix == '.js')}
    task_env_pins = {name: run.sha(args.task_env_plugin / name) for name in ('index.js', 'package.json')}
    required = ('passed', 'raw_history_unchanged', 'exact_original_recall',
                'changed_live_source_not_substituted')
    if (not all(proof.get(key) is True for key in required) or proof.get('real_model_calls') != 0
            or proof.get('rust_sha256') != run.sha(args.rust_binary)
            or proof.get('opencode_sha256') != run.sha(args.opencode_binary)
            or proof.get('image') != first['runtime_image']
            or proof.get('plugin_sha256') != plugin_pins
            or proof.get('task_env_sha256') != task_env_pins
            or proof.get('task_env_trust_sha256') != run.sha(args.trust_manifest)):
        raise ValueError('same-image, same-binary actual projection/recall proof required')
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=False)
    runtime = args.out / 'runtime'
    opencode = copy_file(args.opencode_binary, runtime / 'opencode', True)
    binary = copy_file(args.rust_binary, runtime / 'code-tools', True)
    plugin = runtime / 'working-set-plugin'
    for source in sorted(plugin_source.iterdir()):
        if source.name in plugin_pins:
            copy_file(source, plugin / source.name)
    task_env = runtime / 'task-env-plugin'
    for name in ('index.js', 'package.json'):
        copy_file(args.task_env_plugin / name, task_env / name)
    trust = copy_file(args.trust_manifest, runtime / 'trust.json')
    proof_path = copy_file(args.proof, runtime / 'projection-recall-proof.json')
    # One immutable canonical BASE serves every cumulative stage; live runs copy it once.
    fixture = args.out / 'fixture'
    shutil.copytree(first['fixture'], fixture, symlinks=True)
    if real_cases.inventory(fixture, first['symlinks']) != first['fixture_inventory']:
        raise ValueError('frozen BASE differs from canonical admission')
    for task in tasks:
        task['fixture'] = str(fixture)
    configurations = {arm: run.configuration(arm, 'replacement', 64, 'context') for arm in ('native', 'rust')}
    candidate = configurations['rust']
    candidate['plugins'].append('/opt/working-set-plugin')
    command = candidate['mcp']['servers']['code_tools']['command']
    command[command.index('context')] = 'working-set'
    command.extend(['--history-root', '/state/retention-archive'])
    files = {str(path.resolve()): run.sha(path) for path in sorted(runtime.rglob('*')) if path.is_file()}
    for directory in sorted(runtime.rglob('*'), reverse=True):
        if directory.is_dir():
            directory.chmod(0o555)
    runtime.chmod(0o555)
    run.save(args.out / 'episode.json', plan)
    protocol = {
        'schema': 'cami-retention-episode-development/1',
        'scope': 'One disclosed authored Requests three-turn diagnostic pair; no heldout, production or efficacy claim.',
        'git_commit': commit, 'author_commit': args.author_commit,
        'image': first['runtime_image'], 'model': {'providerID': 'openai', 'id': 'gpt-6.1-sol', 'variant': 'high'},
        'model_pin_limit': 'Installed provider alias, not immutable provider-attested weights.',
        'opencode_binary': str(opencode), 'opencode_sha256': run.sha(opencode),
        'rust_binary': str(binary), 'rust_sha256': run.sha(binary),
        'source_pins': run.source_pins(), 'tasks': tasks,
        'candidate_profile': 'replacement', 'rust_profile': 'working-set', 'configurations': configurations,
        'timeout_seconds': 900, 'observed_token_budget': 750000,
        'limits': {'scope': 'whole three-turn episode', 'agent_steps_per_turn': 64,
                   'observed_tokens': 'input+output+reasoning+cache.read+cache.write, final cumulative total once; threshold may overshoot',
                   'provider_request_limit': None},
        'attempts': [{'id': plan['id'] + '-' + arm, 'arm': arm} for arm in ('native', 'rust')],
        'retention_runtime': {'task_env_plugin': str(task_env), 'plugin': str(plugin),
                              'trust_manifest': str(trust), 'proof': str(proof_path), 'file_pins': files},
        'real_manifest': {'path': str(args.stage_manifest.resolve()), 'sha256': run.sha(args.stage_manifest)},
        'episode_manifest': {'path': str(args.out / 'episode.json'), 'sha256': run.sha(args.out / 'episode.json')},
        'runtime_images': {'path': str(args.runtime_images.resolve()), 'sha256': run.sha(args.runtime_images)},
        'primary': {'time': 'Complete episode client span including all turns, history/archive IO, catalog, recall, fallback and IPC/pause/export/ACK.',
                    'time_field': 'phases.agent_interval_seconds',
                    'tokens': 'Complete observed disjoint session input/output/reasoning/cache.read/cache.write; unknown remains unknown.',
                    'comparison': 'One ordered native then Rust pair; descriptive diagnostic only, never a 2x efficacy result.'},
        'secondary': {'time': 'Full experiment wall time also includes source/setup/startup/auth/artifacts/grade/cleanup; network shared setup separately recorded.',
                      'time_field': 'timing.seconds', 'tool_attributable_provider_tokens': None},
        'fairness': ['Same BASE, prompts, model/effort, runtime image, limits and common proxy adapter; fresh state per arm.',
                     'Current public prompt only crosses host-to-worker JSONL; future prompts, graders and reference patches stay host-only.',
                     'One session/workspace per episode; no live source reset or repair; sealed per-turn snapshots grade only after container removal.',
                     'All failures, unknown usage and partial attempts retained; no retries or additional pairs without PM instruction.'],
        'paid_execution_authorized': False,
    }
    run.save(args.out / 'protocol.json', protocol)
    run.save(args.out / 'seal.json', {'sha256': run.sha(args.out / 'protocol.json')})
    for name in ('protocol.json', 'seal.json', 'episode.json'):
        (args.out / name).chmod(0o444)
    run.verify(args.out / 'protocol.json')
    print(json.dumps({'protocol': str(args.out / 'protocol.json'), 'sha256': run.sha(args.out / 'protocol.json'),
                      'commit': commit, 'author_commit': args.author_commit, 'model_calls': 0}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('stage-manifest', 'manifest', 'real-preparation', 'runtime-images', 'proof',
                 'rust-binary', 'opencode-binary', 'task-env-plugin', 'trust-manifest', 'out'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--author-commit', required=True)
    freeze(parser.parse_args())


if __name__ == '__main__':
    main()
