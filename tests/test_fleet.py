"""Check fleet evidence and destination behavior without contacting any servers."""

from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from panel import dns_review as dns


class FleetEvidenceTests(unittest.TestCase):
    def test_private_snapshot_and_host_inventory(self):
        output = subprocess.check_output(["php", "tests/test_fleet.php"], cwd=Path(__file__).resolve().parents[1])
        self.assertIn(b"Fleet and exact destination checks passed.", output)

    @patch.object(dns, "SiteConnection")
    def test_exact_alias_title_and_expiry_on_shared_and_unique_addresses(self, connection):
        client = connection.return_value
        client.sock.getpeercert.return_value = {"notAfter": "Dec 30 11:00:00 2027 GMT"}
        reply = client.getresponse.return_value
        reply.status = 200
        reply.headers.get_content_type.return_value = "text/html"
        reply.read.return_value = b"<title> Expected &amp; Co </title>"
        name = "alias.example.org"
        ip = "8.8.8.8"
        nodes = {"peer.example.org": [ip], "local.example.org": [ip]}
        target = {"node": "peer.example.org", "redirect": None, "title": None}

        def check():
            return dns.destination(name, {"addresses": [ip], "state": "resolved"}, nodes, target)

        result = check()
        connection.assert_called_once_with(name, ip)
        reply.read.assert_called_once_with(65536)
        self.assertTrue(result["shared"])
        self.assertEqual(result["matches"], nodes)
        self.assertEqual(result["confidence"], "shared_address")
        self.assertEqual(result["https"][0]["title"], "Expected & Co")
        self.assertEqual(result["https"][0]["certificateExpiresAt"], "2027-12-30T11:00:00+00:00")
        target["title"] = "Expected & Co"
        self.assertEqual(check()["confidence"], "title_match")
        target["title"] = "Wrong site"
        self.assertEqual(check()["confidence"], "unknown")
        target["title"] = None
        del nodes["local.example.org"]
        self.assertEqual(check()["confidence"], "address_only")
        target["redirect"] = "https://example.org/"
        reply.status = 301
        reply.getheader.return_value = target["redirect"]
        self.assertEqual(check()["confidence"], "redirect_match")
        self.assertEqual(client.request.call_args.args[0], "HEAD")
