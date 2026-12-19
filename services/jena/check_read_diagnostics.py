"""Exercise read diagnostics on a fresh loopback Jena and an owned Gunicorn verifier.

Run with the sibling API environment. No existing server, credentials or dataset
are used. Only the test's own identity process is stopped during the outage.
"""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import logging
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time

import requests


def port():
    """Select an ephemeral loopback port for the disposable process."""
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def start(command, url, log, env, directory):
    """Wait for readiness or clean up a failed child before returning."""
    process = subprocess.Popen(command, cwd=directory, env=env, stdin=subprocess.DEVNULL,
                               stdout=log, stderr=log)
    try:
        for _ in range(150):
            if process.poll() is not None:
                raise RuntimeError('Disposable service exited before readiness')
            try:
                if requests.get(url, timeout=.3, allow_redirects=False).status_code == 200:
                    return process
            except requests.RequestException:
                pass
            time.sleep(.1)
        raise TimeoutError('Disposable service startup timed out')
    except BaseException:
        stop(process)
        raise


def stop(process):
    """Drain only the process started by this test."""
    if process is not None and process.poll() is None:
        process.terminate()
        process.wait(timeout=80)


def run(distribution, directory, idle_rounds, keep_alive, concurrency, strict):
    """Exercise real token checks and Jena reads and compare safe request IDs."""
    root = Path(__file__).resolve().parents[2]
    identity_port, jena_port = port(), port()
    assert jena_port != identity_port
    base = f'http://127.0.0.1:{jena_port}'
    verifier = f'127.0.0.1:{identity_port}'
    keys = {name: secrets.token_hex(32) for name in ('identity', 'service', 'bootstrap', 'fulltext')}
    env = dict(PATH=os.environ['PATH'], HOME=str(directory), JAVA_HOME=os.environ['JAVA_HOME'],
               JAVA_HEAP_MB='512', OLDAP_BACKEND='jena', OLDAP_JENA_DIAGNOSTICS='1',
               OLDAP_JENA_URL=base + '/tx', OLDAP_ACCESS_JWT_SECRET=secrets.token_hex(32),
               PYTHONDONTWRITEBYTECODE='1', NO_PROXY='*',
               PYTHONPATH=os.pathsep.join(map(str, (root, root.parent / 'oldap-api',
                                                     root.parent / 'oldap-setup/scripts'))))
    env.update({'OLDAP_JENA_' + k.upper() + '_KEY': v for k, v in keys.items()})
    os.environ.update(env)
    sys.path[:0] = env['PYTHONPATH'].split(os.pathsep)
    log_path = directory / 'diagnostics.log'
    logging.basicConfig(filename=log_path, level=logging.WARNING)
    from oldaplib.src.authentication import AuthorizationContext, TokenCodec
    from oldaplib.src.helpers.oldaperror import OldapErrorConfiguration
    from oldaplib.src.jena_connection import JenaConnection
    from oldap_api.jena_diagnostics import register_jena_diagnostics
    from flask import Flask

    config = directory / 'service.properties'
    config.write_text(f'dataset={directory / "data"}\nport={jena_port}\ntransactionLifetimeMillis=30000\n'
                      f'identityUrl=http://{verifier}/internal/jena/identity\n'
                      + ''.join(f'{k}Secret={v}\n' for k, v in keys.items()))
    config.chmod(0o600)
    token = TokenCodec.from_environment().issue_access_token(AuthorizationContext.from_claims(
        user_id='diag', user_iri='urn:diag:reader', claims={'inProject': {}, 'hasRole': {}}))
    app = Flask(__name__)
    register_jena_diagnostics(app)

    @app.get('/probe')
    def probe():
        """Use the real transport without seeding application data."""
        try:
            result = JenaConnection(token=token).query('ASK {} # PRIVATE_QUERY_SENTINEL')
            assert result['boolean']
            return '', 200
        except OldapErrorConfiguration:
            return '', 503

    def read(_=None):
        with app.test_client() as client:
            response = client.get('/probe')
            return response.status_code, response.headers['X-Request-ID']

    command = [sys.executable, '-m', 'gunicorn', '--workers=1', '--threads=2',
               '--bind', verifier, '--timeout=15', f'--keep-alive={keep_alive}', 'jena_identity:create_app()']
    ready = f'http://{verifier}/_ready'
    identity = jena = None
    with (directory / 'identity.log').open('a') as log, (directory / 'jena.log').open('a') as jena_log:
        try:
            identity = start(command, ready, log, env, directory)
            jena = start([str(distribution / 'start'), str(config), '--init'],
                         base + '/health', jena_log, env, directory)
            rows = [read()]
            print('cold', rows[0][0], flush=True)
            with ThreadPoolExecutor(max_workers=concurrency) as pool:
                rows.extend(pool.map(read, range(80)))
                print('parallel', Counter(code for code, _ in rows[1:]), flush=True)
                # Gunicorn expires idle sockets after two seconds by default.
                pauses = [.25, 1.9, 2, 2.05, 3, 5] + [1.99, 1.995, 1.999, 2.0] * idle_rounds
                if concurrency > 8:
                    pauses.extend([.9, .99, 1, 1.01, 1.1, 1.98, 1.99, 2, 2.01])
                for pause in pauses:
                    time.sleep(pause)
                    batch = list(pool.map(read, range(concurrency)))
                    rows.extend(batch)
                    print('pause', pause, Counter(code for code, _ in batch), flush=True)
            stop(identity)
            down = read()
            identity = start(command, ready, log, env, directory)
            recovered = read()
            print('outage', down[0], 'recovered', recovered[0])
            assert down[0] == 503 and recovered[0] == 200
        finally:
            stop(jena)
            stop(identity)
    text = '\n'.join(p.read_text() for p in directory.glob('*.log'))
    print('records', {key: text.count(key) for key in ['jena_transport ', 'jena_request ', 'service=identity ', 'service=api ']})
    assert not any(value in text for value in [*keys.values(), token, env['OLDAP_ACCESS_JWT_SECRET'],
                                               'PRIVATE_QUERY_SENTINEL'])
    assert len({key for _, key in rows}) == len(rows)
    for status, key in [*rows, down, recovered]:
        lines = [line for line in text.splitlines() if 'request_id=' + key in line]
        for field in ['jena_transport', 'jena_request', 'service=api'] + (['service=identity'] if status == 200 else []):
            assert any(field in line for line in lines), field
        if status == 503:
            print('failure', 'controlled' if key == down[1] else 'observed',
                  'reached_identity', any('service=identity' in line for line in lines),
                  [re.findall(r'(?:stage|failure|identity_status|identity_ms)=[^ ]+', line)
                   for line in lines if 'jena_request' in line])
    print('PASS correlation and redaction', len(rows) + 2)
    print('unforced', Counter(code for code, _ in rows))
    if strict and any(code != 200 for code, _ in rows):
        raise RuntimeError('Unexpected read failure outside the controlled outage')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--distribution', type=Path, required=True)
    parser.add_argument('--idle-rounds', type=int, default=0, choices=range(11),
                        help='Extra sets of four bursts near Gunicorn keep-alive expiry')
    parser.add_argument('--keep-alive', type=int, choices=(2, 10), default=2,
                        help='Idle lifetime in seconds on the disposable verifier only')
    parser.add_argument('--concurrency', type=int, default=8, choices=(8, 16),
                        help='Use 16 for larger bursts and extra pauses around both idle boundaries')
    parser.add_argument('--strict', action='store_true', help='Fail on any unforced read error')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='oldap-read-check-') as work:
        run(args.distribution.resolve(), Path(work), args.idle_rounds, args.keep_alive,
            args.concurrency, args.strict)
