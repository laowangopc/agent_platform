"""Small BFF-side client. Query/download retries never resubmit a generation request."""
from pathlib import Path
import hashlib
import json
import ssl
import urllib.error
import urllib.request


class AgentClient:
    def __init__(self, base_url, token_file, ca_file):
        if base_url.rstrip('/') != 'https://124.221.210.78:9443/api/open/v1':
            raise ValueError('Use the verified platform agent API base')
        self.base = base_url.rstrip('/')
        self.token_file = Path(token_file)
        self.opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=str(ca_file))))

    def request(self, path, body=None):
        req = urllib.request.Request(self.base + path, data=json.dumps(body, ensure_ascii=False).encode() if body is not None else None,
            headers={'Authorization': 'Bearer ' + self.token_file.read_text(encoding='utf-8').strip(), 'Content-Type': 'application/json'})
        try:
            response = self.opener.open(req, timeout=100)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            value = json.load(response)
            return {'httpStatus': response.status, 'response': value}

    def chat(self, agent, question, request_id, *, user_id, conversation_id=None, inputs=None):
        body = {'agent': agent, 'userId': user_id, 'question': question, 'requestId': request_id}
        if conversation_id is not None:
            body['conversationId'] = conversation_id
        if inputs is not None:
            body['inputs'] = inputs
        return self.request('/agent/chat', body)

    def original_run(self, run_id_or_original_request_id, *, user_id):
        from urllib.parse import urlencode
        if not all(ch.isalnum() or ch in '_-' for ch in run_id_or_original_request_id):
            raise ValueError('Safe run/request identifier required')
        return self.request('/agent/runs/' + run_id_or_original_request_id + '?' + urlencode({'userId': user_id}))

    def download(self, descriptor, output_file, *, user_id):
        from urllib.parse import urlencode
        req = urllib.request.Request(self.base + '/report/download?' + urlencode({'file': descriptor['file'], 'userId': user_id}),
            headers={'Authorization': 'Bearer ' + self.token_file.read_text(encoding='utf-8').strip()})
        with self.opener.open(req, timeout=100) as response:
            raw = response.read()
        if len(raw) != descriptor['bytes'] or hashlib.sha256(raw).hexdigest() != descriptor['sha256']:
            raise ValueError('Original evidence size/hash mismatch; do not submit another run')
        file = Path(output_file)
        if file.exists():
            if file.read_bytes() != raw:
                raise ValueError('Existing file differs; preserve both versions')
        else:
            file.write_bytes(raw)
        return {'path': str(file), 'bytes': len(raw), 'sha256': descriptor['sha256'], 'runId': descriptor['runId']}
