"""Core test HTTP client preserving safe operation/error identity, never payloads."""
import json
import re
import urllib.error
import urllib.request
from release_common import Client as BaseClient


class ApiFailure(RuntimeError):
    def __init__(self,method,path,status,code,request_id=''):
        self.operation={'method':method,'path':path,'httpStatus':status,'code':code,'requestId':request_id}
        super().__init__(f'{method} {path}: HTTP {status} {code}; payload and credentials omitted')


class Client(BaseClient):
    def call(self,method,path,body=None,*,text=False):
        if not path.startswith('/api/') or '://' in path or '\\' in path:
            raise ValueError('Qualification calls only the configured Core API')
        request=urllib.request.Request(self.base+path,method=method,data=None if body is None else json.dumps(body).encode(),
             headers={'Authorization':'Bearer '+self.token,'Content-Type':'application/json'})
        try:
            with self.opener.open(request,timeout=self.timeout) as response:
                data=response.read(8_000_001)
                if len(data)>8_000_000:raise ValueError('Qualification response exceeded evidence size limit')
                value=data.decode('utf-8')
                return value if text else json.loads(value)
        except urllib.error.HTTPError as exc:
            code='API_ERROR';request_id=''
            try:
                error=json.loads(exc.read(65536).decode('utf-8'))
                candidate=error.get('code','')
                if re.fullmatch(r'[A-Z][A-Z0-9_]{1,79}',str(candidate)):code=candidate
                if re.fullmatch(r'[A-Za-z0-9-]{1,80}',str(error.get('requestId',''))):request_id=error['requestId']
            except (ValueError,UnicodeError):pass
            raise ApiFailure(method,path,exc.code,code,request_id) from None
        except (urllib.error.URLError,TimeoutError):
            raise ApiFailure(method,path,0,'TRANSPORT_FAILURE') from None
