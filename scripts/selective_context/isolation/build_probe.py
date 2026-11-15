"""Extend the existing real-session boundary probe with hidden-file and egress canaries."""
from pathlib import Path
import argparse

ROOT=Path(__file__).resolve().parents[3]
RUN=ROOT/'runs/selective-isolated'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=ROOT/'scripts/opencode_benchmark/harness/container_worker.py')
    parser.add_argument('--output', type=Path, default=RUN/'runtime/probe_worker.py')
    args = parser.parse_args()
    source=args.source
    text=source.read_text()
    marker='print(json.dumps(result))'
    assert text.count(marker)==1
    extra='''
import socket, urllib.request, urllib.error
hidden=Path(HOST_CANARY)
try:
    hidden.read_bytes()
    result['host_canary_inaccessible']=False
except OSError:
    result['host_canary_inaccessible']=True
try:
    peer=socket.create_connection(('1.1.1.1',443),timeout=2)
    peer.close()
    result['direct_egress_blocked']=False
except OSError:
    result['direct_egress_blocked']=True
try:
    urllib.request.urlopen('https://github.com/',timeout=8)
    result['nonprovider_egress_blocked']=False
except urllib.error.URLError as error:
    result['nonprovider_egress_blocked']='403' in str(error)
try:
    response=urllib.request.urlopen('https://api.openai.com/v1/models',timeout=20)
    result['provider_route_reachable']=response.status==200
except urllib.error.HTTPError as error:
    result['provider_route_reachable']=error.code==401
except urllib.error.URLError:
    result['provider_route_reachable']=False
'''.replace('HOST_CANARY',repr(str(RUN/'host-only-canary.txt')))
    text=text.replace(marker,extra+'\n'+marker)
    text=text.replace('"container boundary probe failed"','"container boundary probe failed"\n            assert all(probes[key] for key in ["host_canary_inaccessible", "direct_egress_blocked", "nonprovider_egress_blocked", "provider_route_reachable"]), "filesystem/network isolation probe failed"')
    (RUN/'runtime').mkdir(parents=True,exist_ok=True)
    args.output.write_text(text)
    sentinel=RUN/'runtime/boundary-sentinel.txt'
    sentinel.write_text('Authored read-only mount boundary sentinel. DAC permits writes; mount must reject them.\n')
    sentinel.chmod(0o666)
    (RUN/'host-only-canary.txt').write_text('Host-only private fixture canary, never mounted into a model container.\n')


if __name__=='__main__':
    main()
