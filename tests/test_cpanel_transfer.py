import argparse
import gzip
import io
import json
from pathlib import Path
import re
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
import cpanel
from releases import wordpress_origin_pattern


class CpanelTransferTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.archive = self.work / "account.tar.gz"
        self.args = argparse.Namespace(domain="preview.example.test", source_domain=None, ssh=None,
                                       document_root="public_html", backup=self.archive, database=None,
                                       files_only=False, mysql_defaults=None, public_https=False, source_account=None, ssh_config=None)

    def write_backup(self, files):
        with tarfile.open(self.archive, "w:gz") as tar:
            for name, data in files.items():
                member = tarfile.TarInfo(name)
                member.size = len(data)
                tar.addfile(member, io.BytesIO(data))

    def make(self, output="package"):
        folder = self.work / output
        folder.mkdir()
        cpanel.make_package(self.args, folder)
        return folder, json.loads((folder / "manifest.json").read_text())

    def test_primary_site_from_wrapped_account_archive_without_a_plan_or_repository(self):
        self.write_backup({"account/cp/owner": b"DNS=source.example.test\n",
                           "account/homedir/public_html/index.html": b"Web content",
                           "account/homedir/mail/message": b"Private mail",
                           "account/mysql/other.sql": b"Other database"})
        folder, manifest = self.make()
        self.assertEqual(manifest["source"], "source.example.test")
        self.assertEqual(manifest["release"], cpanel.package.digest(folder / "code.tar"))
        with tarfile.open(folder / "code.tar") as tar:
            self.assertEqual(tar.getnames(), ["public_html", "public_html/index.html"])
            self.assertEqual(tar.extractfile("public_html/index.html").read(), b"Web content")
        self.assertEqual((folder / "database.sql").read_bytes(), b"")
        self.assertEqual(self.make("retry")[1], manifest)

    def test_backup_preserves_database_content_and_selects_only_the_requested_schema(self):
        original = b"INSERT INTO notes VALUES ('A string with a newline\nUSE `keep_this_text`;');\n"
        self.write_backup({"cp/owner": b"DNS=source.example.test\n",
                           "homedir/public_html/index.php": b"<?php echo 1;",
                           "mysql/account_site.sql": b"/*M!999999\\- enable the sandbox mode */\n-- Current Database\nCREATE DATABASE /*!32312 IF NOT EXISTS*/ `account_site` /*!40100 DEFAULT CHARACTER SET utf8mb4 */;\nUSE `account_site`;\n" + original,
                           "mysql/another.sql": b"unrelated"})
        self.args.database = "account_site"
        folder, _ = self.make()
        self.assertIn(original, (folder / "database.sql").read_bytes())
        self.assertNotIn(b"USE `account_site`", (folder / "database.sql").read_bytes())
        self.assertNotIn(b"sandbox mode", (folder / "database.sql").read_bytes())

    def test_mismatched_source_missing_database_and_partial_backup_fail(self):
        self.write_backup({"cp/owner": b"DNS=actual.example.test\n",
                           "homedir/public_html/index.php": b"<?php echo 1;"})
        self.args.source_domain = "other.example.test"
        with self.assertRaisesRegex(ValueError, "primary domain"):
            self.make("mismatch")
        self.args.source_domain = None
        self.args.database = "missing"
        with self.assertRaisesRegex(ValueError, "missing"):
            self.make("missing")
        self.archive.write_bytes(self.archive.read_bytes()[:-8])
        with self.assertRaises((EOFError, gzip.BadGzipFile, tarfile.ReadError)):
            self.make("incomplete")

    def test_static_live_source_needs_only_the_named_ssh_account_and_tar(self):
        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w") as tar:
            item = tarfile.TarInfo("./index.html")
            item.size = 4
            tar.addfile(item, io.BytesIO(b"live"))
        raw.seek(0)
        self.args.ssh = "owner@source.example.test"
        self.args.source_domain = "original.example.test"
        with patch.object(cpanel, "ssh_stream", return_value=raw) as runner:
            folder, manifest = self.make()
        runner.assert_called_once_with(self.args.ssh, "tar -C public_html -cf - .", None)
        self.assertEqual(manifest["source"], self.args.source_domain)
        with tarfile.open(folder / "code.tar") as tar:
            self.assertEqual(tar.extractfile("public_html/index.html").read(), b"live")

    def test_only_the_generated_easyapache_version_link_is_ignored(self):
        for target, accepted in (("ea-php73", True), ("../private", False)):
            link = tarfile.TarInfo("jetpack-temp/.ea-php-cli.cache")
            link.type, link.linkname = tarfile.SYMTYPE, target
            with self.subTest(target=target):
                if accepted:
                    cpanel.copy_member(None, link, self.work, Path(link.name))
                    self.assertFalse((self.work / link.name).exists())
                else:
                    with self.assertRaises(ValueError):
                        cpanel.copy_member(None, link, self.work, Path(link.name))

    def test_private_wordpress_galleries_resolve_only_the_source_sites_uploaded_images(self):
        source, dest = "https://old.example.org", "https://preview.example.test:8443"
        private = wordpress_origin_pattern({source}, True)
        public = wordpress_origin_pattern({source}, False)
        resource = "/wp-content/uploads/2020/image.jpg"
        image = "https://i1.wp.com/old.example.org" + resource
        self.assertEqual(re.sub(private, dest, image), dest + resource)
        self.assertEqual(re.sub(public, dest, image), image)
        escaped = image.replace("/", r"\/")
        self.assertEqual(json.loads('"' + re.sub(private, dest, escaped) + '"'), dest + resource)
        for other in (image.replace("old.example.org", "elsewhere.example.org"),
                      image.replace("/uploads/", "/themes/"), source + ".other.test/" ):
            self.assertEqual(re.sub(private, dest, other), other)

    def test_relay_receives_exactly_one_copy_of_each_package_file(self):
        self.write_backup({"cp/account": b"DNS=original.example.test\n", "homedir/public_html/index.html": b"website"})
        package, expected = self.make()
        for duplicate in (False, True):
            raw = io.BytesIO()
            with tarfile.open(fileobj=raw, mode="w") as tar:
                for name in ("manifest.json", *cpanel.package.FILES):
                    tar.add(package/name, arcname=name)
                if duplicate:
                    tar.add(package/"manifest.json", arcname="manifest.json")
            received = self.work / ("duplicate" if duplicate else "received")
            received.mkdir()
            raw.seek(0)
            if duplicate:
                with self.assertRaisesRegex(ValueError, "Invalid cPanel"):
                    cpanel.receive_package(raw, received)
            else:
                cpanel.receive_package(raw, received)
                self.assertEqual(json.loads((received/"manifest.json").read_text()), expected)
                for name, digest in expected["files"].items():
                    self.assertEqual(cpanel.package.digest(received/name), digest)

    def test_wordpress_settings_media_and_selected_dump_move_together(self):
        settings = b"""<?php
// This source file is parsed, never executed during capture.
define('DB_NAME', 'owner_blog');
define('DB_USER', 'source_user');
define('DB_PASSWORD', 'source-password');
define('DB_HOST', 'localhost');
define('SOME_PLUGIN_OPTION', 'keep this setting');
$table_prefix = 'blog_';
require_once ABSPATH . 'wp-settings.php';
"""
        self.write_backup({
            "cp/owner": b"DNS=blog.example.test\n",
            "homedir/public_html/index.php": b"<?php",
            "homedir/public_html/wp-settings.php": b"<?php",
            "homedir/public_html/wp-includes/version.php": b"<?php",
            "homedir/public_html/wp-config.php": settings,
            "homedir/public_html/wp-content/uploads/2026/photo.jpg": b"photo",
            "mysql/owner_blog.sql": b"-- database content\nSELECT 1;\n",
        })
        self.args.public_https = True
        folder, manifest = self.make()
        self.assertEqual(manifest["wordpressPrefix"], "blog_")
        self.assertTrue(manifest["publicHttps"])
        with tarfile.open(folder / "code.tar") as code:
            config = code.extractfile("public_html/wp-config.php").read()
            self.assertNotIn(b"source-password", config)
            self.assertIn(b"getenv('PCP_DB_SOCKET')", config)
            self.assertIn(b"keep this setting", config)
            self.assertNotIn("public_html/wp-content/uploads/2026/photo.jpg", code.getnames())
        with tarfile.open(folder / "uploads.tar") as media:
            self.assertEqual(media.extractfile("./2026/photo.jpg").read(), b"photo")
