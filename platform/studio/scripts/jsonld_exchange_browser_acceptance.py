"""JSON-LD real OIDC, browser and Core/Semantic/Worker acceptance on synthetic data.

Existing protected role accounts and installed Chrome only. No credential/HAR
output, dependency download, model call or customer-system write. Fixtures remain
with unique names for audit; importing this module performs no I/O.
"""
from __future__ import annotations
import argparse
import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import uuid


def main(args):
    from playwright.sync_api import sync_playwright
    source=Path(__file__).resolve().parents[2]
    output=Path(args.output).resolve()
    if output.exists():raise ValueError('Use a fresh evidence directory')
    screens=output/'output/playwright'
    screens.mkdir(parents=True)
    accounts=json.loads(Path(args.accounts_file).read_text(encoding='utf-8'))
    origin=args.url.rstrip('/')
    suffix=uuid.uuid4().hex[:10]
    package_id='jsonld-check-'+suffix
    report={'classification':'SYNTHETIC_REAL_OIDC_JSONLD_BROWSER_HTTP',
            'startedAt':datetime.now(timezone.utc).isoformat(),'packageId':package_id,
            'checks':[],'scope':'Real browser, role accounts and Core/Semantic/Worker HTTP. No model, capacity, real bank interface or production qualification.'}
    contexts,pages,auth={},{},{}
    stage='start'
    def save():
        report['counts']={s:sum(c['status']==s for c in report['checks']) for s in ('PASS','FAIL')}
        (output/'results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    def check(name,condition):
        report['checks'].append({'name':name,'status':'PASS' if condition else 'FAIL'})
        save()
        print(('PASS ' if condition else 'FAIL ')+name,flush=True)
        if not condition:raise AssertionError(name)
    def api(role,method,path,body=None,expected=200):
        response=contexts[role].request.fetch(origin+'/api'+path,method=method,
                    headers={'Authorization':auth[role]},data=body,timeout=120000)
        if response.status!=expected:raise AssertionError(path+' HTTP '+str(response.status)+': '+response.text()[:900])
        return response.json()
    def navigate(page,title):
        if page.locator('.business-shell').count():page.get_by_role('button',name='建设工作台',exact=False).click()
        page.get_by_role('navigation',name='主导航').get_by_role('button',name=re.compile(re.escape(title)+r'\s*$')).click()
        page.get_by_role('heading',name=title,exact=True).wait_for()
    def select_package(page,name):
        selector=page.locator('.package-select').first
        selector.click()
        selector.locator('input').fill(name)
        page.locator('.ant-select-dropdown:visible .ant-select-item-option').filter(has_text=name).first.click()
    def refresh(page):
        with page.expect_response(lambda r:r.request.method=='GET' and r.url.endswith('/api/packages')):
            page.get_by_role('button',name=re.compile(r'刷\s*新\s*$')).first.click()
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True,channel='chrome')
        try:
            for role in ('builder','operator','reviewer'):
                stage=role+'-login'
                account=accounts['accounts'][role]
                context=browser.new_context(locale='zh-CN',viewport={'width':1600,'height':1100},accept_downloads=True)
                contexts[role]=context
                page=context.new_page();pages[role]=page
                def capture(request,role=role):
                    if request.url.startswith(origin+'/api/'):
                        header=request.headers.get('authorization','')
                        if header.startswith('Bearer '):auth[role]=header
                page.on('request',capture)
                page.goto(origin+'/',wait_until='domcontentloaded')
                page.get_by_role('button',name='账户登录 / 企业 SSO',exact=False).click()
                page.locator('#username').wait_for(timeout=30000)
                if not page.url.startswith(accounts['issuer']+'/protocol/openid-connect/auth'):raise AssertionError('Unexpected IdP')
                page.locator('#username').fill(account['username']);page.locator('#password').fill(account['password'])
                page.locator('#kc-login').click()
                page.locator('.business-shell').wait_for(timeout=60000)
                me=api(role,'GET','/me')
                check(role+'-real-issued-role-without-admin',role.upper() in me['roles'] and 'ADMIN' not in me['roles'])

            stage='create-synthetic-draft'
            pkg=json.loads((source/'examples/jsonld/package.json').read_text(encoding='utf-8'))
            pkg['id']=package_id;pkg['name']='JSON-LD 合成验收 '+suffix
            document=(source/'examples/jsonld/instances.jsonld').read_text(encoding='utf-8').replace('semantic-exchange-demo',package_id)
            # Exercise native JSON decimals through the browser without a JS parse/stringify round trip.
            amount='123456789012345678.123456789'
            document=document.replace('"'+amount+'"',amount)
            raw=output/'synthetic-instances.jsonld';raw.write_text(document,encoding='utf-8')
            draft=api('builder','POST','/packages',pkg)
            check('new-draft-keeps-locked-context',draft['jsonLdContexts'][0]['digest']==pkg['jsonLdContexts'][0]['digest'])
            page=pages['builder'];navigate(page,'构建工作台')
            refresh(page)
            select_package(page,pkg['name'])
            page.get_by_role('tab',name='本体与约束',exact=True).click()
            page.get_by_role('button',name='从对象定义生成',exact=True).click()
            modal=page.get_by_role('dialog',name='配置 JSON-LD 上下文')
            modal.wait_for()
            check('Chinese-context-generator-form',modal.get_by_text('上下文标识',exact=True).is_visible())
            modal.get_by_role('button',name='计算摘要并应用',exact=True).click()
            modal.wait_for(state='hidden')
            with page.expect_response(lambda r:r.request.method=='PUT' and '/versions/1.0.0' in r.url) as saved:
                page.get_by_role('button',name=re.compile(r'保存草稿\s*$')).click()
            check('context-generated-and-saved-through-workbench',saved.value.ok)
            updated=api('builder','GET',f'/packages/{package_id}/versions/1.0.0')
            check('context-survives-package-editor',len(updated['jsonLdContexts'])==2)
            page.locator('.package-workbench').screenshot(path=str(screens/'context-editor.png'),animations='disabled')
            navigate(page,'领域应用包')
            with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith(f'/packages/{package_id}/versions/1.0.0/publish'),timeout=120000) as publishing:
                page.get_by_role('button',name='发布版本',exact=True).click()
            published=publishing.value.json()
            check('real-Worker-and-OWL-package-validation',published['status']=='PUBLISHED' and published['validation']['valid'])
            ref={k:pkg['jsonLdContexts'][0][k] for k in ('id','version','digest')}
            request={'packageId':package_id,'version':'1.0.0','context':ref,'documentText':document,'mode':'create'}

            stage='browser-preview-and-commit'
            refresh(page)
            navigate(page,'快照与推理')
            page.get_by_role('tab',name='语义交换（JSON-LD）',exact=True).click()
            page.get_by_role('button',name='选择实例文件',exact=True).wait_for()
            page.locator('input[type=file]').set_input_files(str(raw))
            page.get_by_text('已选择：synthetic-instances.jsonld',exact=True).wait_for()
            with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/semantic/jsonld/imports'),timeout=120000) as preview_response:
                page.get_by_role('button',name=re.compile(r'预览并校验\s*$')).click()
            preview=preview_response.value.json()
            check('real-SHACL-and-OWL-preview-pass',preview_response.value.ok and preview.get('canCommit') is True)
            check('preview-has-no-business-write',api('builder','GET',f'/objects/Record?packageId={package_id}&version=1.0.0')==[])
            page.get_by_text('校验通过，可以确认导入',exact=True).wait_for()
            check('browser-preview-displays-exact-amount',page.get_by_text(re.compile(re.escape(amount))).first.is_visible())
            check('preview-uses-domain-Chinese-names-and-field-labels',page.get_by_role('cell',name='业务主体',exact=True).is_visible() and page.get_by_text(re.compile('金额：'+re.escape(amount))).is_visible())
            page.locator('.ant-card').filter(has=page.get_by_text('JSON-LD 语义交换',exact=True)).last.screenshot(path=str(screens/'import-preview.png'),animations='disabled')
            with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/'+preview['id']+'/commit'),timeout=120000) as commit_response:
                page.get_by_role('button',name='确认导入',exact=True).click()
            receipt=commit_response.value.json();sid=receipt.get('snapshotId')
            check('atomic-import-and-real-snapshot-ready',commit_response.value.ok and receipt.get('snapshot',{}).get('status')=='READY' and receipt.get('upserted')==2)
            report['importId']=preview['id'];report['snapshotId']=sid
            check('source-remains-mock',receipt['sourceMode']=='mock' and any(s.get('provider')=='jsonld-import' for s in receipt['snapshot']['sources']))
            duplicate=api('builder','POST',f'/semantic/jsonld/imports/{preview["id"]}/commit',{'expectedDigest':preview['digest']})
            check('duplicate-commit-reuses-snapshot',duplicate['snapshotId']==sid)
            api('operator','GET','/semantic/jsonld/imports/'+preview['id'],expected=404)
            check('preview-is-private-to-creator',True)
            api('reviewer','POST','/semantic/jsonld/imports',request,expected=403)
            check('review-role-cannot-import-business-objects',True)

            stage='download-and-query'
            page.get_by_role('button',name='导出快照与来源清单',exact=True).wait_for(state='visible')
            with page.expect_download(timeout=120000) as download:
                page.get_by_role('button',name='导出快照与来源清单',exact=True).click()
            path=output/'exported-exchange.json';download.value.save_as(str(path))
            text=path.read_text(encoding='utf-8');exported=json.loads(text)
            check('browser-download-keeps-exact-decimal-and-provenance',amount in text and exported['manifest']['snapshotId']==sid and exported['manifest']['context']==ref)
            manifest=exported['manifest'];report['exportDocumentDigest']=manifest['documentDigest']
            standard=contexts['operator'].request.get(origin+f'/api/snapshots/{sid}/jsonld/document?contextId={ref["id"]}',headers={'Authorization':auth['operator']},timeout=120000)
            check('standard-media-type-and-operator-snapshot-access',standard.ok and standard.headers.get('content-type','').startswith('application/ld+json') and amount in standard.text())
            query=api('operator','POST','/semantic/query',{'snapshotId':sid,'mode':'asserted','query':f'SELECT ?amount ?owner WHERE {{ <urn:uap:{package_id}:Record/example-record> <urn:exchange:amount> ?amount ; <urn:exchange:owner> ?owner }}'})
            check('RDF-query-has-exact-amount-and-object-link',len(query['rows'])==1 and query['rows'][0]['amount']['value']==amount and query['rows'][0]['owner']['value'].endswith(':Party/example-party'))

            stage='negative-contracts-and-concurrency'
            bad=copy.deepcopy(request);bad['context']['digest']='0'*64
            api('operator','POST','/semantic/jsonld/imports',bad,expected=409);check('tampered-context-rejected',True)
            bad=copy.deepcopy(request);bad['sourceMode']='live'
            api('operator','POST','/semantic/jsonld/imports',bad,expected=400);check('caller-cannot-assert-live-source',True)
            bad=copy.deepcopy(request);bad['documentText']='{"@context":"http://127.0.0.1:1/context","@id":"urn:test"}'
            api('operator','POST','/semantic/jsonld/imports',bad,expected=422);check('remote-context-rejected-through-real-HTTP',True)
            update={**request,'mode':'upsert','documentText':text}
            pending=api('operator','POST','/semantic/jsonld/imports',update)
            check('downloaded-envelope-can-be-previewed',pending['canCommit'])
            bad={**update,'documentText':document.replace(amount,'-1')}
            invalid=api('operator','POST','/semantic/jsonld/imports',bad)
            check('real-SHACL-rejects-negative-amount',not invalid['canCommit'] and not invalid['validation']['valid'])
            api('operator','POST',f'/semantic/jsonld/imports/{invalid["id"]}/commit',{'expectedDigest':invalid['digest']},expected=409)
            check('failed-validation-cannot-commit',True)
            party=api('builder','GET',f'/objects/Party?packageId={package_id}&version=1.0.0')[0]
            api('builder','PUT',f'/objects/Party/example-party?packageId={package_id}&version=1.0.0',{'expectedVersion':party['revision'],'values':{'name':'合成主体甲（更新）'}})
            api('operator','POST',f'/semantic/jsonld/imports/{pending["id"]}/commit',{'expectedDigest':pending['digest']},expected=409)
            check('changed-object-version-invalidates-preview',True)
            old=api('operator','GET',f'/snapshots/{sid}')
            check('old-snapshot-does-not-follow-object-update',next(o for o in old['objects'] if o['type']=='Party')['values']['name']=='合成主体甲')
            refreshed=api('operator','POST','/semantic/jsonld/imports',update)
            final=api('operator','POST',f'/semantic/jsonld/imports/{refreshed["id"]}/commit',{'expectedDigest':refreshed['digest']})
            check('explicit-upsert-generates-a-new-immutable-snapshot',final['snapshot']['status']=='READY' and final['snapshotId']!=sid)
            page.locator('.shell').screenshot(path=str(screens/'exchange-workbench.png'),animations='disabled')

            stage='unsupported-date-boundary'
            dated=copy.deepcopy(pkg);dated['id']=package_id+'-date';dated['name']='JSON-LD 日期边界合成验收 '+suffix
            next(f for t in dated['objectTypes'] if t['id']=='Record' for f in t['fields'] if f['name']=='asOf')['type']='date'
            locked=dated['jsonLdContexts'][0];locked['context']['asOf']['@type']='http://www.w3.org/2001/XMLSchema#date'
            locked['digest']=hashlib.sha256(json.dumps(locked['context'],ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
            api('builder','POST','/packages',dated);api('builder','POST',f'/packages/{dated["id"]}/versions/1.0.0/publish',{})
            ddoc=json.loads(document);ddoc['@context']=locked['context'];ddoc=json.dumps(ddoc,ensure_ascii=False).replace(package_id+':',dated['id']+':')
            dr={**request,'packageId':dated['id'],'context':{k:locked[k] for k in ('id','version','digest')},'documentText':ddoc}
            rejected=api('operator','POST','/semantic/jsonld/imports',dr)
            check('unsupported-DL-date-is-explicit-and-cannot-commit',not rejected['canCommit'] and rejected['validation']['profile']=='UNSUPPORTED')
            check('unsupported-date-does-not-write-business-objects',api('operator','GET',f'/objects/Record?packageId={dated["id"]}&version=1.0.0')==[])
            report['status']='PASS';report['completedAt']=datetime.now(timezone.utc).isoformat();save()
        except Exception as exc:
            safe=str(exc)
            for account in accounts['accounts'].values():
                for value in account.values():
                    if isinstance(value,str) and value:safe=safe.replace(value,'[REDACTED]')
            for token in auth.values():safe=safe.replace(token,'[REDACTED]')
            report['checks'].append({'name':stage,'status':'FAIL','errorType':type(exc).__name__,'message':safe[:1300]})
            if 'page' in locals() and page.locator('.shell').count():
                report['uiDiagnostic']={'buttons':page.get_by_role('button').all_text_contents(),'alerts':page.get_by_role('alert').all_text_contents()}
                page.screenshot(path=str(screens/'failure-workbench.png'),full_page=True,animations='disabled')
            report['status']='FAIL';save()
            print('FAIL '+stage+': '+type(exc).__name__,flush=True)
        finally:
            auth.clear()
            for context in contexts.values():context.close()
            browser.close()
    return 0 if report.get('status')=='PASS' else 1


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--accounts-file',required=True)
    parser.add_argument('--output',required=True)
    parser.add_argument('--url',default='http://127.0.0.1:5173')
    raise SystemExit(main(parser.parse_args()))
