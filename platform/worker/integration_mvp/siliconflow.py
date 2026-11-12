"""SiliconFlow images and ASR adapters. Explicit API origin, no retries or credential forwarding."""
from __future__ import annotations
import asyncio
import base64
import http.client
import io
import ipaddress
import socket
import ssl
import urllib.error
import urllib.request
import wave
from urllib.parse import urlsplit
import httpx
from PIL import Image
from .store import MVPError

BASES={'https://api.siliconflow.com/v1','https://api.siliconflow.cn/v1'}
IMAGE_BYTES=16*1024*1024
AUDIO_BYTES=4*1024*1024

def audio_input(raw,name):
    if not isinstance(raw,bytes) or not 44<len(raw)<=AUDIO_BYTES or not name.lower().endswith('.wav'):
        raise MVPError('AUDIO_FORMAT_UNSUPPORTED','首期转写接收不超过4MiB的PCM WAV；不把未验证的WebM/MP3格式冒称已支持',422)
    try:
        with wave.open(io.BytesIO(raw),'rb') as audio:
            duration=audio.getnframes()/audio.getframerate()
            if audio.getcomptype()!='NONE' or audio.getsampwidth()!=2 or audio.getnchannels() not in {1,2} or not 8000<=audio.getframerate()<=48000 or not 0<duration<=120:raise ValueError()
            return {'durationSeconds':duration,'channels':audio.getnchannels(),'sampleRate':audio.getframerate(),'encoding':'PCM_S16LE'}
    except (wave.Error,EOFError,ValueError,ZeroDivisionError):
        raise MVPError('AUDIO_FORMAT_UNSUPPORTED','WAV须为8～48kHz、16位PCM、单/双声道且不超过120秒',422) from None

def checked_image(raw):
    if not raw or len(raw)>IMAGE_BYTES:raise MVPError('IMAGE_SIZE_INVALID','图片为空或超过16MiB',422)
    try:
        with Image.open(io.BytesIO(raw)) as image:
            if image.format not in {'PNG','JPEG','WEBP'} or image.width*image.height>16_777_216:raise ValueError()
            image.verify()
        return raw
    except Exception:raise MVPError('IMAGE_BYTES_INVALID','服务返回未通过实际图片格式或像素校验',422) from None

