"""MCP OAuth discovery, consent and exchange against a disposable local dashboard."""

import base64
import hashlib
import json
import re
import secrets
import sqlite3
import unittest
import urllib.error
import urllib.parse
import urllib.request

if __package__:
    from . import test_dashboard as panel
else:
    import test_dashboard as panel


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class McpOAuthTests(unittest.TestCase):
    setUp = panel.DashboardTest.setUp
    sign_in = panel.DashboardTest.sign_in
    enroll_client = panel.DashboardTest.enroll_client
    issuer = 'https://independent.example.org'
    resource = issuer + '/mcp'
    callback = 'http://127.0.0.1:41623/oauth/callback'
    web_callback = 'https://assistant.example.org/callback'

    def start_dashboard(self, env):
        env.update(APP_ENV='local', PCP_PUBLIC_HOST='independent.example.org',
                   PCP_OAUTH_REDIRECT_URIS=self.web_callback, PCP_DIRECTORY_FILE=str(self.work / 'nodes.json'))
        panel.DashboardTest.start_dashboard(self, env)
        self.machine = panel.Browser(self.base)

    def register(self, status=201, **metadata):
        data = {'client_name': 'Desktop assistant', 'redirect_uris': [self.callback, self.web_callback],
                'token_endpoint_auth_method': 'none', 'grant_types': ['authorization_code', 'refresh_token'],
                'response_types': ['code'], **metadata}
        result, _, body = self.machine.request('/oauth/register', data=json.dumps(data).encode(),
                                               headers={'Content-Type': 'application/json'})
        self.assertEqual(result, status, body[:300])
        client = json.loads(body)
        if status == 201:
            self.assertEqual(client['grant_types'], ['authorization_code'])
            self.assertEqual(client['token_endpoint_auth_method'], 'none')
            self.assertNotIn('client_secret', client)
            return client['client_id']
        return client['error']

    def request_url(self, client, **changes):
        self.verifier = secrets.token_urlsafe(40)
        digest = hashlib.sha256(self.verifier.encode()).digest()
        params = {'response_type': 'code', 'client_id': client, 'redirect_uri': self.callback,
                  'code_challenge': base64.urlsafe_b64encode(digest).decode().rstrip('='),
                  'code_challenge_method': 'S256', 'resource': self.resource, 'state': 'x+1&y=z',
                  'scope': 'mcp:read', **changes}
        return '/oauth/authorize?' + urllib.parse.urlencode(params)

    def prompt(self, browser, client):
        status, _, body = browser.request(self.request_url(client))
        self.assertEqual(status, 200, body[:300])
        self.assertIn(self.callback.encode(), body)
        self.assertIn(b'Desktop assistant', body)
        self.assertNotIn(b'pcp_request_', body)
        self.assertNotIn(b' checked', body)
        return re.search(rb'name="request_id" value="([0-9a-f]+)"', body)[1].decode(), body

    def decide(self, browser, nonce, decision='allow', **fields):
        # Never follow an app callback, even if a test fails.
        opener = urllib.request.build_opener(NoRedirect, urllib.request.HTTPCookieProcessor(browser.jar))
        body = urllib.parse.urlencode({'_token': browser.token, 'request_id': nonce,
                                       'decision': decision, **fields}, doseq=True).encode()
        with self.assertRaises(urllib.error.HTTPError) as caught:
            opener.open(self.base + '/oauth/authorize', data=body, timeout=10)
        with caught.exception as reply:
            self.assertEqual(reply.code, 303, reply.read()[:500])
            callback, query = reply.headers['Location'].split('?', 1)
        self.assertEqual(callback, self.callback)
        params = urllib.parse.parse_qs(query)
        self.assertEqual(params['state'], ['x+1&y=z'])
        self.assertEqual(params['iss'], [self.issuer])
        if decision == 'deny':
            self.assertEqual(params['error'], ['access_denied'])
            self.assertNotIn('code', params)
            return
        return params['code'][0]

    def exchange(self, client, code, status=200, **changes):
        fields = {'grant_type': 'authorization_code', 'client_id': client, 'code': code,
                  'redirect_uri': self.callback, 'resource': self.resource,
                  'code_verifier': self.verifier, **changes}
        result, _, body = self.machine.request('/oauth/token', fields=fields)
        self.assertEqual(result, status)
        response = json.loads(body)
        if status == 200:
            self.assertEqual(response['expires_in'], 3600)
            self.assertEqual(response['scope'], 'mcp:read')
            self.assertEqual(response['token_type'], 'Bearer')
            self.assertNotIn('refresh_token', response)
            return response['access_token']
        self.assertNotIn('access_token', response)
        return response['error']

    def test_discovery_registration_and_rejected_metadata(self):
        request = urllib.request.Request(self.base + '/mcp', data=b'{}', headers={'Content-Type': 'application/json'})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.machine.client.open(request, timeout=10)
        with caught.exception as challenge:
            self.assertEqual(challenge.code, 401)
            header = challenge.headers['WWW-Authenticate']
            self.assertIn('resource_metadata="' + self.issuer + '/.well-known/oauth-protected-resource/mcp"', header)
            self.assertIn('scope="mcp:read"', header)
        for suffix in ['', '/mcp']:
            doc = json.loads(self.machine.request('/.well-known/oauth-protected-resource' + suffix)[2])
            self.assertEqual(doc['resource'], self.resource)
            self.assertEqual(doc['authorization_servers'], [self.issuer])
        metadata = json.loads(self.machine.request('/.well-known/oauth-authorization-server')[2])
        self.assertEqual(metadata['issuer'], self.issuer)
        self.assertEqual(metadata['token_endpoint'], self.issuer + '/oauth/token')
        self.assertEqual(metadata['code_challenge_methods_supported'], ['S256'])
        self.assertEqual(metadata['token_endpoint_auth_methods_supported'], ['none'])
        self.register()
        self.assertFalse(list(self.machine.jar))
        for uri in ['http://app.example.org/oauth', 'https://unlisted.example.org/callback',
                    self.web_callback + '/extra', self.callback + '#fragment',
                    'http://127.0.0.1:4000@outside.test/oauth', 'http://localhost.test:4000/oauth']:
            self.assertEqual(self.register(400, redirect_uris=[uri]), 'invalid_redirect_uri')
        self.assertEqual(self.register(400, token_endpoint_auth_method='client_secret_basic'),
                         'invalid_client_metadata')

    def test_panel_login_csrf_denial_and_exact_authorization(self):
        client = self.register()
        browser = panel.Browser(self.base)
        self.assertEqual(browser.request(self.request_url(client))[1], '/login')
        response = browser.post('/login', username='operator', password=self.password)
        self.assertEqual(response[1], '/oauth/authorize')
        self.assertIn(self.callback.encode(), response[2])
        for params in [{'redirect_uri': self.callback + '/'}, {'code_challenge_method': 'plain'},
                       {'resource': 'https://other.example.org/mcp'}, {'scope': 'mcp:write'},
                       {'response_type': 'token'}, {'code_challenge': 'bad'}]:
            self.assertEqual(browser.request(self.request_url(client, **params))[0], 400)
        url = self.request_url(client) + '&client_id=' + client
        self.assertEqual(browser.request(url)[0], 400)
        nonce, _ = self.prompt(browser, client)
        self.assertEqual(browser.request('/oauth/authorize', fields={'request_id': nonce})[0], 419)
        self.decide(browser, nonce, decision='deny', redirect_uri=self.web_callback)
        self.assertEqual(browser.post('/oauth/authorize', request_id=nonce, decision='deny')[0], 400)
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM pcp_mcp_oauth_codes').fetchone()[0], 0)
            db.execute("UPDATE pcp_mcp_oauth_clients SET expires_at='2000-01-01 00:00:00'")
        self.assertEqual(browser.request(self.request_url(client))[0], 400)

    def test_grants_exact_exchange_and_revocation(self):
        op = self.sign_in()
        op.post('/sites', domain='alpha.example', aliases='www.alpha.example')
        op.post('/sites', domain='beta.example')
        owner, _, _ = self.enroll_client(op, 'alice', ['alpha.example'])
        client, other = self.register(), self.register()
        nonce, body = self.prompt(owner, client)
        self.assertIn(b'www.alpha.example', body)
        self.assertNotIn(b'beta.example', body)
        self.assertNotIn(b'pcp_list_servers', body)
        fields = {'tools[]': ['pcp_list_sites'], 'sites[]': ['alpha.example']}
        for change in [{'sites[]': ['beta.example']}, {'tools[]': ['pcp_fleet_overview']},
                       {'tools[]': ['pcp_request_tls']}, {'sites[]': []}]:
            result = owner.post('/oauth/authorize', request_id=nonce, decision='allow', **{**fields, **change})
            self.assertEqual(result[0], 422)
        code = self.decide(owner, nonce, **fields)
        self.assertEqual(self.exchange(client, code, 400, resource='https://other.test/mcp'), 'invalid_target')
        self.assertEqual(self.exchange(client, code, 400, scope='mcp:write'), 'invalid_scope')
        self.assertEqual(self.exchange(other, code, 400), 'invalid_grant')
        self.assertEqual(self.exchange(client, code, 400, redirect_uri=self.web_callback), 'invalid_grant')
        self.assertEqual(self.exchange(client, code, 400, code_verifier='x' * 50), 'invalid_grant')
        access = self.exchange(client, code)
        status, _, payload = self.machine.request('/mcp', data=b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}',
            headers={'Authorization': 'Bearer ' + access, 'Content-Type': 'application/json',
                     'Accept': 'application/json, text/event-stream'})
        self.assertEqual(status, 200)
        self.assertEqual([tool['name'] for tool in json.loads(payload)['result']['tools']], fields['tools[]'])
        self.assertNotIn(access.encode(), owner.request('/account/mcp')[2])
        with sqlite3.connect(self.db) as db:
            row = db.execute('SELECT tools, sites, oauth_resource, oauth_client_id, token_hash FROM pcp_mcp_tokens').fetchone()
            self.assertEqual(json.loads(row[0]), fields['tools[]'])
            self.assertEqual(json.loads(row[1]), fields['sites[]'])
            self.assertEqual(row[2:4], (self.resource, client))
            self.assertEqual(row[4], hashlib.sha256(access.encode()).hexdigest())
            self.assertEqual(db.execute('SELECT code_hash FROM pcp_mcp_oauth_codes').fetchone()[0],
                             hashlib.sha256(code.encode()).hexdigest())
        for app, count in [(other, 1), (client, 0), (client, 0)]:
            self.assertEqual(self.machine.request('/oauth/revoke', fields={'client_id': app, 'token': access})[0], 200)
            with sqlite3.connect(self.db) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM pcp_mcp_tokens').fetchone()[0], count)
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM pcp_mcp_events WHERE event='token.revoked'").fetchone()[0], 1)

    def test_global_consent_code_expiry_replay_and_account_changes(self):
        op = self.sign_in()
        op.post('/sites', domain='alpha.example')
        client = self.register()
        nonce, _ = self.prompt(op, client)
        tools = {'tools[]': ['pcp_list_servers']}
        status = op.post('/oauth/authorize', request_id=nonce, decision='allow',
                         **tools, **{'sites[]': ['alpha.example']})[0]
        self.assertEqual(status, 422)
        code = self.decide(op, nonce, all_sites=1, **tools)
        self.exchange(client, code)
        self.assertEqual(self.exchange(client, code, 400), 'invalid_grant')
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM pcp_mcp_tokens').fetchone()[0], 0)
        nonce, _ = self.prompt(op, client)
        code = self.decide(op, nonce, all_sites=1, **tools)
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE pcp_mcp_oauth_codes SET expires_at='2000-01-01 00:00:00'")
        self.assertEqual(self.exchange(client, code, 400), 'invalid_grant')
        owner, profile, _ = self.enroll_client(op, 'alice', ['alpha.example'])
        nonce, _ = self.prompt(owner, client)
        code = self.decide(owner, nonce, all_sites=1, **{'tools[]': ['pcp_list_sites']})
        op.post(profile + '/reset')
        self.assertEqual(self.exchange(client, code, 400), 'invalid_grant')
