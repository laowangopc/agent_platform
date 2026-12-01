"""Sign in to the deployment's Keycloak through the realm login form with Authorization Code + PKCE, as a browser does.

Shared by the delivery drill and the domain evaluation (evaluation layer 2). No password grant, no direct grant: the
Studio client stays a public PKCE client. A temporary password is replaced on first sign-in; the new one is returned
to the caller and never printed or logged.
"""
from __future__ import annotations

import base64
import hashlib
import html
import json
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request


def sign_in(studio: str, idp: str, username: str, password: str, client_id: str = 'uap-studio') -> dict:
    """Returns {'token', 'claims', 'password', 'changed'}; `password` is the one now valid for the account."""
    cookies = {}

    class NoStudioRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None if newurl.startswith(studio) else super().redirect_request(req, fp, code, msg, headers, newurl)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoStudioRedirect())

    def call(url, data=None):
        request = urllib.request.Request(url, data=data, headers={'Cookie': '; '.join(k + '=' + v for k, v in cookies.items())} if cookies else {})
        try:
            response = opener.open(request, timeout=30)
        except urllib.error.HTTPError as error:
            response = error
        for value in response.headers.get_all('Set-Cookie') or []:
            name, _, rest = value.partition('=')
            cookies[name.strip()] = rest.split(';', 1)[0]
        return response.status if hasattr(response, 'status') else response.code, dict(response.headers), response.read().decode('utf-8', 'replace')

    def form_action(page):
        match = re.search(r'<form[^>]+action="([^"]+)"', page)
        if not match:
            raise RuntimeError('Sign-in page has no form')
        return html.unescape(match.group(1))
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    query = urllib.parse.urlencode({'client_id': client_id, 'redirect_uri': studio + '/', 'response_type': 'code', 'scope': 'openid',
                                    'state': secrets.token_hex(8), 'code_challenge': challenge, 'code_challenge_method': 'S256'})
    _, _, page = call(idp + '/protocol/openid-connect/auth?' + query)
    _, headers, page = call(form_action(page), urllib.parse.urlencode({'username': username, 'password': password}).encode())
    changed = False
    if 'password-new' in page:  # first sign-in replaces the temporary password
        new_password = secrets.token_urlsafe(18)
        _, headers, page = call(form_action(page), urllib.parse.urlencode({'password-new': new_password, 'password-confirm': new_password}).encode())
        password, changed = new_password, True
    code = urllib.parse.parse_qs(urllib.parse.urlsplit(headers.get('Location', '')).query).get('code', [''])[0]
    if not code:
        raise RuntimeError('No authorization code was issued')
    _, _, body = call(idp + '/protocol/openid-connect/token', urllib.parse.urlencode({'grant_type': 'authorization_code', 'code': code,
                      'redirect_uri': studio + '/', 'client_id': client_id, 'code_verifier': verifier}).encode())
    token = json.loads(body)['access_token']
    claims = json.loads(base64.urlsafe_b64decode(token.split('.')[1] + '=='))
    return {'token': token, 'claims': claims, 'password': password, 'changed': changed}
