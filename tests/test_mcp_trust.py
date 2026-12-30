"""Account permissions, metering and human approvals with an isolated host socket."""

import json
import re
import socket
import sqlite3
import threading
import unittest

if __package__:
    from . import test_mcp
else:
    import test_mcp


class TrustTests(unittest.TestCase):
    setUp = test_mcp.McpTests.setUp
    sign_in = test_mcp.McpTests.sign_in
    enroll_client = test_mcp.McpTests.enroll_client
    rpc = test_mcp.McpTests.rpc
    reply = test_mcp.McpTests.reply
    call = test_mcp.McpTests.call
    tools = test_mcp.McpTests.tools
    denied = test_mcp.McpTests.denied

    def start_dashboard(self, env):
        env['PCP_ACTION_SOCKET'] = str(self.work / 'ops.sock')
        test_mcp.McpTests.start_dashboard(self, env)

    def token(self, op, tools, sites=()):
        code, _, html = op.post('/account/mcp', name='Test connection', scope='all',
                                **{'tools[]': tools, 'sites[]': sites})
        self.assertEqual(code, 200)
        match = re.search(rb'id="mcp-token"[^>]*>(pcp_[0-9a-f]{64})', html)
        self.assertIsNotNone(match)
        return match[1].decode()

    def test_limited_access_activity_and_plan(self):
        op = self.sign_in()
        op.post('/sites', domain='one.test', aliases='www.one.test')
        op.post('/sites', domain='other.test')
        client, _, _ = self.enroll_client(op, 'client', ['one.test'])
        response = client.request('/account/mcp', fields={'_token': client.token, 'name': 'Bad',
                                  'tools[]': ['pcp_request_release']}, headers={'Accept': 'application/json'})
        self.assertEqual(response[0], 422)
        token = self.token(op, ['pcp_list_sites', 'pcp_get_site', 'pcp_list_servers'], ['one.test'])
        self.assertEqual(self.tools(token), {'pcp_list_sites', 'pcp_get_site'})
        self.assertEqual(self.call(token, 'pcp_list_sites')['total'], 1)
        self.assertEqual(self.call(token, 'pcp_get_site', domain='www.one.test')['primary'], 'one.test')
        self.denied(token, 'pcp_get_site', domain='other.test')
        self.denied(token, 'pcp_request_backup', domain='one.test')
        self.denied(token, 'pcp_list_sites', secret="unlogged-value")
        activity = op.request('/account/mcp/activity')[2]
        self.assertIn(b'pcp_get_site', activity)
        self.assertNotIn(b'unlogged-value', activity)
        self.assertNotIn(token.encode(), activity)
        self.assertNotIn(b'pcp_get_site', client.request('/account/mcp/activity')[2])
        self.assertEqual(client.request('/account/mcp/plans')[0], 403)
        self.assertEqual(op.post('/account/mcp/plans/1', _method='PUT', name='Starter', monthly_calls=4,
                                 max_tokens=1)[0], 200)
        self.assertEqual(self.rpc(token, 'tools/call', {'name': 'pcp_list_sites'})[0], 429)
        self.assertIn(b'Token limit reached', op.post('/account/mcp', name='More')[2])
        op.post('/account/mcp/plans/1', _method='PUT', name='Expired', expires_at='2001-01-01')
        self.assertEqual(self.rpc(token)[0], 401)

    def test_one_time_approval_and_stale_target(self):
        op = self.sign_in()
        client, _, _ = self.enroll_client(op, 'reviewer')
        (self.work / 'receipts').mkdir()
        domain = 'demo.test'
        receipt = self.work / 'receipts' / (domain + '.json')
        before, after = 'aa' * 32, 'bb' * 32
        state = dict(active=before, releases=[{'sha': before}, {'sha': after}], schedules=[{'name': 'digest'}])
        receipt.write_text(json.dumps(state))
        actions = ['pcp_request_' + x for x in ('release', 'backup', 'tls', 'dns', 'service', 'deploy', 'disable_job')]
        token = self.token(op, actions, [domain])
        self.assertEqual(self.tools(token), set(actions))
        self.denied(token, 'pcp_request_release', domain=domain, release='cc' * 32)
        self.denied(token, 'pcp_request_dns', domain=domain, address='127.0.0.1')
        self.denied(token, 'pcp_request_backup', domain=domain, command='anything')
        messages = []
        sock = socket.socket(socket.AF_UNIX)
        self.addCleanup(sock.close)
        sock.bind(str(self.work / 'ops.sock'))
        sock.listen(1)
        sock.settimeout(180)

        def serve():
            for _ in actions:
                with sock.accept()[0] as conn:
                    messages.append(json.loads(conn.makefile('rb').readline()))
                    conn.sendall(b'{"ok":true}\n')

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        params = [{'release': after}, {}, {}, {'address': '8.8.8.8'}, {}, {'release': 'cc' * 32}, {'job': 'digest'}]
        for idx, (tool, fields) in enumerate(zip(actions, params)):
            job = self.call(token, tool, domain=domain, **fields)
            self.assertEqual(job['state'], 'pending')
            self.assertEqual(len(messages), idx)
            path = '/account/mcp/approvals/' + job['requestId']
            if idx == 0:
                self.assertEqual(client.post(path, decision='approve', confirmation=domain)[0], 403)
                self.assertEqual(self.call(token, tool, domain=domain, **fields)['requestId'], job['requestId'])
                op.post(path, decision='approve', confirmation='other.test')
                self.assertFalse(messages)
            self.assertEqual(op.post(path, decision='approve', confirmation=domain)[0], 200)
            self.assertEqual(len(messages), idx + 1)
            if idx == 0:
                self.assertEqual(op.post(path, decision='approve', confirmation=domain)[0], 409)
        thread.join(timeout=2)
        self.assertEqual([m['action'] for m in messages],
                         ['activate', 'backup', 'renew-tls', 'dns-address', 'reload-service', 'deploy', 'disable-job'])
        self.assertTrue(all(m['domain'] == domain for m in messages))
        self.assertEqual(messages[0]['release'], after)
        self.assertEqual(messages[-2]['release'], 'cc' * 32)
        self.assertEqual(messages[-1]['name'], 'digest')
        sock.close()
        stale = self.call(token, 'pcp_request_backup', domain=domain)
        receipt.write_text(json.dumps({**state, 'active': after}))
        op.post('/account/mcp/approvals/' + stale['requestId'], decision='approve', confirmation=domain)
        revoked = self.call(token, 'pcp_request_service', domain=domain)
        with sqlite3.connect(self.db) as db:
            db.execute('DELETE FROM pcp_mcp_tokens')
        op.post('/account/mcp/approvals/' + revoked['requestId'], decision='approve', confirmation=domain)
        with sqlite3.connect(self.db) as db:
            self.assertEqual(dict(db.execute('SELECT state, count(*) FROM pcp_mcp_requests GROUP BY state')),
                             {'confirmed': 7, 'stale': 1, 'expired': 1})