class SiliconFlow:
    def __init__(self,base,key,*,transport=None,download_hosts=()):
        self.base=base.rstrip('/')
        if self.base not in BASES:raise MVPError('PROVIDER_ORIGIN_INVALID','硅基流动来源须明确选择官方国际站或国内站API，禁止凭据跨站回退',422)
        if not key or any(c.isspace() for c in key):raise MVPError('PROVIDER_CREDENTIAL_REQUIRED','尚未配置本项目硅基流动凭据',503)
        self.key=key;self.transport=transport;self.download_hosts=set(download_hosts)

    async def request(self,path,*,data=None,json=None,files=None,timeout=180):
        try:
            async with httpx.AsyncClient(transport=self.transport,trust_env=False,follow_redirects=False,timeout=timeout) as client:
                response=await client.post(self.base+path,headers={'Authorization':'Bearer '+self.key},data=data,json=json,files=files)
                if response.status_code!=200:
                    code={401:'PROVIDER_UNAUTHORIZED',403:'PROVIDER_FORBIDDEN',429:'PROVIDER_RATE_LIMIT',503:'PROVIDER_OVERLOADED'}.get(response.status_code,'PROVIDER_HTTP_FAILED')
                    raise MVPError(code,'硅基流动返回HTTP '+str(response.status_code)+'；已保存失败状态，不自动重发',502)
                if len(response.content)>2*1024*1024:raise MVPError('PROVIDER_RESPONSE_LIMIT','硅基流动JSON响应超限',502)
                try:return response.json()
                except ValueError:raise MVPError('PROVIDER_RESPONSE_INVALID','硅基流动返回无法解析的JSON',502) from None
        except httpx.TimeoutException:raise MVPError('PROVIDER_TIMEOUT','硅基流动请求超时，远端结果未知；不重发',504) from None
        except httpx.RequestError:raise MVPError('PROVIDER_UNREACHABLE','硅基流动连接失败，未切换站点、供应商或请求目标',502) from None

    async def image(self,model,prompt,*,size='1024x1024'):
        if not model or not isinstance(prompt,str) or not 1<=len(prompt)<=4000 or size not in {'512x512','1024x1024','1024x576','576x1024','768x1024','1024x768'}:
            raise MVPError('IMAGE_INPUT_INVALID','图片需要固定模型、1～4000字符提示词和受支持尺寸',422)
        result=await self.request('/images/generations',json={'model':model,'prompt':prompt,'image_size':size})
        rows=result.get('images') if isinstance(result,dict) else None
        if not isinstance(rows,list) or len(rows)!=1 or not isinstance(rows[0],dict):raise MVPError('IMAGE_RESPONSE_INVALID','首期图片响应须包含一项真实图片',502)
        if rows[0].get('b64_json'):
            try:raw=base64.b64decode(rows[0]['b64_json'],validate=True)
            except ValueError:raise MVPError('IMAGE_RESPONSE_INVALID','图片base64内容无效',502) from None
        else:
            url=rows[0].get('url','');parsed=urlsplit(url)
            if parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password or parsed.hostname not in self.download_hosts or parsed.port not in {None,443}:
                raise MVPError('IMAGE_DOWNLOAD_HOST_NOT_REGISTERED','图片已生成，但返回的存储来源尚未登记；不向未知来源发送请求或凭据',502)
            try:
                if self.transport is not None:
                    async with httpx.AsyncClient(transport=self.transport,trust_env=False,follow_redirects=False,timeout=60) as download:
                        async with download.stream('GET',url) as response:
                            if response.status_code!=200:raise MVPError('IMAGE_DOWNLOAD_FAILED','图片下载失败；保留生成状态，不重新调用模型',502)
                            raw=b''
                            async for block in response.aiter_bytes():
                                raw+=block
                                if len(raw)>IMAGE_BYTES:raise MVPError('IMAGE_SIZE_INVALID','图片下载超过16MiB，已停止读取',422)
                else:raw=await asyncio.to_thread(self._download_pinned,url,parsed.hostname,parsed.port or 443)
            except httpx.RequestError:raise MVPError('IMAGE_DOWNLOAD_FAILED','图片存储连接失败，未重发生成',502) from None
        return {'bytes':checked_image(raw),'model':model,'provider':'siliconflow','timings':result.get('timings'),'seed':result.get('seed')}

    @staticmethod
    def _download_pinned(url,hostname,port):
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self,*args):return None
        addresses=sorted({row[4][0] for row in socket.getaddrinfo(hostname,port,type=socket.SOCK_STREAM)})
        public=[address for address in addresses if ipaddress.ip_address(address).is_global]
        if not public or len(public)!=len(addresses):raise MVPError('IMAGE_DOWNLOAD_HOST_INVALID','图片下载域名解析到非公网地址，已阻断',502)
        class Connection(http.client.HTTPSConnection):
            def connect(self):
                sock=socket.create_connection((public[0],port),self.timeout,self.source_address)
                self.sock=self._context.wrap_socket(sock,server_hostname=hostname)
        class PinnedHandler(urllib.request.HTTPSHandler):
            def https_open(self,request):return self.do_open(Connection,request,context=self._context)
        try:
            req=urllib.request.Request(url,headers={'Accept':'image/png,image/jpeg,image/webp'})
            with urllib.request.build_opener(NoRedirect(),PinnedHandler(context=ssl.create_default_context())).open(req,timeout=60) as response:
                raw=response.read(IMAGE_BYTES+1)
                if response.status!=200:raise MVPError('IMAGE_DOWNLOAD_FAILED','短时效图片原件下载失败，未重新生成',502)
        except (urllib.error.URLError,OSError):raise MVPError('IMAGE_DOWNLOAD_FAILED','短时效图片原件连接或TLS校验失败，未重发生成',502) from None
        if not raw or len(raw)>IMAGE_BYTES:raise MVPError('IMAGE_SIZE_INVALID','图片原件为空或超过16MiB',422)
        return raw

    async def transcribe(self,model,raw,name):
        metadata=audio_input(raw,name)
        result=await self.request('/audio/transcriptions',data={'model':model},files={'file':('recording.wav',raw,'audio/wav')})
        if not isinstance(result,dict) or not isinstance(result.get('text'),str):raise MVPError('TRANSCRIPTION_RESPONSE_INVALID','硅基流动转写响应缺少实际text字段',502)
        if len(result['text'])>100000:raise MVPError('TRANSCRIPTION_RESPONSE_LIMIT','转写文本超过100000字符，未静默截断',502)
        return {'text':result['text'],'model':model,'provider':'siliconflow','audio':metadata,'silence':not bool(result['text'].strip())}
