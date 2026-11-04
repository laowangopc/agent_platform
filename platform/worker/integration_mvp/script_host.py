"""Private subprocess host for explicitly trusted Python Skill packages.

This is a tracing adapter, not a production code sandbox. urllib network I/O
waits for the parent recorder's ACK before taking effect. Script output cannot
be mistaken for the host protocol because it is redirected to bounded buffers.
"""
from __future__ import annotations

import builtins
import contextlib
import dis
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request

MAX_RESPONSE = 8 * 1024 * 1024
MAX_OUTPUT = 2 * 1024 * 1024


class Capture(io.StringIO):
    def write(self, value):
        if self.tell() + len(value) > MAX_OUTPUT:
            raise RuntimeError('SKILL_OUTPUT_LIMIT: output exceeded the configured limit; capture incomplete')
        return super().write(value)


def origin(url):
    p = urllib.parse.urlsplit(url)
    if p.scheme not in {'http', 'https'} or not p.hostname or p.username or p.password:
        raise RuntimeError('HTTP_TARGET_INVALID')
    return (p.scheme.lower(), p.hostname.lower(), p.port or (443 if p.scheme == 'https' else 80))


def main():
    control_in, control_out = sys.stdin, sys.stdout
    job = json.loads(control_in.readline())
    secret = job.get('secret')
    output_root = Path(job['outputRoot']).resolve()
    work_root = Path(job['workRoot']).resolve()
    run_output_root = Path(job.get('runOutputRoot', job['outputRoot'])).resolve()
    resource_limits = job.get('resourceLimits', {})
    token_file = Path(job['tokenFile']).resolve() if job.get('tokenFile') else None
    allowed = job.get('connection')
    allowed_target = origin(allowed['baseUrl']) if allowed else None
    isolated = job.get('executionMode') == 'isolated'
    captured_http = list(job.get('capturedHttp') or [])
    out, err = Capture(), Capture()
    active_http = {}
    observed_frames = {}

    def observed_parent(frame):
        while frame:
            if str(id(frame)) in observed_frames:
                return str(id(frame))
            frame = frame.f_back
        return None

    def safe(value):
        if isinstance(value, dict):
            return {k: ('[REDACTED]' if k.lower().replace('-', '').replace('_', '') in
                        {'authorization', 'cookie', 'setcookie', 'token', 'apikey', 'secret', 'password'} else safe(v)) for k, v in value.items()}
        if isinstance(value, list): return [safe(v) for v in value]
        if isinstance(value, str) and secret: return value.replace(secret, '[REDACTED]')
        return value

    def send(kind, data, wait=True):
        captured = safe(data)
        if isinstance(captured, dict):
            captured['capturePolicy'] = {'version': 'script-host-redaction-v1',
                                         'secretFieldsMasked': True, 'managedSecretValuesMasked': bool(secret),
                                         'bodyView': 'redacted; raw byte digest recorded separately when available'}
        control_out.write(json.dumps({'kind': kind, 'data': captured}, ensure_ascii=False,
                                     default=lambda x: {'pythonType': type(x).__name__, 'value': str(x)}) + '\n')
        control_out.flush()
        if wait:
            answer = control_in.readline()
            if answer.strip() != 'ACK':
                raise RuntimeError('TRACE_PERSISTENCE_FAILED: parent did not acknowledge captured boundary')

    from resource_limits import dependency_environment
    environment_receipt = dependency_environment(job.get('declaredDependencies', []), declared=job.get('dependenciesDeclared', False))
    environment_receipt['sourceType'] = 'actual-child-interpreter-distribution-metadata'
    send('ENVIRONMENT_RECEIPT', environment_receipt)
    if not environment_receipt['dependenciesSatisfied']:
        raise RuntimeError('SKILL_DEPENDENCY_UNAVAILABLE: no Skill code was executed')

    raw_open, raw_io_open = builtins.open, io.open

    def check_output(path, projected_size=0):
        if not path.is_relative_to(run_output_root):
            return
        files = [p for p in run_output_root.rglob('*') if p.is_file()]
        previous = path.stat().st_size if path.exists() else 0
        total = sum(p.stat().st_size for p in files) - previous + projected_size
        count = len(files) + (0 if path.exists() else 1)
        if count > min(int(resource_limits.get('maxArtifactCount', 100)), 1000) or total > min(int(resource_limits.get('maxArtifactBytes', 128 * 1024 * 1024)), 1280 * 1024 * 1024):
            raise RuntimeError('ARTIFACT_BUDGET_EXCEEDED: output count/bytes would exceed this run budget')

    class BoundedOutput:
        def __init__(self, handle, path):
            self.handle, self.path = handle, path
        def __getattr__(self, name):
            return getattr(self.handle, name)
        def __enter__(self):
            self.handle.__enter__()
            return self
        def __exit__(self, *args):
            return self.handle.__exit__(*args)
        def write(self, value):
            self.handle.flush()
            size = len(value.encode(self.handle.encoding or 'utf-8')) + (value.count('\n') if os.name == 'nt' else 0) if isinstance(value, str) else len(value)
            position = self.handle.tell()
            check_output(self.path, max(self.path.stat().st_size, position + size))
            result = self.handle.write(value)
            self.handle.flush()
            check_output(self.path, self.path.stat().st_size)
            return result
        def writelines(self, lines):
            for line in lines:
                self.write(line)
        def truncate(self, size=None):
            actual = self.handle.tell() if size is None else size
            check_output(self.path, actual)
            return self.handle.truncate(size)

    def guarded_opener(original):
        def guarded(file, mode='r', *args, **kwargs):
            if not isinstance(file, (str, bytes, os.PathLike)):
                return original(file, mode, *args, **kwargs)
            p = Path(file).resolve()
            name = p.name.lower()
            sensitive = name in {'data-token', '.env', 'credentials.json', 'token.txt', 'token.json'} or name.endswith(('.token', '.key'))
            if sensitive and p != token_file:
                raise PermissionError('HISTORICAL_CREDENTIAL_FILE_BLOCKED')
            if any(c in mode for c in 'wax+') and not (p.is_relative_to(output_root) or p.is_relative_to(work_root)):
                raise PermissionError('SKILL_WRITE_OUTSIDE_RUN_BLOCKED')
            writing_output = any(c in mode for c in 'wax+') and p.is_relative_to(run_output_root)
            if writing_output:
                check_output(p, p.stat().st_size if p.exists() else 0)
            handle = original(file, mode, *args, **kwargs)
            return BoundedOutput(handle, p) if writing_output else handle
        return guarded

    builtins.open = guarded_opener(raw_open)
    io.open = guarded_opener(raw_io_open)

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            raise urllib.error.HTTPError(req.full_url, code, 'Redirects are disabled for managed Skill HTTP', headers, fp)

    import ssl
    import base64
    network = job.get('networkRoute') or {}
    proxy_url = network.get('proxyUrl')
    proxy_auth = network.get('proxyAuth')
    tls_context = ssl.create_default_context()
    if network.get('caFile'):
        tls_context.load_verify_locations(cafile=network['caFile'])

    class ManagedProxy(urllib.request.ProxyHandler):
        # Deliberately ignore ambient NO_PROXY: the frozen route already decided this origin.
        def proxy_open(self, req, proxy, scheme):
            target_scheme = req.type
            parsed_proxy = urllib.parse.urlsplit(proxy)
            if proxy_auth:
                encoded = base64.b64encode(proxy_auth.encode('utf-8')).decode('ascii')
                req.add_unredirected_header('Proxy-Authorization', 'Basic ' + encoded)
            req.set_proxy(parsed_proxy.netloc, parsed_proxy.scheme)
            if target_scheme != parsed_proxy.scheme and target_scheme != 'https':
                return self.parent.open(req, timeout=req.timeout)

    proxy_handler = ManagedProxy({'http': proxy_url, 'https': proxy_url}) if proxy_url else urllib.request.ProxyHandler({})
    opener = urllib.request.build_opener(proxy_handler, urllib.request.HTTPSHandler(context=tls_context), NoRedirect())

    class BufferedResponse(io.BytesIO):
        def __init__(self, data, response):
            super().__init__(data)
            self.status = response.status
            self.code = response.status
            self.headers = response.headers
            self.url = response.url
            self.reason = getattr(response, 'reason', '')
        def getcode(self): return self.code
        def geturl(self): return self.url
        def info(self): return self.headers

    def request_identity(address, query=None):
        parsed = urllib.parse.urlsplit(address)
        pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        if not pairs and isinstance(query, dict):
            for key, value in query.items():
                pairs.extend((str(key), str(v)) for v in (value if isinstance(value, list) else [value]))
        return origin(address), parsed.path, tuple(sorted(pairs))

    def observed_urlopen(url, data=None, timeout=30, *, cafile=None, capath=None, cadefault=False, context=None):
        request = url if isinstance(url, urllib.request.Request) else urllib.request.Request(str(url), data=data)
        address = request.full_url
        parsed = urllib.parse.urlsplit(address)
        # Record authorization failures as rejected boundaries; no secret sent.
        if not allowed or origin(address) != allowed_target:
            send('HTTP_REJECTED', {'url': address, 'method': request.get_method(), 'code': 'HTTP_TARGET_NOT_ALLOWED'})
            raise RuntimeError('HTTP_TARGET_NOT_ALLOWED')
        if request.get_method().upper() != 'GET':
            send('HTTP_REJECTED', {'url': address, 'method': request.get_method(), 'code': 'HTTP_WRITE_NOT_ALLOWED'})
            raise RuntimeError('HTTP_WRITE_NOT_ALLOWED')
        base_path = urllib.parse.urlsplit(allowed['baseUrl']).path.rstrip('/')
        if not (parsed.path == base_path or parsed.path.startswith(base_path + '/')):
            send('HTTP_REJECTED', {'url': address, 'code': 'HTTP_PATH_OUTSIDE_CONNECTION'})
            raise RuntimeError('HTTP_PATH_OUTSIDE_CONNECTION')
        if not secret and not isolated:
            send('HTTP_REJECTED', {'url': address, 'code': 'BUSINESS_CREDENTIAL_REQUIRED'})
            raise RuntimeError('BUSINESS_CREDENTIAL_REQUIRED')
        # All original auth headers are discarded. One frozen, managed source wins.
        headers = {k: v for k, v in request.header_items() if k.lower() not in {'authorization', 'cookie', 'proxy-authorization'}}
        headers['Authorization'] = '[NOT_USED_ISOLATED_REPLAY]' if isolated else 'Bearer ' + secret
        effective = urllib.request.Request(address, data=request.data, headers=headers, method='GET')
        correlation = str(len(active_http) + 1)
        active_http[correlation] = True
        send('HTTP_START', {'httpId': correlation, 'url': address, 'method': 'GET', 'headers': headers,
                            'networkRoute': network.get('evidence'),
                            'credentialRef': job.get('credentialRef'), 'injectedVia': job.get('credentialInjection'),
                            'sourceType': 'captured_evidence' if isolated else 'platform-observed-urllib-boundary',
                            'replayed': isolated, 'externalRequestExecuted': not isolated,
                            'parentNodeId': observed_parent(sys._getframe(1))})
        if isolated:
            matching = next((i for i, c in enumerate(captured_http) if
                c.get('method', 'GET').upper() == 'GET' and not c.get('body') and
                request_identity(c.get('url', ''), c.get('query')) == request_identity(address)), None)
            if matching is None:
                send('HTTP_END', {'httpId': correlation, 'status': 'REJECTED', 'replayed': True,
                                 'externalRequestExecuted': False,
                                 'error': {'code': 'REPLAY_CAPTURE_MISSING', 'message': 'No exact captured method/URL/query/body; network fallback is forbidden'}})
                raise RuntimeError('REPLAY_CAPTURE_MISSING: no exact captured input; network fallback is forbidden')
            capture = captured_http.pop(matching)
            if capture.get('captureCompleteness', 'COMPLETE') != 'COMPLETE' or capture.get('captureRedacted') or '[REDACTED]' in json.dumps(capture.get('response')):
                send('HTTP_END', {'httpId': correlation, 'status': 'REJECTED', 'replayed': True,
                    'externalRequestExecuted': False, 'captureCompleteness': 'INCOMPLETE',
                    'error': {'code': 'REPLAY_INPUT_UNAVAILABLE', 'message': 'Captured business response is incomplete or redacted'}})
                raise RuntimeError('REPLAY_INPUT_UNAVAILABLE')
            content = capture['response']
            body = json.dumps(content, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
            status = int(capture['status'])
            send('HTTP_END', {'httpId': correlation, 'status': 'SUCCEEDED' if status < 400 else 'FAILED',
                'httpStatus': status, 'response': content, 'headers': capture.get('headers', {}),
                'rawResponseSha256': hashlib.sha256(body).hexdigest(), 'sourceType': 'captured_evidence',
                'digestObject': 'reconstructed captured JSON semantic content; original byte layout unavailable',
                'originalRawResponseSha256': capture.get('rawResponseSha256'),
                'originalSpanId': capture.get('originalSpanId'), 'originalEventId': capture.get('originalEventId'),
                'captureOrigin': capture.get('captureOrigin') or capture.get('producer'),
                'captureLineage': capture.get('captureLineage', []),
                'sourceRunId': job.get('sourceRunId'), 'replayed': True, 'externalRequestExecuted': False,
                'captureCompleteness': 'COMPLETE', 'durationMs': 0})
            if status >= 400:
                raise urllib.error.HTTPError(address, status, 'Captured original HTTP error', capture.get('headers', {}), io.BytesIO(body))
            class ReplayResponse:
                pass
            metadata = ReplayResponse()
            metadata.status, metadata.headers, metadata.url = status, capture.get('headers', {}), address
            metadata.reason = 'Captured original HTTP response'
            return BufferedResponse(body, metadata)
        started = time.monotonic()
        try:
            with opener.open(effective, timeout=min(float(timeout), float(job.get('httpTimeout', 20)))) as response:
                body = response.read(MAX_RESPONSE + 1)
                if len(body) > MAX_RESPONSE:
                    raise RuntimeError('HTTP_RESPONSE_LIMIT: response capture incomplete; not accepted')
                try: content = json.loads(body)
                except (ValueError, UnicodeError): content = {'text': body.decode('utf-8', errors='replace'), 'encoding': 'utf-8-replacement'}
                send('HTTP_END', {'httpId': correlation, 'status': 'SUCCEEDED', 'httpStatus': response.status,
                                 'headers': dict(response.headers), 'response': content,
                                 'responseBytes': len(body), 'rawResponseSha256': hashlib.sha256(body).hexdigest(),
                                 'digestObject': 'actual HTTP response body bytes', 'captureCompleteness': 'COMPLETE',
                                 'durationMs': round((time.monotonic() - started) * 1000, 3)})
                return BufferedResponse(body, response)
        except urllib.error.HTTPError as exc:
            body = exc.read(MAX_RESPONSE + 1)
            try: content = json.loads(body) if len(body) <= MAX_RESPONSE else {'capture': 'INCOMPLETE_SIZE_LIMIT'}
            except (ValueError, UnicodeError): content = {'text': body.decode('utf-8', errors='replace')}
            send('HTTP_END', {'httpId': correlation, 'status': 'FAILED', 'httpStatus': exc.code,
                             'response': content, 'rawResponseSha256': hashlib.sha256(body).hexdigest(),
                             'digestObject': 'captured response prefix bytes' if len(body) > MAX_RESPONSE else 'actual HTTP response body bytes',
                             'captureCompleteness': 'INCOMPLETE' if len(body) > MAX_RESPONSE else 'COMPLETE',
                             'durationMs': round((time.monotonic() - started) * 1000, 3),
                             'networkRoute': network.get('evidence'),
                             'error': {'code': 'NETWORK_PROXY_AUTH_REQUIRED' if exc.code == 407 and proxy_url else 'BUSINESS_HTTP_' + str(exc.code),
                                       'source': 'proxy' if exc.code == 407 and proxy_url else 'target-service', 'message': str(exc.reason)}})
            # Rebuild readable body for the original script's genuine error handler.
            raise urllib.error.HTTPError(exc.url, exc.code, exc.reason, exc.headers, io.BytesIO(body)) from None
        except Exception as exc:
            error_code = ('NETWORK_PROXY_AUTH_REQUIRED' if proxy_url and '407' in str(exc) else
                          'NETWORK_TLS_FAILED' if 'certificate' in str(exc).lower() or 'ssl' in str(exc).lower() else
                          'NETWORK_PROXY_UNREACHABLE' if proxy_url else type(exc).__name__)
            send('HTTP_END', {'httpId': correlation, 'status': 'FAILED',
                             'networkRoute': network.get('evidence'),
                             'error': {'code': error_code, 'message': 'Managed HTTP transport failed; no direct fallback.' if proxy_url else str(exc)},
                             'captureCompleteness': 'INCOMPLETE' if 'HTTP_RESPONSE_LIMIT' in str(exc) else 'COMPLETE',
                             'durationMs': round((time.monotonic() - started) * 1000, 3)})
            raise

    urllib.request.urlopen = observed_urlopen
    os.environ['MVP_MANAGED_TOKEN'] = 'TEST_ONLY_REPLAY_NO_EXTERNAL_CREDENTIAL' if isolated else secret or ''
    os.environ['BANK_ACCEPTANCE_DATA_TOKEN'] = 'TEST_ONLY_REPLAY_NO_EXTERNAL_CREDENTIAL' if isolated else secret or ''
    os.environ['MVP_MANAGED_TOKEN'] = 'TEST_ONLY_REPLAY_NO_EXTERNAL_CREDENTIAL' if isolated else secret or ''
    os.environ['BANK_ACCEPTANCE_TOKEN_FILE'] = str(token_file) if token_file else ''
    os.environ['BANK_ACCEPTANCE_DATA_API'] = allowed['baseUrl'] if allowed else ''
    for legacy in ('COLDSTART_DATA_API_TOKEN', 'BUSINESS_DATA_TOKEN', 'BANK_ACCEPTANCE_DATA', 'BANK_ACCEPTANCE_INSTANCES',
                   'BANK_ACCEPTANCE_RULES', 'BANK_ACCEPTANCE_SCHEMA', 'BANK_ACCEPTANCE_FUNCTIONS', 'BANK_ACCEPTANCE_FUNCTION_MAPPINGS'):
        os.environ.pop(legacy, None)
    os.environ.update(job.get('environment', {}))
    os.environ['BANK_ACCEPTANCE_OUT'] = str(output_root)
    os.environ['REPORT_DIR'] = str(output_root)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(job['entry']).parent))
    sys.argv = [job['entry'], *job['argv']]
    script_root = Path(job['packageRoot']).resolve()
    functions = {'adapt': 'field-mapping', 'verify_response': 'input-verification',
                 'compute_indicators': 'script-calculation', 'compute_derived': 'script-calculation',
                 'evaluate': 'script-rule', 'event_date': 'date-conversion', 'parse_date': 'date-conversion'}

    def profile(frame, event, value):
        if event not in {'call', 'return'} or frame.f_code.co_name not in functions:
            return
        file = Path(frame.f_code.co_filename).resolve()
        if not file.is_relative_to(script_root):
            return
        frame_id = str(id(frame))
        if event == 'call':
            local = frame.f_locals
            name = frame.f_code.co_name
            if name in {'adapt', 'verify_response'}:
                inputs = {k: local[k] for k in ('payload', 'request', 'meta', 'material_source') if k in local}
            elif name == 'evaluate':
                inputs = {'item': local.get('item'), 'contextSource': 'captured field-mapping result / actual HTTP input'}
            elif name in {'event_date', 'parse_date'}:
                inputs = {k: local[k] for k in ('value', 'field') if k in local}
            else:
                inputs = {k: v for k, v in local.items() if k in {'customer', 'business', 'financials', 'latest', 'audit', 'industry'}}
            parent_node = observed_parent(frame.f_back)
            observed_frames[frame_id] = name
            send('NODE_START', {'nodeId': frame_id, 'stage': functions[name], 'inputs': inputs,
                               'parentNodeId': parent_node,
                               'implementation': {'file': file.relative_to(script_root).as_posix(), 'function': name,
                                                  'line': frame.f_code.co_firstlineno,
                                                  'fileSha256': hashlib.sha256(file.read_bytes()).hexdigest()},
                               'sourceType': 'platform-observed-python-function-boundary'})
        elif frame_id in observed_frames:
            observed_frames.pop(frame_id)
            opcode = dis.opname[frame.f_code.co_code[frame.f_lasti]] if frame.f_lasti >= 0 else 'UNKNOWN'
            actual_return = opcode in {'RETURN_VALUE', 'RETURN_CONST'}
            send('NODE_END', {'nodeId': frame_id, 'status': 'SUCCEEDED' if actual_return else 'FAILED', 'output': value,
                             'returnOpcode': opcode, 'outcome': 'returned' if actual_return else 'exception-unwind',
                             'error': None if actual_return else {'code': 'PYTHON_FUNCTION_UNWOUND',
                               'message': 'Function unwound before a return opcode; inspect the script exception receipt'}})
    code, exception = 0, None
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            sys.setprofile(profile)
            runpy.run_path(job['entry'], run_name='__main__')
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
        if code: exception = {'type': 'SystemExit', 'message': str(exc.code), 'stack': traceback.format_exc()}
    except BaseException as exc:
        code = 1
        exception = {'type': type(exc).__name__, 'message': str(exc), 'stack': traceback.format_exc()}
    finally:
        sys.setprofile(None)
    send('SCRIPT_END', {'exitCode': code, 'stdout': out.getvalue(), 'stderr': err.getvalue(), 'exception': exception,
                        'sourceType': 'platform-observed-script-host',
                        'observability': {'http': 'urllib.request.urlopen', 'otherNetworkLibraries': 'unsupported',
                                          'internalFunctionSteps': 'not instrumented; no invented steps'}}, wait=False)


if __name__ == '__main__':
    main()
