"""Verify MCP access across archive, restore, deletion and explicit reuse of a site name."""

import json
import sqlite3
import unittest

if __package__:
    from . import test_mcp_oauth, test_mcp_trust
else:
    import test_mcp_oauth
    import test_mcp_trust


class McpArchiveTests(unittest.TestCase):
    def test_archive_invalidates_pending_requests_even_after_restore(self):
        panel = test_mcp_trust.TrustTests()
        self.addCleanup(panel.doCleanups)
        panel.setUp()
        op = panel.sign_in()
        domain, alias, other = 'one.test', 'alias.test', 'two.test'
        op.post('/sites', domain=domain, aliases=alias)
        op.post('/sites', domain=other)
        receipts = panel.work / 'receipts'
        receipts.mkdir()
        for host in [domain, other]:
            (receipts / (host + '.json')).write_text(json.dumps({'active': 'aa' * 32, 'releases': []}))
        token = panel.token(op, ['pcp_request_backup', 'pcp_list_sites'], [domain, other])
        pending = panel.call(token, 'pcp_request_backup', domain=alias)['requestId']
        unrelated = panel.call(token, 'pcp_request_backup', domain=other)['requestId']
        rejected = panel.call(token, 'pcp_request_backup', domain=domain)['requestId']
        self.assertEqual(op.post('/account/mcp/approvals/' + rejected, decision='reject')[0], 200)

        path = '/sites/' + domain
        self.assertEqual(op.post(path + '/archive')[1], '/')
        with sqlite3.connect(panel.db) as db:
            archive = db.execute('SELECT id FROM site_archives WHERE domain=?', (domain,)).fetchone()[0]
            self.assertEqual(dict(db.execute('SELECT id, state FROM pcp_mcp_requests')),
                             {pending: 'stale', unrelated: 'pending', rejected: 'rejected'})
        self.assertEqual(panel.call(token, 'pcp_list_sites')['total'], 1)
        self.assertEqual(op.post(path + '/restore/' + str(archive))[1], path)
        self.assertEqual(panel.call(token, 'pcp_list_sites')['total'], 2)
        self.assertEqual(op.post('/account/mcp/approvals/' + pending, decision='approve', confirmation=alias)[0], 409)
        self.assertNotEqual(panel.call(token, 'pcp_request_backup', domain=alias)['requestId'], pending)

    def test_deletion_removes_only_matching_site_grants_and_unredeemed_codes(self):
        panel = test_mcp_oauth.McpOAuthTests()
        self.addCleanup(panel.doCleanups)
        panel.setUp()
        op = panel.sign_in()
        domain, other = 'one.test', 'two.test'
        path = '/sites/' + domain
        op.post('/sites', domain=domain)
        op.post('/sites', domain=other)
        tools = {'tools[]': ['pcp_list_sites']}
        op.post('/account/mcp', name='Selected', **tools, **{'sites[]': [domain, other]})
        op.post('/account/mcp', name='Account', **tools)
        client = panel.register()

        def consent(sites):
            nonce, _ = panel.prompt(op, client)
            return panel.decide(op, nonce, **tools, **{'sites[]': sites})

        access = panel.exchange(client, consent([domain]))
        consent([other])
        outstanding = consent([domain, other])
        self.assertEqual(op.post(path + '/archive')[1], '/')
        with sqlite3.connect(panel.db) as db:
            archive = db.execute('SELECT id FROM site_archives WHERE domain=?', (domain,)).fetchone()[0]
            self.assertEqual(db.execute('SELECT count(*) FROM pcp_mcp_oauth_codes').fetchone()[0], 3)
        result = op.post(path + '/archive/' + str(archive), _method='DELETE', confirmation=domain)
        self.assertEqual(result[1], '/sites/archived')
        self.assertEqual(op.post('/sites', domain=domain)[1], path)
        self.assertEqual(panel.exchange(client, outstanding, 400), 'invalid_grant')
        with sqlite3.connect(panel.db) as db:
            grants = dict(db.execute('SELECT name, sites FROM pcp_mcp_tokens'))
            self.assertEqual(json.loads(grants['Selected']), [other])
            self.assertIsNone(grants['Account'])
            self.assertEqual(json.loads(grants['OAuth · Desktop assistant']), [])
            rows = db.execute('SELECT sites, redeemed_at IS NOT NULL FROM pcp_mcp_oauth_codes')
            self.assertCountEqual([(json.loads(sites), used) for sites, used in rows], [([domain], 1), ([other], 0)])

        message = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'pcp_list_sites'}}
        status, _, body = panel.machine.request('/mcp', data=json.dumps(message).encode(),
            headers={'Authorization': 'Bearer ' + access, 'Content-Type': 'application/json',
                     'Accept': 'application/json, text/event-stream'})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(json.loads(body)['result']['content'][0]['text'])['total'], 0)
