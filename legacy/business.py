"""Separate process, identity and SQLite per business; reuse the frozen template sources."""
from __future__ import annotations
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'business_template'))


def main():
    import uvicorn
    settings = json.loads(Path(os.environ['YITONG_BUSINESS_SETTINGS']).read_text(encoding='utf-8'))
    admin_password = Path(settings['adminPasswordFile']).read_text(encoding='utf-8-sig').strip()
    if (len(admin_password) < 24 or any(char.isspace() for char in admin_password)):
        raise ValueError('A per-instance administrator password is missing or malformed')
    os.environ['BANK_DATA_API_TOKEN_FILE'] = settings['dataTokenFile']
    os.environ.pop('BANK_DATA_API_TOKEN', None)
    os.environ['BANK_PLATFORM_TOKEN'] = Path(settings['platformTokenFile']).read_text(encoding='utf-8').strip()
    os.environ['SSL_CERT_FILE'] = settings['caFile']
    os.environ['BANK_PLATFORM_CA_FILE'] = settings['caFile']
    if settings.get('networkPolicyFile'):
        os.environ['BANK_NETWORK_POLICY_FILE'] = settings['networkPolicyFile']
    from bank_core.app import create_app
    app = create_app(settings['instanceFile'], settings['runtime'], admin_password=admin_password)
    # The template checks exact same-origin writes. Forwarded protocol is trusted only from the local gateway.
    uvicorn.run(app, host='127.0.0.1', port=settings['port'], proxy_headers=True,
                forwarded_allow_ips='127.0.0.1', access_log=False)


if __name__ == '__main__':
    main()
