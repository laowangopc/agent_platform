"""One HTTPS entrance; exact host routing to fixed loopback application origins."""
from __future__ import annotations
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

HOP = {'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization', 'te', 'trailer',
       'transfer-encoding', 'upgrade', 'content-length'}


def application(settings):
    targets = settings['routes']
    for host, target in targets.items():
        if not target.startswith('http://127.0.0.1:') or '/' in host or '*' in host:
            raise ValueError('Gateway accepts exact hosts and fixed loopback upstreams only')
    client = httpx.AsyncClient(trust_env=False, follow_redirects=False,
                              timeout=httpx.Timeout(connect=5, read=190, write=30, pool=5))

    @asynccontextmanager
    async def lifespan(app):
        yield
        await client.aclose()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    @app.api_route('/{path:path}', methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS'])
    async def forward(request: Request, path: str):
        host = request.url.hostname
        if host not in targets:
            return JSONResponse({'code': 'HOST_NOT_REGISTERED', 'message': '该入口主机名未登记。'}, status_code=421)
        if request.method not in {'GET', 'HEAD', 'OPTIONS'}:
            origin = request.headers.get('origin')
            expected = 'https://' + request.headers.get('host', '')
            if origin and origin != expected:
                return JSONResponse({'code': 'ORIGIN_REJECTED', 'message': '请求来源与当前系统不一致。'}, status_code=403)
        headers = {key: value for key, value in request.headers.items() if key.lower() not in HOP and
                   key.lower() not in {'forwarded', 'x-forwarded-proto', 'x-forwarded-host', 'x-forwarded-for'}}
        headers.update({'X-Forwarded-Proto': 'https', 'X-Forwarded-Host': request.headers.get('host', ''),
                        'X-Forwarded-For': request.client.host})
        content = bytearray()
        async for chunk in request.stream():
            content.extend(chunk)
            if len(content) > 20 * 1024 * 1024:
                return JSONResponse({'code': 'REQUEST_TOO_LARGE'}, status_code=413)
        suffix = request.url.query
        url = targets[host] + '/' + path + ('?' + suffix if suffix else '')
        try:
            response = await client.send(client.build_request(request.method, url, headers=headers, content=bytes(content)), stream=True)
        except httpx.RequestError:
            return JSONResponse({'code': 'UPSTREAM_UNAVAILABLE', 'message': '对应应用服务暂不可用。'}, status_code=503)

        async def body():
            try:
                async for chunk in response.aiter_raw():
                    yield chunk
            finally:
                await response.aclose()

        reply = StreamingResponse(body(), status_code=response.status_code)
        reply.raw_headers = [(key, value) for key, value in response.headers.raw if key.decode().lower() not in HOP]
        return reply

    return app


def main():
    import uvicorn
    settings = json.loads(Path(os.environ.get('YITONG_GATEWAY_SETTINGS', '/opt/yitong-uap/shared/private/gateway.json')).read_text())
    uvicorn.run(application(settings), host='0.0.0.0', port=settings['port'], proxy_headers=False,
                ssl_keyfile=settings['tlsKeyFile'], ssl_certfile=settings['tlsCertFile'], access_log=False)


if __name__ == '__main__':
    main()
