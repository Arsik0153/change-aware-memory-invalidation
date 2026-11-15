"""Source-packet adaptation of the proven container lifecycle, with provider-only egress."""
import argparse
import json
from pathlib import Path
import re
import sys

HARNESS = Path(__file__).resolve().parents[2] / 'opencode_benchmark/harness'
sys.path.insert(0, str(HARNESS))
import importlib.util  # noqa: E402
_spec = importlib.util.spec_from_file_location('cami_isolated_lifecycle', HARNESS / 'container_session.py')
lifecycle = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lifecycle)


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument('--isolated-network', required=True)
    parser.add_argument('--provider-proxy', default='http://provider-proxy:8080')
    parser.add_argument('--probe-worker', type=Path)
    parser.add_argument('--native-mode', choices=['plain', 'initial', 'working-set', 'incremental'])
    parser.add_argument('--native-worker', type=Path)
    parser.add_argument('--capacity-fixture', action='store_true')
    args, remainder = parser.parse_known_args()
    if re.fullmatch(r'cami-selective-owned-[a-f0-9]+', args.isolated_network) is None:
        raise ValueError('owned internal network required')
    if args.provider_proxy != 'http://provider-proxy:8080':
        raise ValueError('fixed provider proxy authority required')
    if '--arm' not in remainder or remainder[remainder.index('--arm') + 1] != 'plain':
        raise ValueError('source-packet study uses identical plain native tool configuration in both arms')
    original = lifecycle.command
    if args.native_mode:
        if not args.native_worker or not args.native_worker.is_file():
            raise ValueError('explicit generated native worker required')
        configuration = lifecycle.configuration

        def native_configuration(*arguments, **options):
            result = configuration(*arguments, **options)
            result['plugins'].append('/opt/cami-context')
            if args.capacity_fixture:
                result['plugins'].append('/opt/capacity-control')
            result.setdefault('providers', {}).setdefault('openai', {})['settings'] = {
                'transport': 'http', 'encoding': 'none'}
            result['agents']['research']['system'] += (
                ' If CAMI source excerpts are supplied, use them as partial current-source context. '
                'A repeated-source reference is valid only with the full matching source in this request. '
                'Read more source with native tools when needed; source snapshots may differ after edits.')
            return result

        lifecycle.configuration = native_configuration

    def command(argv, **options):
        if argv[:len(lifecycle.DOCKER) + 1] == [*lifecycle.DOCKER, 'run']:
            # Source retrieval runs on the host before model admission. Neither arm
            # needs CAMI implementation code mounted into the agent container.
            changed = []
            i = 0
            while i < len(argv):
                if argv[i] == '--mount':
                    mount = argv[i + 1]
                    if 'dst=/opt/cami-src,' in mount or 'dst=/opt/memory-adapter,' in mount:
                        i += 2
                        continue
                    if args.probe_worker and 'dst=/opt/harness/container_worker.py,' in mount:
                        mount = 'type=bind,src=' + str(args.probe_worker.resolve()) + ',dst=/opt/harness/container_worker.py,readonly'
                    if args.native_mode and 'dst=/opt/harness/container_worker.py,' in mount:
                        mount = 'type=bind,src=' + str(args.native_worker.resolve()) + ',dst=/opt/harness/container_worker.py,readonly'
                    if args.probe_worker and 'dst=/opt/boundary-sentinel,' in mount:
                        mount = 'type=bind,src=' + str(args.probe_worker.resolve().parent / 'boundary-sentinel.txt') + ',dst=/opt/boundary-sentinel,readonly'
                    changed.extend(['--mount', mount])
                    i += 2
                    continue
                changed.append(argv[i])
                i += 1
            insertion = changed.index('--entrypoint')
            environment = ['--network', args.isolated_network]
            for key in ['HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'http_proxy', 'https_proxy', 'all_proxy']:
                environment += ['--env', key + '=' + args.provider_proxy]
            for key in ['NO_PROXY', 'no_proxy']:
                environment += ['--env', key + '=localhost,127.0.0.1']
            if args.native_mode:
                environment += ['--env', 'CAMI_CONTEXT_PROFILES=/state/cami-profiles',
                                '--env', 'CAMI_NATIVE_MODE=' + args.native_mode]
            if args.capacity_fixture:
                environment += ['--mount', 'type=bind,src=' + str(Path(__file__).resolve().parent/'capacity_plugin')
                                + ',dst=/opt/capacity-control,readonly']
            argv = changed[:insertion] + environment + changed[insertion:]
        return original(argv, **options)

    lifecycle.command = command
    sys.argv = [sys.argv[0], *remainder]
    try:
        lifecycle.main()
    finally:
        if '--out' in remainder:
            manifest = Path(remainder[remainder.index('--out') + 1]) / 'manifest.json'
            if manifest.exists():
                value = json.loads(manifest.read_text())
                value['isolation_overrides'] = {'internal_network': args.isolated_network,
                    'egress': 'opaque HTTPS CONNECT only to pinned provider allowlist',
                    'host_source_adapter_mounts': False, 'native_mode': args.native_mode,
                    'runtime_code': 'installed pinned image; legacy host inventories are unused identity guards'}
                value['limitations'] = [
                    'Docker/controller/proxy CPU lies outside agent cgroup; full wall time includes its waits.',
                    'Private credential state shares the tool UID; framework external-directory deny is not OS secret isolation.',
                    'No gold, hidden-test, host repository, future Git history or Docker socket mounts.',
                    'Native source helpers/plugin are installed in the pinned image and identical in all arms.']
                manifest.write_text(json.dumps(value, indent=2) + '\n')


if __name__ == '__main__':
    main()
