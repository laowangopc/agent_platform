import asyncio
import base64
import io
import json
import wave
from PIL import Image
import httpx
import pytest
from integration_mvp.siliconflow import SiliconFlow,audio_input
from integration_mvp.store import MVPError

def wav(seconds=1):
    output=io.BytesIO()
    with wave.open(output,'wb') as audio:audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(16000);audio.writeframes(b'\0\0'*16000*seconds)
    return output.getvalue()

@pytest.mark.asyncio
async def test_real_png_bytes_and_no_credential_on_storage_download():
    raw=io.BytesIO();Image.new('RGB',(32,32),'red').save(raw,format='PNG');calls=[]
    def handler(req):
        calls.append(req)
        if req.method=='POST':return httpx.Response(200,json={'images':[{'url':'https://storage.example/output.png'}]})
        return httpx.Response(200,content=raw.getvalue(),headers={'Content-Type':'image/png'})
    provider=SiliconFlow('https://api.siliconflow.com/v1','TEST_ONLY_KEY',transport=httpx.MockTransport(handler),download_hosts=['storage.example'])
    result=await provider.image('TEST_ONLY_IMAGE_MODEL','TEST_ONLY image')
    assert result['bytes']==raw.getvalue()
    assert calls[0].headers['Authorization']=='Bearer TEST_ONLY_KEY'
    assert 'Authorization' not in calls[1].headers

@pytest.mark.asyncio
async def test_audio_is_multipart_with_actual_file_bytes():
    raw=wav();calls=[]
    def handler(req):calls.append(req);return httpx.Response(200,json={'text':'TEST_ONLY transcription'})
    p=SiliconFlow('https://api.siliconflow.com/v1','TEST_ONLY_KEY',transport=httpx.MockTransport(handler))
    result=await p.transcribe('FunAudioLLM/SenseVoiceSmall',raw,'input.wav')
    assert result['text']=='TEST_ONLY transcription'
    assert raw in calls[0].content and calls[0].headers['content-type'].startswith('multipart/form-data')

@pytest.mark.asyncio
async def test_no_unknown_download_target_or_retry():
    count=[]
    def handler(req):count.append(req);return httpx.Response(200,json={'images':[{'url':'https://127.0.0.1/private'}]})
    p=SiliconFlow('https://api.siliconflow.com/v1','TEST_ONLY_KEY',transport=httpx.MockTransport(handler))
    with pytest.raises(MVPError) as error:await p.image('TEST_ONLY','TEST_ONLY')
    assert error.value.code=='IMAGE_DOWNLOAD_HOST_NOT_REGISTERED' and len(count)==1

@pytest.mark.asyncio
@pytest.mark.parametrize('status,code',[(401,'PROVIDER_UNAUTHORIZED'),(429,'PROVIDER_RATE_LIMIT'),(503,'PROVIDER_OVERLOADED')])
async def test_provider_errors_are_explicit_no_cross_site_fallback(status,code):
    calls=[]
    def handler(req):calls.append(req);return httpx.Response(status,json={'message':'TEST_ONLY'})
    p=SiliconFlow('https://api.siliconflow.com/v1','TEST_ONLY_KEY',transport=httpx.MockTransport(handler))
    with pytest.raises(MVPError) as error:await p.transcribe('TEST_ONLY',wav(),'x.wav')
    assert error.value.code==code and len(calls)==1

def test_audio_limits_and_official_api_only():
    with pytest.raises(MVPError):audio_input(wav(),'recording.webm')
    with pytest.raises(MVPError):audio_input(wav(121),'recording.wav')
    with pytest.raises(MVPError):SiliconFlow('https://untrusted.example/v1','TEST_ONLY')
    with pytest.raises(MVPError):SiliconFlow('https://api.siliconflow.com/v1','')
