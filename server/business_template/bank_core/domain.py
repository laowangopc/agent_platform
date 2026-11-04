"""Domain definitions own business vocabulary; the runtime owns persistence."""
from copy import deepcopy
import importlib
import json
from pathlib import Path
import re

from .common import digest

ROOT = Path(__file__).resolve().parents[1]

def read_json(path):
    return json.loads(Path(path).read_text('utf-8-sig'))

class Domain:
    def __init__(self, instance_file=None):
        self.instance_file = Path(instance_file or ROOT/'instance.json').resolve()
        self.instance = read_json(self.instance_file)
        if not re.fullmatch(r'[a-z][a-z0-9-]{2,63}', self.instance.get('id','')):
            raise ValueError('实例id须为3至64位小写字母、数字或短横线')
        domain = self.instance.get('domain','')
        if not re.fullmatch(r'[a-z][a-z0-9_]{1,63}', domain):
            raise ValueError('业务定义目录名无效')
        self.folder = ROOT/'domains'/domain
        if not self.folder.resolve().is_relative_to(ROOT.resolve()):
            raise ValueError('业务定义超出模板目录')
        for path in (self.folder, self.folder/'definition.json', self.folder/'seed.json'):
            if path.is_symlink() or path.is_junction(): raise ValueError('业务定义不能通过链接跨目录引用')
        self.definition = read_json(self.folder/'definition.json')
        self.seeds = read_json(self.folder/'seed.json')
        hooks = self.folder/'hooks.py'
        self.hooks = importlib.import_module(f'domains.{domain}.hooks') if hooks.exists() else None
        self.version = digest({'definition':self.definition,'seed':self.seeds,
                               'hooks':hooks.read_text('utf-8') if hooks.exists() else None})
        self.evaluation = bool(self.instance.get('features',{}).get('evaluation', True))

    def public(self):
        return {'instanceId':self.instance['id'],'title':self.instance['title'],
                'version':self.instance['version'],'domain':self.definition,
                'features':{'evaluation':self.evaluation}}

    def customer(self, data):
        customer = data.get('customer')
        if isinstance(customer, dict) and customer.get('id') and customer.get('name'):
            return deepcopy(customer)
        party = next((p for p in data.get('parties',[]) if p.get('role')=='APPLICANT'),None)
        if not party or not isinstance(party.get('id'),str) or not isinstance(party.get('name'),str):
            raise ValueError('业务数据须提供customer或APPLICANT主体的id及name')
        return {'id':party['id'],'name':party['name']}

    def validate(self, data):
        if not isinstance(data,dict): raise ValueError('业务数据须为JSON对象')
        ident = data.get('applicationId')
        if not isinstance(ident,str) or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}',ident) is None:
            raise ValueError('申请编号须为不含路径的ASCII编号，最长128位')
        self.customer(data)
        if data.get('businessType') != self.definition['businessType']:
            raise ValueError('业务类型与当前实例不符')
        from datetime import date
        date.fromisoformat(data.get('businessDate',''))
        def walk(v):
            if isinstance(v,dict):
                if 'amountMinor' in v and v['amountMinor'] is not None and type(v['amountMinor']) is not int:
                    raise ValueError('金额amountMinor须用整数分，缺失保留null')
                for item in v.values(): walk(item)
            elif isinstance(v,list):
                for item in v: walk(item)
        walk(data)
        if self.hooks and hasattr(self.hooks,'validate'): self.hooks.validate(data)
        digest(data)
        return deepcopy(data)

    def platform_input(self, data):
        return {'schemaVersion':self.definition['inputSchema'],
                'reportScope':{'customerId':self.customer(data)['id'],
                               'applicationIds':[data['applicationId']], 'asOf':data.get('businessDate')},
                'businessData':{'customer':self.customer(data),'applications':[deepcopy(data)]}}

    def parse_report(self, content, config):
        if self.hooks and hasattr(self.hooks,'parse_report'): return self.hooks.parse_report(content,config)
        return None
