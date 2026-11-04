"""Read-only Chinese display acceptance using existing real OIDC role accounts.

No business writes, token persistence, screenshots of identity forms, or model calls.
"""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

ORIGIN = 'http://127.0.0.1:5173'
APPS = ('bank-corporate-account','bank-credit-exposure','bank-credit-materials',
        'bank-knowledge','bank-sme-presign','bank-wealth-suitability',
        'manufacturing','human-resources')


def main(args):
    from playwright.sync_api import sync_playwright
    output=Path(args.output).resolve()
    if output.exists():
        raise ValueError('Retain previous evidence; choose a fresh output directory')
    screens=output/'output/playwright'
    screens.mkdir(parents=True)
    config=json.loads(Path(args.accounts_file).read_text(encoding='utf-8'))
    report={'classification':'REAL_OIDC_READONLY_CHINESE_DISPLAY_ACCEPTANCE',
            'startedAt':datetime.now(timezone.utc).isoformat(),'checks':[],
            'scope':'Actual operator/builder accounts; navigation, forms, labels and controlled-change guidance. No writes, model evaluation, capacity or production qualification.'}
    current='start'
    def save():
        report['counts']={state:sum(c['status']==state for c in report['checks']) for state in ('PASS','FAIL')}
        (output/'results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    def check(name, condition):
        report['checks'].append({'name':name,'status':'PASS' if condition else 'FAIL'})
        save()
        print(('PASS ' if condition else 'FAIL ')+name,flush=True)
        if not condition:
            raise AssertionError(name)
    with sync_playwright() as playwright:
        browser=playwright.chromium.launch(headless=True,channel='chrome')
        contexts=[]
        try:
            for role in ('operator','builder'):
                current=role+'-login'
                account=config['accounts'][role]
                context=browser.new_context(locale='zh-CN',viewport={'width':1600,'height':1100})
                contexts.append(context)
                page=context.new_page()
                auth={}
                def observe(request):
                    if request.url.startswith(ORIGIN+'/api/'):
                        header=request.headers.get('authorization','')
                        if header.startswith('Bearer '):auth['header']=header
                page.on('request',observe)
                page.goto(ORIGIN+'/',wait_until='domcontentloaded')
                page.get_by_role('button',name='账户登录 / 企业 SSO',exact=False).click()
                page.locator('#username').wait_for(timeout=30000)
                if not page.url.startswith(config['issuer']+'/protocol/openid-connect/auth'):
                    raise AssertionError('Unexpected identity provider')
                page.locator('#username').fill(account['username'])
                page.locator('#password').fill(account['password'])
                page.locator('#kc-login').click()
                page.locator('.business-shell').wait_for(timeout=30000)
                def api(path):
                    r=context.request.get(ORIGIN+'/api'+path,headers={'Authorization':auth['header']},timeout=30000)
                    if not r.ok:raise AssertionError('Read API '+str(r.status))
                    return r.json()
                me=api('/me')
                check(current,('ADMIN' not in me['roles']) and ('OPERATOR' in me['roles'] if role=='operator' else 'BUILDER' in me['roles']))
                apps=api('/business/apps')
                if role=='operator':
                    for appid in APPS:
                        current='operator-'+appid+'-labels'
                        app=next(a for a in apps if a['id']==appid)
                        page.locator('.business-nav button').filter(has_text='业务应用').click()
                        card=page.locator('.business-app-card').filter(has=page.get_by_role('heading',name=app['name'],exact=True))
                        card.get_by_role('button',name='打开应用',exact=False).click()
                        page.get_by_role('tab',name='提交事项',exact=True).click()
                        page.locator('.business-request').wait_for(timeout=10000)
                        labels=page.locator('.business-request .business-field > label').all_text_contents()
                        report.setdefault('businessFieldLabels',{})[appid]=labels
                        check(current, len(labels)==len(app.get('inputSchema',{}).get('properties',{})) and all(re.search('[\u3400-\u9fff]',label) for label in labels))
                        if appid=='bank-knowledge' and app.get('inputSchema',{}).get('properties',{}).get('queryId'):
                            page.locator('.business-request .ant-select').first.click()
                            option=page.locator('.ant-select-dropdown:visible').inner_text()
                            check('query-contract-options-explain-CQ-identifiers', '核验查询' in option and 'CQ01' in option)
                            page.keyboard.press('Escape')
                        if appid=='bank-corporate-account':
                            page.get_by_role('tab',name='业务页面',exact=True).click()
                            page.get_by_role('button',name='受控客户资料变更',exact=True).click()
                            dialog=page.get_by_role('dialog')
                            dialog.wait_for(state='visible')
                            dialog.get_by_text('通过变更申请办理此业务',exact=True).wait_for(state='visible')
                            check('managed-change-does-not-request-approval-or-template-digests',
                                  dialog.locator('input').count()==0 and dialog.get_by_text('通过变更申请办理此业务',exact=True).is_visible())
                            # Capture the stable dialog itself, after Ant Design's entrance animation.
                            dialog.locator('.ant-modal-content').screenshot(
                                path=str(screens/'controlled-change-guidance.png'),animations='disabled')
                            dialog.get_by_role('button',name='前往变更与工单',exact=True).click()
                            page.get_by_role('heading',name='变更与工单',exact=True).wait_for()
                            check('managed-change-opens-existing-workflow',page.get_by_role('button',name='新建事项',exact=False).is_visible())
                    for label in ('我的任务','变更与工单','待对账','我的成果','智能助理'):
                        current='operator-navigation-'+label
                        page.locator('.business-nav button').filter(has_text=label).click()
                        page.get_by_role('heading',name=label,exact=True).wait_for()
                        check(current,page.locator('.business-content').is_visible())
                else:
                    page.get_by_role('button',name='建设工作台',exact=False).click()
                    page.locator('.shell').wait_for(timeout=30000)
                    for label in ('安装与装配','领域能力模型','语义映射','连接与映射','本体包','智能体与技能','会话与运行','运行与审计'):
                        current='builder-navigation-'+label
                        if label=='运行与审计':
                            with page.expect_response(lambda response:urlsplit(response.url).path=='/api/system') as system_response:
                                with page.expect_response(lambda response:urlsplit(response.url).path=='/api/capabilities') as capability_response:
                                    page.locator('nav button').filter(has_text=label).click()
                            check('builder-runtime-data-loaded',system_response.value.ok and capability_response.value.ok)
                        else:
                            page.locator('nav button').filter(has_text=label).click()
                        page.get_by_role('heading',name=label,exact=True).wait_for()
                        check(current,page.locator('main').is_visible())
                    runtime_card=page.locator('.ant-card').filter(has=page.get_by_text('实际运行状态',exact=True)).first
                    runtime_card.get_by_text('可连接',exact=True).first.wait_for()
                    runtime_labels=runtime_card.locator('.ant-descriptions-item-label').all_text_contents()
                    report['runtimeFieldLabels']=runtime_labels
                    check('builder-runtime-fields-display-Chinese',bool(runtime_labels) and all(re.search('[\u3400-\u9fff]',label) for label in runtime_labels))
                    check('builder-runtime-values-display-Chinese',
                          runtime_card.get_by_text('合成示例数据，尚未完成生产业务验收',exact=True).is_visible()
                          and runtime_card.get_by_text('本地语义查询（SPARQL）',exact=True).is_visible()
                          and runtime_card.get_by_text('决策模型（DMN）',exact=True).is_visible())
                    # Element screenshot waits for stable layout; this must contain real loaded records.
                    runtime_card.screenshot(path=str(screens/'builder-runtime-chinese.png'),animations='disabled')
                auth.clear()
                context.close()
                contexts.remove(context)
        except Exception as exc:
            report['checks'].append({'name':current,'status':'FAIL','errorType':type(exc).__name__})
            report['diagnostic']={'path':urlsplit(page.url).path,'lastStage':current}
            safe=str(exc)
            for account in config.get('accounts',{}).values():
                for value in account.values():
                    if isinstance(value,str) and value:safe=safe.replace(value,'[REDACTED]')
            if auth.get('header'):safe=safe.replace(auth['header'],'[REDACTED]')
            report['diagnostic']['firstErrorLine']=safe.splitlines()[0][:300]
            print('FAIL '+current+' '+type(exc).__name__,flush=True)
        finally:
            for context in contexts:context.close()
            browser.close()
            report['finishedAt']=datetime.now(timezone.utc).isoformat()
            report['status']='PASS' if report['checks'] and all(c['status']=='PASS' for c in report['checks']) else 'FAIL'
            save()
    return 0 if report['status']=='PASS' else 1


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--accounts-file',required=True)
    parser.add_argument('--output',required=True)
    raise SystemExit(main(parser.parse_args()))
