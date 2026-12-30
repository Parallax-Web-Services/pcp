"""Exercise the operator dashboard, the private import pipe and Postfix parsing."""

import hmac
import json
import os
import re
import sqlite3
import subprocess
import time
import unittest
from html import unescape
from unittest.mock import patch

from host import hedwig

if __package__:
    from . import test_dashboard as panel
else:
    import test_dashboard as panel


class HedwigTest(unittest.TestCase):
    setUp = panel.DashboardTest.setUp
    start_dashboard = panel.DashboardTest.start_dashboard
    sign_in = panel.DashboardTest.sign_in

    def data(self):
        now = int(time.time())
        sample = {
            "version": 1, "host": os.getenv("PCP_HEDWIG_HOST", "alpha.parallaxws.com"),
            "checked": now, "relay": "running", "journal": True,
            "queue": {"messages": 12, "deferred": 1, "oldest_seconds": 80},
            "disk": {"free": 30, "total": 100, "spool": True}, "events": [],
        }
        for service, text in [
            ("cleanup", "message-id=<report-654@example.test>"),
            ("qmgr", "from=<daily@klaxon.test>, size=1470, nrcpt=1 (queue active)"),
            ("smtp", "to=<reader@example.net>, relay=mx.example.net[192.0.2.1]:25, delay=4.2, dsn=4.2.0, status=deferred (host said: 450 secret text)"),
            ("smtp", "to=<reader@example.net>, relay=mx.example.net[192.0.2.1]:25, delay=6, dsn=2.0.0, status=sent (250 accepted)"),
            ("qmgr", "removed"),
        ]:
            event = hedwig.event({
                "__REALTIME_TIMESTAMP": str((now - 10 + len(sample["events"])) * 1000000),
                "SYSLOG_IDENTIFIER": "postfix/" + service, "MESSAGE": "4Po4R99: " + text,
            })
            self.assertIsNotNone(event)
            sample["events"].append(event)
        return sample

    def ingest(self, data, ok=True):
        result = subprocess.run(
            ["php", "artisan", "pcp:hedwig-sync", "--stdin"], cwd=panel.ROOT, env=self.env,
            input=json.dumps(data).encode(), capture_output=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0 if ok else 1, result.stdout)
        self.assertNotIn(b"reader@", result.stdout + result.stderr)
        return result.stdout

    def test_signed_collector_is_sessionless_versioned_and_replay_safe(self):
        key = b"d" * 64
        key_file = self.work / "key"
        key_file.write_bytes(key)
        self.start_dashboard(dict(self.env, PCP_HEDWIG_KEY_FILE=str(key_file)))
        browser = panel.Browser(self.base)
        sample = self.data()

        def send(data, signing_key=key):
            raw = json.dumps(data).encode()
            return browser.request("/hedwig/collect", data=raw, headers={
                "Content-Type": "application/octet-stream",
                "X-Hedwig-Signature": hmac.digest(signing_key, raw, "sha256").hex(),
            })[0]

        self.assertEqual(send(sample, b"bad"), 403)
        self.assertEqual(send(dict(sample, checked=int(time.time()) - 600)), 422)
        self.assertEqual(send(sample), 204)
        self.assertEqual(send(sample), 204)
        self.assertEqual(len(browser.jar), 0)
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hedwig_events").fetchone()[0], 5)

    def test_domain_record_plans(self):
        subprocess.run(["php", "tests/hedwig_dns.php"], cwd=panel.ROOT, env=self.env,
                       check=True, capture_output=True, timeout=10)

    def test_add_sender_domains_and_check_selector_isolation(self):
        url = "/hedwig/domains"
        self.assertEqual(panel.Browser(self.base).request(url)[1], "/login")
        browser = self.sign_in()
        self.assertIn(b"klaxon.report", browser.request(url)[2])
        self.assertEqual(browser.request(url, fields={"domain": "bad.example"})[0], 419)
        for name in ("*.example.net", "https://example.com", "user@example.com", "10.0.0.1", "test", "bad..net"):
            self.assertIn(b"Enter a domain", browser.post(url, domain=name)[2])
        self.assertIn(b"valid DKIM selector", browser.post(url, domain="news.example.net", selector="a/b")[2])
        status, path, body = browser.post(url, domain="News.Example.NET.", selector="March")
        self.assertEqual((status, path), (200, url + "/2"))
        self.assertIn(b"march._domainkey.news.example.net", body)
        self.assertIn(b"3600 seconds", body)
        self.assertIn(b"Waiting for the public key", body)
        self.assertIn(b"already listed", browser.post(url, domain="news.example.net")[2])
        self.assertIn(b"other._domainkey.news.example.net", browser.post(path + "/selector", selector="other")[2])
        self.assertIn(b"DNS checks refreshed", browser.post(path + "/dns")[2])
        self.assertEqual(browser.request(url + "/9000")[0], 404)
        with sqlite3.connect(self.db) as db:
            rows = db.execute("SELECT domain,selector,key_id FROM hedwig_domains ORDER BY id").fetchall()
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0][1], "hedwig")
            self.assertNotEqual(rows[0][2], rows[1][2])
            self.assertEqual(rows[1][:2], ("news.example.net", "other"))
            db.execute("UPDATE pcp_operators SET is_staff = 0")
        self.assertEqual(browser.request(url)[0], 403)

    def test_only_public_keys_cross_the_signed_channel_and_keys_are_never_shared(self):
        key = b"3" * 64
        key_file = self.work / "key"
        key_file.write_bytes(key)
        self.start_dashboard(dict(self.env, PCP_HEDWIG_KEY_FILE=str(key_file)))
        browser = self.sign_in()

        def exchange(keys):
            raw = json.dumps(dict(self.data(), dkim=keys)).encode()
            return browser.request("/hedwig/collect", data=raw, headers={
                "Content-Type": "application/octet-stream",
                "X-Hedwig-Signature": hmac.digest(key, raw, "sha256").hex(),
            })[0]

        self.assertEqual(exchange({}), 204)
        with sqlite3.connect(self.db) as db:
            # A real sender can already have a different DKIM key in public DNS.
            # Exercise the panel's new-key instructions on an unpublished test name.
            db.execute("UPDATE hedwig_domains SET domain = 'sender.example.test' WHERE id = 1")
            ids = [r[0] for r in db.execute("SELECT id FROM hedwig_keys ORDER BY rowid")]
        self.assertEqual(len(ids), 4)
        (self.work / "requested").write_text(",".join(ids))
        public = hedwig.public_keys(self.work)
        self.assertEqual(public, hedwig.public_keys(self.work))
        self.assertEqual(len(set(public.values())), 4)
        self.assertEqual(exchange({ids[0]: "not-a-key"}), 422)
        self.assertEqual(exchange(public), 204)
        self.assertEqual(exchange({ids[0]: public[ids[1]]}), 204)
        body = browser.request("/hedwig/domains/1")[2]
        self.assertIn(public[ids[0]].encode(), body)
        added = browser.post("/hedwig/domains", domain="news.example.org")[2]
        self.assertNotIn(public[ids[0]].encode(), added)
        self.assertIn(b"v=DKIM1; k=rsa; p=", added)
        self.assertNotIn(b"PRIVATE KEY", self.db.read_bytes())
        self.assertNotIn(b"PRIVATE KEY", body)
        (self.work / "requested").write_text("../not-a-key")
        with self.assertRaises(ValueError):
            hedwig.public_keys(self.work)

    def test_role_csrf_and_host_boundary(self):
        browser = panel.Browser(self.base)
        for url in ("/hedwig", "/hedwig/events", "/hedwig/events.csv", "/hedwig/messages/4Po4R99"):
            self.assertEqual(browser.request(url, headers={"Accept": "application/json"})[0], 401)
        browser = self.sign_in()
        self.assertEqual(browser.request("/hedwig/dns", fields={})[0], 419)
        self.assertEqual(browser.request("/hedwig/search", fields={"query": "a"})[0], 419)
        self.assertEqual(browser.request("/hedwig/messages/4Po4R99")[0], 404)
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE pcp_operators SET is_staff = 0")
        self.assertEqual(browser.request("/hedwig/events")[0], 403)

    def test_idempotent_activity_filters_private_search_and_export(self):
        data = self.data()
        self.assertIn(b"5 new", self.ingest(data))
        self.assertIn(b"0 new", self.ingest(data))
        with sqlite3.connect(self.db) as db:
            stored = str(db.execute("SELECT * FROM hedwig_events").fetchall())
            for private in ("daily@", "reader@", "secret text"):
                self.assertNotIn(private, stored)
        browser = self.sign_in()
        body = browser.request("/hedwig/events?kind=deferred&period=1")[2].decode()
        self.assertIn("4Po4R99", body)
        self.assertIn("450 4.2.0", body)
        self.assertIn("…@example.net", unescape(body))
        self.assertNotIn("250 2.0.0", body)
        self.assertNotIn("reader@", body)
        for term in ("READER@example.net", "4Po4R99", "<report-654@example.test>", "klaxon.test"):
            status, path, page = browser.post("/hedwig/search", query=term)
            self.assertEqual((status, path), (200, "/hedwig/events"))
            self.assertIn(b"5 events", page)
            self.assertNotIn(b"reader@", page.lower())
            lookup = re.search(rb'lookup=([a-f0-9]{24})', page)[1].decode()
            exported = browser.request("/hedwig/events.csv?lookup=" + lookup + "&kind=sent")[2]
            self.assertIn(b"250,2.0.0", exported)
            self.assertNotIn(b"deferred", exported)
            self.assertNotIn(b"reader@", exported)
        self.assertIn(b"No matching", browser.post("/hedwig/search", query="other@example.net")[2])
        page = browser.request("/hedwig/messages/4Po4R99")[2]
        self.assertLess(page.index(b"Deferred"), page.index(b"Remote accepted"))
        self.assertIn(b"mx.example.net", page)
        self.assertNotIn(b"secret text", page)
        self.assertEqual(browser.request("/hedwig/events?kind=bogus")[0], 422)

    def test_malformed_or_wrong_host_cannot_overwrite_the_last_good_sample(self):
        data = self.data()
        self.ingest(data)
        self.ingest(dict(data, host="wrong.example"), False)
        self.ingest(dict(data, checked=data["checked"] + 600), False)
        self.ingest(dict(data, queue=dict(data["queue"], deferred=13)), False)
        broken = [dict(data["events"][0], queue="New000"), dict(data["events"][1], kind="wrong")]
        self.ingest(dict(data, events=broken), False)
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hedwig_events").fetchone()[0], 5)
            db.execute("UPDATE hedwig_status SET checked = checked - 360")
            db.execute("UPDATE hedwig_events SET at = 1000000")
        browser = self.sign_in()
        body = browser.request("/hedwig")[2]
        self.assertIn(b"Status out of date", body)
        self.assertNotIn(b"Relay running", body)
        self.assertNotIn(b"70%", body)
        self.ingest(dict(data, events=[]))
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hedwig_events").fetchone()[0], 0)

    def test_receipt_and_history_are_separate(self):
        data = self.data()
        browser = self.sign_in()
        self.assertIn(b"Awaiting first check", browser.request("/hedwig")[2])
        self.ingest(data)
        body = browser.request("/hedwig")[2]
        for label in (b"Relay running", b"70%", b"4Po4R99", b"hw-chart"):
            self.assertIn(label, body)
        self.ingest(dict(data, relay="absent", queue=None, journal=False, events=[]))
        body = browser.request("/hedwig")[2]
        self.assertIn(b"Relay not installed", body)
        self.assertIn(b"4Po4R99", body)


