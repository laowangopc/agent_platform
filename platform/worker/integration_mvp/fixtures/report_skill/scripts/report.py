"""TEST_ONLY report fixture with an actual urllib request and real output files."""
import argparse
import hashlib
import html
import json
import os
from pathlib import Path
import urllib.parse
import urllib.request


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--input-file', required=True)
    p.add_argument('--run-id', required=True)
    p.add_argument('--out-root', required=True)
    p.add_argument('--layout', choices=('run', 'flat'), required=True)
    args = p.parse_args()
    data = json.loads(Path(args.input_file).read_text(encoding='utf-8'))
    response = None
    if data.get('applicationId'):
        if not isinstance(data.get('revision'), int):
            raise ValueError('TEST_ONLY fixed revision is required')
        url = (os.environ['BANK_ACCEPTANCE_DATA_API'].rstrip('/') + '/applications/' +
               urllib.parse.quote(data['applicationId'], safe='') + '/input?revision=' + str(data['revision']))
        with urllib.request.urlopen(urllib.request.Request(url), timeout=5) as r:
            response = json.loads(r.read())
        if str(response.get('revision')) != str(data['revision']) or response.get('applicationId') != data['applicationId']:
            raise ValueError('TEST_ONLY application or revision mismatch; no latest fallback')
        if data.get('customerId') and response.get('customerId') != data['customerId']:
            raise ValueError('TEST_ONLY customer ownership mismatch')
    root = Path(args.out_root)
    directory = root / args.run_id if args.layout == 'run' else root
    directory.mkdir(parents=True, exist_ok=True)
    prefix = args.run_id + '__' if args.layout == 'flat' else ''
    report = {'testOnly': True, 'message': data.get('message', '合成联调报告'),
              'facts': data.get('facts', {}), 'businessInput': response,
              'businessConclusion': 'NOT_A_BANK_ACCEPTANCE', 'runId': args.run_id}
    primary = directory / (prefix + 'TEST_ONLY-report.html')
    sidecar = directory / (prefix + 'TEST_ONLY-data.json')
    primary.write_text('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>TEST_ONLY</title>'
                       '<h1>合成联调报告</h1><p>TEST_ONLY · 不构成银行业务结论</p><pre>' +
                       html.escape(json.dumps(report, ensure_ascii=False, indent=2)) + '</pre></html>', encoding='utf-8')
    sidecar.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    files = []
    for path, role, media in [(primary, 'PRIMARY', 'text/html'), (sidecar, 'ATTACHMENT', 'application/json')]:
        body = path.read_bytes()
        files.append({'file': path.name, 'businessNo': 'TEST_ONLY', 'role': role, 'mediaType': media,
                      'bytes': len(body), 'sha256': hashlib.sha256(body).hexdigest()})
    manifest = directory / (prefix + 'report-manifest.json')
    manifest.write_text(json.dumps({'runId': args.run_id, 'files': files, 'testOnly': True}, ensure_ascii=False), encoding='utf-8')
    print('RESULT ' + json.dumps({'runId': args.run_id, 'layout': args.layout, 'businessNo': 'TEST_ONLY',
                                 'manifest': str(manifest), 'html': str(primary), 'data': str(sidecar),
                                 'answer': 'TEST_ONLY 合成报告已生成'}, ensure_ascii=False))


if __name__ == '__main__':
    main()
