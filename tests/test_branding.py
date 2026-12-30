"""Exercise panel branding with the real Laravel routes, SQLite and guest session."""

import binascii
import re
import struct
import unittest
import zlib

if __package__:
    from . import test_dashboard as panel
else:
    import test_dashboard as panel


def png(width=32, height=32):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", binascii.crc32(tag + data))
    header = struct.pack(">2I5B", width, height, 8, 2, 0, 0, 0)
    rows = (b"\x00" + b"\xff\x50\x10" * width) * height
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


class BrandingTest(unittest.TestCase):
    setUp = panel.DashboardTest.setUp
    start_dashboard = panel.DashboardTest.start_dashboard
    sign_in = panel.DashboardTest.sign_in
    enroll_client = panel.DashboardTest.enroll_client

    def test_role_boundaries_identity_and_reset(self):
        guest = panel.Browser(self.base)
        self.assertIn(b"Sign in to PCP", guest.request("/login")[2])
        self.assertEqual(guest.request("/branding")[1], "/login")
        op = self.sign_in()
        self.assertIn(b"Sign-in preview", op.request("/branding")[2])
        self.assertEqual(op.request("/branding", fields={"name": "Test"})[0], 419)
        client, _, _ = self.enroll_client(op, "rose")
        self.assertEqual(client.request("/branding")[0], 403)
        self.assertEqual(client.post("/branding", name="Fake", accent="#ffffff")[0], 403)
        self.assertEqual(client.post("/branding", _method="DELETE", confirm="1")[0], 403)
        result = op.post("/branding", name="Pine & Leaf Hosting", short_name="Pine", organization="Leaf",
                         accent="#fff011", support_email="desk@example.org", welcome="Welcome to your workspace.")
        self.assertEqual(result[0], 200)
        self.assertIn(b"Branding updated", result[2])
        login = guest.request("/login")[2]
        self.assertIn(b"Sign in to Pine", login)
        self.assertIn(b"Welcome to your workspace.", login)
        self.assertIn(b"by <b>Leaf</b>", login)
        for page in [login, client.request("/")[2], client.request("/account/password")[2], op.request("/servers")[2]]:
            self.assertIn(b"Pine &amp; Leaf Hosting</title>", page)
            self.assertIn(b"mailto:desk@example.org", page)
            self.assertNotIn(b"Parallax", page)
            self.assertNotIn(b"PCP", page)
        self.assertNotIn(b"Branding", client.request("/")[2])
        prefix = re.search(rb"/brand/([a-f0-9-]+)/theme.css", login)[1].decode()
        url = "/brand/" + prefix + "/"
        self.assertIn(b">P</text>", guest.request(url + "logo")[2])
        self.assertIn(b"--brand-fg:#000", guest.request(url + "theme.css")[2])
        self.assertEqual(guest.request(url + "token")[0], 404)
        for fields in [{"name": "<b>Markup</b>", "accent": "#123456"},
                       {"name": "No", "accent": "#001122; color:red"},
                       {"name": "No", "accent": "#002233", "support_email": "https://example.org"}]:
            self.assertEqual(op.request("/branding", fields={"_token": op.token, **fields},
                                        headers={"Accept": "application/json"})[0], 422)
        op.post("/branding", _method="DELETE")
        self.assertIn(b"Sign in to Pine", guest.request("/login")[2])
        op.post("/branding", _method="DELETE", confirm="1")
        self.assertIn(b"Sign in to PCP", guest.request("/login")[2])
        self.assertEqual(guest.request(url + "logo")[0], 404)

    def test_raster_images_are_validated_reencoded_and_removable(self):
        op = self.sign_in()

        def upload(key, data):
            body = b""
            for field, value in [("_token", op.token), ("name", "Jet"), ("accent", "#001122")]:
                body += (f'--form-123\r\nContent-Disposition: form-data; name="{field}"\r\n\r\n{value}\r\n').encode()
            body += (f'--form-123\r\nContent-Disposition: form-data; name="{key}"; filename="img.png"\r\n'
                     'Content-Type: image/png\r\n\r\n').encode() + data + b"\r\n--form-123--\r\n"
            return op.request("/branding", data=body, headers={
                "Content-Type": "multipart/form-data; boundary=form-123", "Accept": "application/json"})

        self.assertEqual(upload("logo", b"<svg onload='alert(0)' />")[0], 422)
        self.assertEqual(upload("favicon", png(83, 16))[0], 422)
        self.assertEqual(upload("logo", png(1025, 16))[0], 422)
        self.assertEqual(upload("logo", png() + b"private-metadata")[0], 200)
        self.assertEqual(upload("favicon", png(16, 16))[0], 200)
        guest = panel.Browser(self.base)
        login = guest.request("/login")[2]
        path = re.search(rb"/brand/[a-f0-9-]+/", login)[0].decode()
        for asset in ["logo", "favicon"]:
            image = guest.request(path + asset)[2]
            self.assertTrue(image.startswith(b"\x89PNG"))
            self.assertNotIn(b"private-metadata", image)
        self.assertIn(b"--brand-fg:#fff", guest.request(path + "theme.css")[2])
        op.post("/branding", name="Jet", accent="#ff0077", remove_logo="1", remove_favicon="1")
        login = guest.request("/login")[2]
        self.assertNotIn(b"/favicon", login)
        self.assertIn(b">J</text>", guest.request(re.search(rb"/brand/[a-f0-9-]+/logo", login)[0].decode())[2])
