"""Opaque HTTPS CONNECT relay restricted to the model provider; no header/body logging."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
from pathlib import Path
import select
import socket
import time
from urllib.parse import urlsplit

ALLOWED = frozenset({'api.openai.com', 'chatgpt.com', 'auth.openai.com'})
LOG = Path('/evidence/proxy.jsonl')


def target(authority):
    value = urlsplit('//' + authority)
    if value.username or value.password or value.path or value.query or value.fragment:
        raise ValueError('authority required')
    host = (value.hostname or '').lower()
    if host not in ALLOWED or value.port != 443:
        raise ValueError('provider HTTPS endpoint required')
    return host


def connect(host):
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    for family, socktype, protocol, _, address in addresses:
        if not ipaddress.ip_address(address[0]).is_global:
            raise ValueError('nonpublic provider address')
    for family, socktype, protocol, _, address in addresses:
        peer = socket.socket(family, socktype, protocol)
        peer.settimeout(20)
        try:
            peer.connect(address)
            return peer
        except OSError:
            peer.close()
    raise OSError('provider connection unavailable')


def record(decision, host=None):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open('a') as stream:
        stream.write(json.dumps({'time_ns': time.time_ns(), 'decision': decision,
                                 'provider_host': host if host in ALLOWED else None}) + '\n')


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == '/health':
            self.send_response(200)
            self.send_header('Content-Length', '2')
            self.end_headers()
            self.wfile.write(b'ok')
        else:
            self.send_error(405)

    def do_CONNECT(self):
        try:
            host = target(self.path)
        except ValueError:
            record('blocked')
            self.send_error(403)
            return
        try:
            peer = connect(host)
        except (OSError, ValueError):
            record('provider_connect_failed', host)
            self.send_error(502)
            return
        record('allowed', host)
        self.send_response(200, 'Connection Established')
        self.end_headers()
        self.wfile.flush()
        self.connection.settimeout(300)
        peer.settimeout(300)
        last = time.monotonic()
        try:
            while time.monotonic() - last < 900:
                ready, _, _ = select.select([self.connection, peer], [], [], 30)
                for source in ready:
                    data = source.recv(65536)
                    if not data:
                        return
                    (peer if source is self.connection else self.connection).sendall(data)
                    last = time.monotonic()
        except (OSError, ValueError):
            pass
        finally:
            peer.close()
            self.close_connection = True


if __name__ == '__main__':
    ThreadingHTTPServer(('0.0.0.0', 8080), Handler).serve_forever()
