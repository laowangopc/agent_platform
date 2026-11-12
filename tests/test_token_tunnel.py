"""Tunnel connections must preserve the selected TLS and credential origin."""
import importlib.util
from pathlib import Path
import socket
import pytest

spec=importlib.util.spec_from_file_location('token_tunnel',Path(__file__).resolve().parents[1]/'tools/issue_token.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)

def test_only_exact_origin_dialing_changes_and_resolver_is_restored(monkeypatch):
    calls=[]
    def original(host,port,*args,**kwargs):
        calls.append((host,port));return []
    monkeypatch.setattr(socket,'getaddrinfo',original)
    with pytest.raises(RuntimeError):
        with module.local_tunnel_resolution('https://uap.example:9443',19443):
            socket.getaddrinfo('uap.example',9443)
            socket.getaddrinfo('uap.example',443)
            socket.getaddrinfo('another.example',9443)
            raise RuntimeError('TEST_ONLY interrupted request')
    assert calls==[('127.0.0.1',19443),('uap.example',443),('another.example',9443)]
    assert socket.getaddrinfo is original

def test_tunnel_requires_verified_https_origin():
    with pytest.raises(ValueError):
        with module.local_tunnel_resolution('http://uap.example',19443):pass
