"""Add isolated UAP-only VPN and allowlisted CONNECT proxy using user-designated files."""
import json
from pathlib import Path
import re
import secrets
import warnings
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs12
from shared_host_deploy import connect,run,audit,PROJECT,RUNTIME,write,stamp

VPN_IMAGE='sha256:851aee90e018a69399e09523472613b5b19d82b51a4ba0488ace3425c5ed9d14'
NODE_IMAGE='node@sha256:c610fcdfb1d5b4740dd70c284ed3cb16bb857e0f7166196e36a5501df7a3aa32'

def main():
    source=Path('E:/屹通/IT/YT-VPN/24-公司VPN')
    private=RUNTIME/'private/product-studio-vpn';private.mkdir(exist_ok=True)
    work=RUNTIME/'product-studio-integration';work.mkdir(exist_ok=True)
    raw=(source/'账号.txt').read_bytes()
    try:text=raw.decode('utf-8-sig')
    except UnicodeError:text=raw.decode('gb18030')
    match=re.search(r'用户名\s*[:：]\s*(\S+)\s+密码\s*[:：]\s*(\S+)',text)
    if not match:raise ValueError('Designated VPN credential file format not recognized; values suppressed')
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        key,cert,chain=pkcs12.load_key_and_certificates(next((source/'config').glob('*.p12')).read_bytes(),None)
    values={'auth-user-pass.txt':(match[1]+'\n'+match[2]+'\n').encode(),
        'client-key.pem':key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()),
        'client-cert.pem':cert.public_bytes(serialization.Encoding.PEM),
        'ca.pem':b''.join(c.public_bytes(serialization.Encoding.PEM) for c in chain),
        'tls-auth.key':next((source/'config').glob('*tls.key')).read_bytes()}
    auth_file=private/'proxy-auth.txt'
    if not auth_file.exists():auth_file.write_text('yitong:'+secrets.token_urlsafe(36),encoding='utf-8')
    values['proxy-auth.txt']=auth_file.read_bytes()
    values['client.ovpn']=b'''client
dev tun0
proto udp
remote 36.7.154.105 29777
resolv-retry 5
nobind
persist-key
persist-tun
remote-cert-tls server
auth-user-pass /uap-private/auth-user-pass.txt
auth-nocache
ca /uap-private/ca.pem
cert /uap-private/client-cert.pem
key /uap-private/client-key.pem
tls-auth /uap-private/tls-auth.key 1
cipher AES-128-CBC
data-ciphers AES-128-GCM:AES-256-GCM:AES-128-CBC
data-ciphers-fallback AES-128-CBC
auth SHA1
redirect-gateway def1
verb 3
'''
    for name,value in values.items():
        dest=private/name
        if dest.exists() and dest.read_bytes()!=value:raise ValueError('Preserve existing dedicated VPN input')
        if not dest.exists():dest.write_bytes(value)
        dest.chmod(0o600)
    ssh=connect();before=audit(ssh);receipt={'status':'NOT_STARTED','scope':'NEW_UAP_VPN_NAMESPACE_ONLY'}
    try:
        pre=run(ssh,'set -e\ntest ! -e /opt/yitong-uap/shared/product-vpn\n! docker container inspect yitong-uap-product-vpn >/dev/null 2>&1\n! docker container inspect yitong-uap-product-proxy >/dev/null 2>&1\n! docker network inspect yitong-uap-egress >/dev/null 2>&1\ninstall -d -m 0700 -o ubuntu -g ubuntu /opt/yitong-uap/shared/product-vpn\n',sudo=True)
        if pre['exitCode']:raise ValueError('New VPN resource names/path already exist; preserve state')
        with ssh.open_sftp() as sftp:
            for name,value in values.items():
                with sftp.open('/opt/yitong-uap/shared/product-vpn/'+name,'wx') as out:out.write(value)
                sftp.chmod('/opt/yitong-uap/shared/product-vpn/'+name,0o600)
            for name in ['vpn-init.sh','vpn-connect-proxy.cjs']:
                with sftp.open('/opt/yitong-uap/shared/product-vpn/'+name,'wx') as out:out.write((PROJECT/'server/product_studio'/name).read_bytes())
                sftp.chmod('/opt/yitong-uap/shared/product-vpn/'+name,0o644)
        script=f'''set -e
chown -R root:root /opt/yitong-uap/shared/product-vpn
docker network create --label owner=yitong-uap yitong-uap-egress
docker run -d --pull never --name yitong-uap-product-vpn --network yitong-uap-egress --cap-drop ALL --cap-add NET_ADMIN --device /dev/net/tun --cpus .25 --memory 128m --pids-limit 80 --read-only --tmpfs /tmp:rw,nosuid,mode=1777 --log-driver local --log-opt max-size=5m --log-opt max-file=2 -p 127.0.0.1:18888:18888 -v /opt/yitong-uap/shared/product-vpn:/uap-private:ro --entrypoint /bin/sh {VPN_IMAGE} /uap-private/vpn-init.sh
docker run -d --pull never --name yitong-uap-product-proxy --network container:yitong-uap-product-vpn --cap-drop ALL --security-opt no-new-privileges:true --cpus .25 --memory 128m --pids-limit 80 --read-only --tmpfs /tmp:rw,nosuid,mode=1777 --log-driver local --log-opt max-size=5m --log-opt max-file=2 -v /opt/yitong-uap/shared/product-vpn/proxy-auth.txt:/uap-private/proxy-auth.txt:ro -v /opt/yitong-uap/shared/product-vpn/vpn-connect-proxy.cjs:/uap/vpn-connect-proxy.cjs:ro --entrypoint node {NODE_IMAGE} /uap/vpn-connect-proxy.cjs
'''
        receipt['installation']=run(ssh,script,sudo=True)
        receipt['status']='CREATED_REQUIRES_TUNNEL_VERIFICATION' if receipt['installation']['exitCode']==0 else 'FAILED'
    except Exception as exc:receipt.update(status='FAILED',failureType=type(exc).__name__,message=str(exc))
    finally:
        after=audit(ssh);receipt['businessMetadataUnchanged']=before['containers']==after['containers'] and before['configs']==after['configs']
        write(work/('vpn-setup-'+stamp()+'.json'),receipt);ssh.close()
    print(json.dumps({k:v for k,v in receipt.items() if k!='installation'},ensure_ascii=False))
    return 0 if receipt['status'].startswith('CREATED') else 1

if __name__=='__main__':raise SystemExit(main())
