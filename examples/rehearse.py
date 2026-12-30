#!/usr/bin/env python3
"""Run the private invoice migration on an installed PCP guest. Uses synthetic data."""

import argparse
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import time
from urllib.parse import urlencode, urlparse
from urllib.request import build_opener, HTTPCookieProcessor, Request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from panel.parachute import normalize

HOST = Path("/var/lib/parallax-cp-host")
BASE = "http://127.0.0.1:8740"
CLI = "/usr/local/sbin/parallax-cp"


def cmd(*args, data=None, cwd=None):
    return subprocess.run(
        [str(a) for a in args],
        cwd=cwd,
        input=data,
        text=True,
        stdout=subprocess.PIPE,
        check=True,
    ).stdout.strip()


class Operator:
    def __init__(self):
        self.cookies = CookieJar()
        self.client = build_opener(HTTPCookieProcessor(self.cookies))
        self.get("/login/")
        secret = Path("/etc/parallax-cp/operator-password").read_text().strip()
        landed = self.post("/login", {"username": "operator", "password": secret})
        if landed != "/" or not any(c.name == "pcp_session" for c in self.cookies):
            raise RuntimeError("Operator login failed.")

    def get(self, path):
        with self.client.open(BASE + path, timeout=15) as r:
            return self.read_page(r)

    def read_page(self, response):
        body = response.read()
        match = re.search(rb'<meta name="csrf-token" content="([^"]+)"', body)
        if match:
            self.csrf = match.group(1).decode("ascii")
        return body

    def post(self, path, fields):
        fields = {**fields, "_token": self.csrf}
        q = Request(
            BASE + path, data=urlencode(fields).encode(), headers={"Origin": BASE}
        )
        with self.client.open(q, timeout=95) as r:
            self.read_page(r)
            return urlparse(r.geturl()).path

    def preview(self, document):
        boundary = "pcp" + secrets.token_hex(16)
        body = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="kind"\r\n\r\nparachute\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="inventory"; filename="plan.json"\r\nContent-Type: application/json\r\n\r\n'
        ).encode()
        body += json.dumps(document).encode() + f"\r\n--{boundary}--\r\n".encode()
        req = Request(
            BASE + "/imports/",
            data=body,
            headers={
                "Origin": BASE,
                "X-CSRF-TOKEN": self.csrf,
                "Content-Type": "multipart/form-data; boundary=" + boundary,
            },
        )
        with self.client.open(req, timeout=30) as response:
            self.read_page(response)
            path = urlparse(response.geturl()).path.rstrip("/") + "/"
        if not re.fullmatch(r"/imports/[0-9a-f-]{36}/", path):
            raise RuntimeError("Did not receive a Parachute review page.")
        return path


def build_fixture(work):
    info = work / "releases.json"
    if info.exists():
        return json.loads(info.read_text())
    repo = work / "source-releases"
    if not repo.exists():
        shutil.copytree(Path(__file__).with_name("invoice"), repo)
    cmd("git", "init", "-q", cwd=repo)
    commits = []
    for tag in ("v1", "v2"):
        (repo / "VERSION").write_text(tag + "\n")
        cmd("git", "add", "--all", cwd=repo)
        cmd(
            "git",
            "-c",
            "user.name=PCP fixture",
            "-c",
            "user.email=fixture@example.test",
            "commit",
            "-qm",
            tag,
            cwd=repo,
        )
        commits.append(cmd("git", "rev-parse", "HEAD", cwd=repo))
    cmd("git", "bundle", "create", work / "rehearsal.bundle", "--all", cwd=repo)
    info.write_text(json.dumps(commits))
    return commits


def app(domain, jar, form=None):
    flags = [
        "curl",
        "-sS",
        "--max-time",
        "15",
        "--noproxy",
        "*",
        "--resolve",
        f"{domain}:8443:127.0.0.1",
        "--cacert",
        HOST / "preview-ca.crt",
        "-c",
        jar,
        "-b",
        jar,
        "-H",
        "Accept: application/json",
        "-w",
        "\n%{http_code}",
    ]
    if form:
        flags += ["--data-binary", "@-"]
    output = cmd(
        *flags, f"https://{domain}:8443/", data=urlencode(form) if form else None
    )
    raw, code = output.rsplit("\n", 1)
    return int(code), json.loads(raw)


