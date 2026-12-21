#!/usr/bin/env python3
"""Compare one product-studio request through the old `/api/open/v1` gateway and the new `/api/v1` channel.

Used before the product studio switches (docs/智能体统一调用接口与渠道迁移-20261113.md §4). Each side submits the
same question once, waits for the terminal status, downloads every sealed file and checks its bytes against the
declared SHA-256. The report lists, per side, the status, answer digest and files, and the differences between sides.
With a real model the two answers are separate generations and are not expected to be identical: the contract
checks (status, file names and kinds, digest-verified downloads) are what must match; `answerIdentical` is informative.

Tokens are read from files given by path (old business token; channel principal OIDC access token) and are never
printed or written. Nothing else is changed: one run per side is created, exactly like a normal request.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

TERMINAL = {'SUCCEEDED', 'FAILED', 'UNKNOWN', 'CANCELED', 'PARTIAL'}
LIMIT = 300 * 1024 * 1024


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Http:
    """Explicit URLs only; no inherited proxy and no redirect ever receives a token."""

    def __init__(self, base, token, headers=None, ca=None, timeout=60):
        parts = urllib.parse.urlsplit(base)
        if parts.scheme not in {'http', 'https'} or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError('Base URL must be http(s) without credentials, query or fragment')
        if not token or '\n' in token or '\r' in token:
            raise ValueError('Token file is empty or malformed')
        self.base, self.timeout = base.rstrip('/'), timeout
        self.headers = {'Authorization': 'Bearer ' + token, **(headers or {})}
        handlers = [urllib.request.ProxyHandler({}), NoRedirect()]
        if ca:
            handlers.append(urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=ca)))
        self.opener = urllib.request.build_opener(*handlers)

    def raw(self, method, path, body=None):
        if not path.startswith('/') or '://' in path:
            raise ValueError('Only paths under the configured base are called')
        request = urllib.request.Request(self.base + path, method=method, headers={**self.headers, 'Content-Type': 'application/json'},
                                         data=None if body is None else json.dumps(body, ensure_ascii=False).encode('utf-8'))
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                data = response.read(LIMIT + 1)
                status, headers = response.status, dict(response.headers)
        except urllib.error.HTTPError as error:
            data, status, headers = error.read(1_000_001), error.code, dict(error.headers)
        if len(data) > LIMIT:
            raise ValueError('Response exceeded the size limit')
        return status, headers, data

    def json(self, method, path, body=None):
        status, _, data = self.raw(method, path, body)
        try:
            value = json.loads(data.decode('utf-8')) if data else {}
        except ValueError:
            value = {'code': 'NON_JSON_RESPONSE'}
        return status, value


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fetch(http, path, declared):
    status, headers, data = http.raw('GET', path)
    header = {k.lower(): v for k, v in headers.items()}.get('x-content-sha256', '')
    return {'status': status, 'bytes': len(data), 'sha256': digest(data),
            'matchesDeclared': status == 200 and digest(data) == declared == header}


def summary(status, answer, files):
    return {'status': status, 'answerSha256': digest(answer.encode('utf-8')), 'answerCharacters': len(answer), 'files': files}


def old_side(http, agent, question, wait):
    status, value = http.json('POST', '/agent/chat', {'agent': agent, 'question': question})
    deadline = time.monotonic() + wait
    while status == 202 and time.monotonic() < deadline:
        time.sleep(2)
        status, value = http.json('GET', '/agent/runs/' + urllib.parse.quote(value['runId'], safe=''))
    files = []
    for item in value.get('reportFiles') or []:
        check = fetch(http, '/report/download?file=' + urllib.parse.quote(item['file'], safe=''), item['sha256'])
        files.append({'fileName': item.get('fileName'), 'kind': item.get('kind'), 'declaredBytes': item.get('bytes'), **check})
    return {'httpStatus': status, 'runId': value.get('runId'), 'errorCode': (value.get('error') or {}).get('code') or value.get('code'),
            **summary(value.get('status', ''), value.get('answer') or '', files)}


def new_side(http, agent, question, wait):
    status, session = http.json('POST', '/sessions', {'agentKey': 'product:' + agent, 'clientSessionId': 'compare-' + uuid.uuid4().hex})
    if status != 200:
        return {'httpStatus': status, 'errorCode': session.get('code'), **summary('', '', [])}
    sid = urllib.parse.quote(session['id'], safe='')
    status, session = http.json('POST', f'/sessions/{sid}/turns', {'clientTurnId': 'compare-' + uuid.uuid4().hex,
                                                                   'expectedRevision': session['revision'], 'prompt': question})
    deadline = time.monotonic() + wait
    while status == 200 and session.get('busy') and time.monotonic() < deadline:
        time.sleep(2)
        status, session = http.json('GET', '/sessions/' + sid)
    answer = next((m for m in reversed(session.get('messages', [])) if m.get('role') == 'assistant'), {})
    decision = answer.get('decision') or {}
    files = []
    for item in decision.get('reportFiles') or []:
        path = item['downloadPath']
        path = path[len('/api/v1'):] if path.startswith('/api/v1/') else path
        check = fetch(http, path, item['sha256'])
        files.append({'fileName': item.get('fileName'), 'kind': item.get('kind'), 'declaredBytes': item.get('bytes'), **check})
    return {'httpStatus': status, 'runId': answer.get('runId'), 'errorCode': answer.get('errorCode') or session.get('code'),
            **summary(answer.get('status', ''), decision.get('answer') or '', files)}


def differences(old, new):
    out = []
    if old['status'] != new['status']:
        out.append({'field': 'status', 'old': old['status'], 'new': new['status']})
    shape = lambda side: sorted((f['fileName'], f['kind']) for f in side['files'])  # noqa: E731
    if shape(old) != shape(new):
        out.append({'field': 'files', 'old': shape(old), 'new': shape(new)})
    for name, side in (('old', old), ('new', new)):
        bad = [f['fileName'] for f in side['files'] if not f['matchesDeclared']]
        if bad:
            out.append({'field': name + '.downloadDigest', 'files': bad})
    return out


def compare(old_http, new_http, agent, question, wait=600):
    old = old_side(old_http, agent, question, wait)
    new = new_side(new_http, agent, question, wait)
    diff = differences(old, new)
    return {'agent': agent, 'old': old, 'new': new, 'answerIdentical': old['answerSha256'] == new['answerSha256'],
            'differences': diff, 'contractMatches': not diff and old['status'] == 'SUCCEEDED'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--open-base', required=True, help='old gateway base, e.g. https://<host>/api/open/v1')
    parser.add_argument('--v1-base', required=True, help='new API base, e.g. https://<host>/platform/api/v1')
    parser.add_argument('--business-token-file', required=True, type=Path)
    parser.add_argument('--channel-token-file', required=True, type=Path, help='OIDC access token of the channel principal')
    parser.add_argument('--channel', default='product-studio')
    parser.add_argument('--agent', required=True)
    parser.add_argument('--question-file', required=True, type=Path)
    parser.add_argument('--ca')
    parser.add_argument('--wait-seconds', type=int, default=600)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error('output already exists; choose a new file')
    old_http = Http(args.open_base, args.business_token_file.read_text('utf-8').strip(), ca=args.ca)
    new_http = Http(args.v1_base, args.channel_token_file.read_text('utf-8').strip(), {'X-UAP-Channel': args.channel}, ca=args.ca)
    report = compare(old_http, new_http, args.agent, args.question_file.read_text('utf-8'), args.wait_seconds)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'contractMatches': report['contractMatches'], 'differences': len(report['differences']),
                      'output': str(args.output)}, ensure_ascii=False))
    return 0 if report['contractMatches'] else 1


if __name__ == '__main__':
    sys.exit(main())