class PostfixTest(unittest.TestCase):
    def test_collector_without_system_bus_distinguishes_missing_and_unreadable_queues(self):
        with patch.object(hedwig.Path, "is_dir", return_value=False):
            with patch.object(hedwig.shutil, "which", return_value=None):
                self.assertEqual(hedwig.relay_state(None, None, hedwig.Path("/spool")), "absent")
            with patch.object(hedwig.shutil, "which", return_value="/usr/sbin/postqueue"):
                self.assertEqual(hedwig.relay_state(None, None, hedwig.Path("/spool")), "unknown")

    def test_busy_journal_retries_a_smaller_window_before_advancing(self):
        with patch.object(hedwig, "read", side_effect=[[b""] * 20001, [b"entry"]]) as run:
            self.assertEqual(hedwig.journal(100, 200), ([b"entry"], 150))
            self.assertIn("--since=@100", run.call_args.args)
            self.assertIn("--until=@150", run.call_args.args)

    def test_deferred_queue_omits_recipients(self):
        lines = [json.dumps(dict(queue_name="deferred", arrival_time=10, recipients=["secret"]))]
        self.assertEqual(hedwig.queue_status(lines, 20), {"messages": 1, "deferred": 1, "oldest_seconds": 10})
        self.assertIsNone(hedwig.queue_status(None, 20))

    def test_bounce_and_rejection_codes_without_raw_replies(self):
        def parse(service, message):
            return hedwig.event(dict(__REALTIME_TIMESTAMP="123456", SYSLOG_IDENTIFIER="postfix/"+service, MESSAGE=message))

        submitted = parse("submission/smtpd", "4PO345: client=example.test, sasl_username=secret")
        self.assertEqual(submitted["kind"], "submitted")
        self.assertNotIn("secret", str(submitted))
        bounce = parse("smtp", "4PO345: to=<a@b.test>, relay=none, delay=3, dsn=5.2.2, status=bounced (host said: 552 mailbox quota secret)")
        self.assertEqual((bounce["kind"], bounce["reason"], bounce["code"]), ("bounced", "quota", "552"))
        rejection = parse("smtpd", "NOQUEUE: reject: RCPT from mx: 554 5.7.1 secret from=<a@b.test> to=<c@d.test>")
        self.assertEqual((rejection["kind"], rejection["code"]), ("rejected", "554"))
        self.assertNotIn("secret", str([bounce, rejection]))
        self.assertIsNone(parse("smtp", "connection from example"))