def serial(domain):
    context = ssl.create_default_context(cafile=str(HOST / "preview-ca.crt"))
    with socket.create_connection(("127.0.0.1", 8443), timeout=6) as peer:
        with context.wrap_socket(peer, server_hostname=domain) as tls:
            return tls.getpeercert()["serialNumber"]


def sign_in(domain, jar, password):
    jar.unlink(missing_ok=True)
    code, body = app(domain, jar)
    assert code == 401 and not body["authenticated"]
    code, body = app(
        domain,
        jar,
        {
            "action": "login",
            "email": "pilot@example.test",
            "password": password,
            "csrf": body["csrf"],
        },
    )
    assert code == 200 and body["authenticated"]
    return body


def record(domain):
    return json.loads((HOST / "status" / (domain + ".json")).read_text())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", default="invoice.pcp.test")
    parser.add_argument("--copy", default="restored-invoice.pcp.test")
    args = parser.parse_args()
    site, copy = args.site, args.copy
    imported = "migrated-" + site
    if (
        os.geteuid() != 0
        or len({site, copy, imported}) != 3
        or not all(
            re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)*\.test", d)
            for d in (site, copy, imported)
        )
    ):
        parser.error("Run as root with two distinct fixture hostnames ending in .test.")
    os.umask(0o077)
    work = HOST / "rehearsals" / site
    if not work.exists() and any(
        (HOST / "sites" / d).exists() for d in (site, copy, imported)
    ):
        raise RuntimeError("A fixture domain is already in use.")
    work.mkdir(parents=True, mode=0o700, exist_ok=True)
    marker = work / "destination"
    if marker.exists() and marker.read_text() != copy:
        raise RuntimeError("Restore target differs from the saved run.")
    marker.write_text(copy)
    pw_file = work / "fixture-password"
    if not pw_file.exists():
        pw_file.write_text(secrets.token_urlsafe(24))
    password = pw_file.read_text()
    v1, v2 = build_fixture(work)
    panel = Operator()
    doc, _ = normalize((site + "\n").encode(), "cpanel-domains")
    review = panel.preview(doc)
    panel.post(review + "apply/", {})
    if not (HOST / "status" / (site + ".json")).exists():
        panel.post(
            f"/sites/{site}/action/", {"operation": "prepare", "webroot": "public"}
        )
    user = record(site)["user"]
    hashed = cmd(
        "php",
        "-r",
        "echo password_hash(trim(fgets(STDIN)),PASSWORD_DEFAULT);",
        data=password + "\n",
    )
    assert re.fullmatch(r"[a-zA-Z0-9$./]+", hashed)
    sql = f"""CREATE TABLE IF NOT EXISTS accounts (id INT PRIMARY KEY, email VARCHAR(160) UNIQUE NOT NULL, password_hash VARCHAR(255) NOT NULL);
CREATE TABLE IF NOT EXISTS invoices (account_id INT NOT NULL, reference VARCHAR(32) NOT NULL, PRIMARY KEY(account_id,reference), FOREIGN KEY(account_id) REFERENCES accounts(id));
INSERT IGNORE INTO accounts VALUES (1,'pilot@example.test','{hashed}');
INSERT IGNORE INTO invoices VALUES (1,'DEMO-1042');"""
    cmd(
        "runuser",
        "-u",
        user,
        "--",
        "mysql",
        "--protocol=socket",
        "--user=" + user,
        user,
        data=sql,
    )
    upload = Path("/srv/parallax-cp") / site / "shared/uploads/receipt.txt"
    cmd(
        "runuser",
        "-u",
        user,
        "--",
        "tee",
        upload,
        data="Invoice attachment DEMO-1042\n",
    )
    cmd(CLI, "deploy", site, work / "rehearsal.bundle", v1)
    jar = work / "cookies"
    view = sign_in(site, jar, password)
    assert view["release"] == "v1" and "DEMO-1042" in view["invoices"]
    if "DEMO-1043" not in view["invoices"]:
        code, view = app(
            site,
            jar,
            {"csrf": view["csrf"], "action": "create", "reference": "DEMO-1043"},
        )
        assert code == 200
    cmd(CLI, "deploy", site, work / "rehearsal.bundle", v2)
    assert app(site, jar)[1]["release"] == "v2"
    panel.post(f"/sites/{site}/action/", {"operation": "activate", "release": v1})
    code, view = app(site, jar)
    assert (
        code == 200
        and view["release"] == "v1"
        and view["invoices"] == ["DEMO-1042", "DEMO-1043"]
    )
    job_name = "invoice-heartbeat"
    unit = f"parallax-job-{user}-{job_name}"
    panel.post(
        f"/sites/{site}/action/",
        {
            "operation": "schedule",
            "name": job_name,
            "script": "jobs/heartbeat.php",
            "frequency": "hourly",
        },
    )
    assert cmd("systemctl", "is-active", unit + ".timer") == "active"
    assert cmd("systemctl", "is-enabled", unit + ".timer") == "enabled"
    cmd("systemctl", "start", unit + ".service")
    assert (upload.parent / "job-run.txt").read_text().strip() == user + "@localhost"
    old = serial(site)
    cmd(CLI, "renew-preview", site)
    for _ in range(40):
        new = serial(site)
        if new != old:
            break
        time.sleep(0.25)
    assert new != old
    ref = work / "backup"
    if not ref.exists():
        ref.write_text(json.loads(cmd(CLI, "backup", site))["backup"])
    snapshot = ref.read_text()
    cmd(CLI, "restore-copy", site, snapshot, copy)
    restored = sign_in(copy, work / "restored-cookies", password)
    assert restored["release"] == "v1" and restored["invoices"] == view["invoices"]
    assert (
        upload.read_bytes()
        == (Path("/srv/parallax-cp") / copy / "shared/uploads/receipt.txt").read_bytes()
    )
    assert record(copy)["user"] != user
    assert (
        record(copy)["restored_schedules"][0]["name"] == job_name
        and not record(copy)["schedules"]
    )
    legacy = "billing.legacy.test"
    portable, _ = normalize((legacy + "\n").encode(), "plesk")
    plan = work / "plesk-plan.json"
    plan.write_text(json.dumps(portable))
    package = work / "parachute-site"
    if not package.exists():
        packer = Path(__file__).resolve().parents[1] / "tools/parachute-pack.py"
        cmd(
            sys.executable,
            packer,
            "--plan",
            plan,
            "--site",
            legacy,
            "--repository",
            work / "source-releases",
            "--ref",
            v1,
            "--uploads",
            upload.parent,
            "--database",
            HOST / "backups" / site / snapshot / "database.sql",
            "--output",
            package,
        )
    cmd(CLI, "import-site", package, imported)
    migrated = sign_in(imported, work / "migrated-cookies", password)
    assert migrated["release"] == "v1" and migrated["invoices"] == view["invoices"]
    assert (
        Path("/srv/parallax-cp") / imported / "shared/uploads/receipt.txt"
    ).read_bytes() == upload.read_bytes()
    assert record(imported)["migration"] == {"source": legacy, "platform": "Plesk"}
    assert len({record(imported)["user"], record(copy)["user"], user}) == 3
    report = {
        "site": site,
        "restoredSite": copy,
        "sourceReview": review,
        "installedCommits": [v1, v2],
        "activeCommit": record(site)["active"],
        "authenticatedInvoices": view["invoices"],
        "sessionSurvivedRollback": True,
        "backup": snapshot,
        "restoredDatabaseAndUpload": True,
        "separateSiteIdentities": True,
        "siteJobRanAsDatabaseUser": True,
        "restoredJobsRequireActivation": True,
        "portablePackageImport": {
            "source": "Plesk fixture export",
            "destination": imported,
            "loginAndDataVerified": True,
        },
        "privateTlsSerialBefore": old,
        "privateTlsSerialAfter": new,
    }
    (work / "result.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
