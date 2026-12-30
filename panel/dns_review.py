"""Compare public web DNS with a cPanel virtual host's configured origin addresses."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import lru_cache
from html.parser import HTMLParser
import http.client
import ipaddress
import json
import re
import socket
import ssl
import subprocess
from time import monotonic
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen


RESOLVERS = {"Google": "https://dns.google/resolve", "Cloudflare": "https://cloudflare-dns.com/dns-query"}
TYPES = {"A": 1, "AAAA": 28}
NS = 2
HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
CODES = {0: "NOERROR", 1: "FORMERR", 2: "SERVFAIL", 3: "NXDOMAIN", 4: "NOTIMP", 5: "REFUSED"}
LABELS = {"source": "Points to source", "other": "Other public IPs", "mixed": "Mixed routing",
          "missing": "No web address", "unknown": "Needs DNS review"}


def addresses(values):
    if not isinstance(values, list) or len(values) > 128 or any(not isinstance(v,str) for v in values):
        raise ValueError("Invalid IP address list.")
    return sorted({str(ipaddress.ip_address(value)) for value in values})


def dns_name(value):
    name = value.lower().removesuffix(".") if isinstance(value, str) else ""
    if not name or len(name) > 253 or not all(HOST_LABEL.fullmatch(label) for label in name.split(".")):
        raise ValueError("Invalid DNS name.")
    return name


def nameservers(values):
    if not isinstance(values, list) or len(values) > 64:
        raise ValueError("Invalid nameserver list.")
    return sorted({dns_name(value) for value in values})


def beneath(name, zone):
    return name == zone or name.endswith("." + zone)


def lookup(item):
    name, resolver, record = item
    url = RESOLVERS[resolver] + "?" + urlencode({"name": name + ".", "type": record})
    request = Request(url, headers={"Accept": "application/dns-json", "User-Agent": "Parachute-DNS/1"})
    try:
        with urlopen(request, timeout=5) as response:
            data = json.loads(response.read(65537))
        answers = data.get("Answer", [])
        code = CODES.get(data["Status"], "ERROR")
        current, targets, ttl = name, [], []
        # Follow only CNAMEs rooted at the queried hostname.
        for _ in range(16 if record in TYPES else 0):
            matches = [r for r in answers if r.get("type") == 5 and r["name"].lower().rstrip(".") == current]
            if not matches:
                break
            target = matches[0]["data"].lower().rstrip(".")
            if target == name or target in targets:
                raise ValueError("CNAME loop")
            targets.append(target)
            ttl.append(int(matches[0]["TTL"]))
            current = target
        number = NS if record == "NS" else TYPES[record]
        rr = [r for r in answers if r.get("type") == number and r["name"].lower().rstrip(".") == current]
        ttl.extend(int(r["TTL"]) for r in rr)
        values = [r["data"] for r in rr] if code == "NOERROR" else []
        result = {"code": code, "ttl": min(ttl) if ttl else None}
        if record == "NS":
            result["nameservers"] = nameservers(values)
        else:
            result.update(addresses=addresses(values), cnames=targets)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        result = {"code": "UNAVAILABLE", "ttl": None}
        result.update({"nameservers": []} if record == "NS" else {"addresses": [], "cnames": []})
    return item, result


def dig(name, kind, server=None):
    """Read only answer and authority records. Direct queries use a fixed public IP."""
    command = ["dig", "-r", "+time=1", "+tries=1", "+noall", "+comments", "+answer", "+authority"]
    if server is not None:
        address = ipaddress.ip_address(server)
        if not address.is_global or address.is_multicast:
            return []
        command.extend(["@" + str(address), "+norecurse"])
    try:
        reply = subprocess.run([*command, "-q", dns_name(name) + ".", "-t", kind],
                               capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.TimeoutExpired, UnicodeError):
        return []
    if reply.returncode or not re.search(r"^;; ->>HEADER<<- .*status: NOERROR,", reply.stdout, re.M):
        return []
    section, records = None, []
    for line in reply.stdout.splitlines():
        if line.startswith(";; "):
            section = {";; ANSWER SECTION:": "answer", ";; AUTHORITY SECTION:": "authority"}.get(line)
        elif section:
            fields = line.split()
            if len(fields) == 5 and fields[2:4] == ["IN", kind]:
                try:
                    value = dns_name(fields[4]) if kind == "NS" else str(ipaddress.ip_address(fields[4]))
                    records.append((section, dns_name(fields[0]), value))
                except ValueError:
                    continue
    return records


def parent_delegation(name, resolve):
    """Keep the last referral even when the child nameservers fail to answer."""
    zone = name.rsplit(".", 1)[-1]
    servers = resolve(zone, "NS")
    last = None
    deadline = monotonic() + 8
    for _ in range(8):
        if zone == name or not servers or monotonic() >= deadline:
            break
        referrals = {}
        for server in servers[:3]:
            if monotonic() >= deadline:
                break
            ips = resolve(server, "A") or resolve(server, "AAAA")
            for ip in ips[:2]:
                for section, owner, target in dig(name, "NS", ip):
                    if section == "authority" and owner != zone and beneath(owner, zone) and beneath(name, owner):
                        referrals.setdefault(owner, set()).add(target)
                if referrals:
                    break
            if referrals:
                break
        if not referrals:
            break
        child = max(referrals, key=len)
        servers = sorted(referrals[child])
        last = {"zone": child, "parent": zone, "nameservers": servers}
        zone = child
    return last


def summarize(responses, origin):
    expected = {a for a in addresses(origin) if ipaddress.ip_address(a).is_global}
    found, states = set(), set()
    for resolver in RESOLVERS:
        records = responses.get(resolver, {})
        answers = set()
        codes = []
        for kind in TYPES:
            record = records.get(kind, {})
            codes.append(record.get("code"))
            answers.update(addresses(record.get("addresses", [])))
        found.update(answers)
        if any(code not in ("NOERROR", "NXDOMAIN") for code in codes) or not expected:
            states.add("unknown")
        elif not answers:
            states.add("missing")
        elif "NXDOMAIN" in codes:
            states.add("unknown")
        elif answers <= expected:
            states.add("source")
        elif answers & expected:
            states.add("mixed")
        else:
            states.add("other")
    if "unknown" in states:
        status = "unknown"
    elif len(states) == 1:
        status = states.pop()
    else:
        status = "mixed"
    return {"status": status, "addresses": sorted(found), "responses": responses}


def web_resolution(name):
    """Check public A and AAAA records without a migration origin or a delegation walk."""
    name = dns_name(name)
    responses = {provider: {} for provider in RESOLVERS}
    with ThreadPoolExecutor(max_workers=4) as pool:
        queries = [(name, provider, kind) for provider in RESOLVERS for kind in TYPES]
        for (_, provider, kind), result in pool.map(lookup, queries):
            responses[provider][kind] = result

    records = [record for answers in responses.values() for record in answers.values()]
    codes = {r["code"] for r in records}
    ips = sorted({ip for r in records for ip in r["addresses"]})
    if ips:
        complete = codes == {"NOERROR"} and all(
            any(record["addresses"] for record in answers.values()) for answers in responses.values()
        )
        state = "resolved" if complete else "partial"
    elif codes == {"NOERROR"}:
        state = "empty"
    elif codes == {"NXDOMAIN"}:
        state = "missing"
    elif codes == {"SERVFAIL"}:
        state = "servfail"
    else:
        state = "unknown"
    return {"state": state, "addresses": ips, "responses": responses,
            "checkedAt": datetime.now(timezone.utc).isoformat(timespec="seconds")}


class SiteConnection(http.client.HTTPSConnection):
    """Keep the site's Host header and certificate name while connecting to the approved IP."""

    def __init__(self, name, address):
        super().__init__(name, 443, timeout=3, context=ssl.create_default_context())
        self.address = address

    def connect(self):
        with socket.create_connection((self.address, 443), timeout=self.timeout) as sock:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


class PageTitle(HTMLParser):
    def __init__(self):
        super().__init__()
        self.inside = False
        self.title = None
        self.text = []

    def handle_starttag(self, tag, attrs):
        if tag == "title" and self.title is None:
            self.inside = True

    def handle_data(self, data):
        if self.inside:
            self.text.append(data)

    def handle_endtag(self, tag):
        if tag == "title" and self.inside:
            self.inside = False
            self.title = " ".join("".join(self.text).split())[:201]


def https_check(name, address, read_title=False):
    # Never follow Location. Even a public hostname can redirect to a private service.
    ip = ipaddress.ip_address(address)
    if not ip.is_global or ip.is_multicast or ip.is_reserved or "%" in address:
        return {"address": address, "error": "blocked"}
    conn = SiteConnection(name, address)
    try:
        conn.request("GET" if read_title else "HEAD", "/", headers={"User-Agent": "PCP-Destination/1", "Connection": "close"})
        # The response may close the connection. Inspect the verified certificate first.
        certificate = conn.sock.getpeercert() if conn.sock else None
        reply = conn.getresponse()
        result = {"address": address, "code": reply.status}
        if isinstance(certificate, dict) and certificate.get("notAfter"):
            expires = ssl.cert_time_to_seconds(certificate["notAfter"])
            result["certificateExpiresAt"] = datetime.fromtimestamp(expires, timezone.utc).isoformat(timespec="seconds")
        if read_title and reply.status == 200 and reply.headers.get_content_type() == "text/html":
            parser = PageTitle()
            parser.feed(reply.read(65536).decode("utf-8", "replace"))
            result["title"] = parser.title
        if reply.status in (301, 302, 303, 307, 308):
            location = reply.getheader("Location", "")
            if not location or len(location) > 1024 or not re.fullmatch(r"[!-~]+", location) or "\\" in location:
                return {**result, "error": "location"}
            url = urlsplit(urljoin("https://" + name + "/", location))
            if url.scheme not in ("http", "https") or not url.hostname or url.username is not None:
                return {**result, "error": "location"}
            # Drop query strings and fragments, which can contain login tokens.
            result["location"] = url._replace(netloc=url.netloc.lower(), path=url.path or "/",
                                              query="", fragment="").geturl()
            if url.query or url.fragment:
                result["redacted"] = True
        return result
    except ssl.SSLError:
        return {"address": address, "error": "tls"}
    except (OSError, ValueError, AssertionError, http.client.HTTPException):
        return {"address": address, "error": "connection"}
    finally:
        conn.close()


def destination(name, result, nodes, target):
    node, redirect, title = target["node"], target["redirect"], target.get("title")
    expected = set(addresses((nodes or {}).get(node, [])))
    found = set(result["addresses"])
    matches = {host: sorted(found.intersection(ips)) for host, ips in (nodes or {}).items() if found.intersection(ips)}
    shared = any(sum(ip in ips for ips in matches.values()) > 1 for ip in found)
    check = {**target, "expected": sorted(expected), "matches": matches, "https": [],
             "shared": shared, "confidence": "unknown"}
    if result["state"] != "resolved":
        return {**check, "status": result["state"]}
    if nodes is None:
        return {**check, "status": "unavailable"}
    if not expected:
        return {**check, "status": "unconfigured"}
    if not found <= expected:
        # Include both record families and every answer from both resolvers.
        if found & expected or (matches and not any(set(ips) == found for ips in matches.values())):
            return {**check, "status": "mixed"}
        return {**check, "status": "peer" if matches else "elsewhere"}

    # An operator has explicitly approved every IP before the first HTTPS connection.
    if len(found) > 8:
        return {**check, "status": "unverified"}
    with ThreadPoolExecutor(max_workers=8) as pool:
        probes = list(pool.map(lambda address: https_check(name, address, not redirect), sorted(found)))
    check["https"] = probes
    if any(p.get("error") or not (200 <= p["code"] < 300 or p.get("location")) for p in probes):
        status = "https_error"
    elif redirect:
        status = "redirect" if all(p.get("location") == redirect and not p.get("redacted")
                                   for p in probes) else "redirect_mismatch"
    elif title:
        status = "site_match" if all(p.get("title") == " ".join(title.split()) for p in probes) else "wrong_site"
    elif len(matches) > 1:
        status = "shared"
    elif any(p.get("location") for p in probes):
        status = "redirect_seen"
    else:
        status = "match"
    # Title and redirect checks attest only to the response for this exact name.
    # An IP, certificate or matching page cannot establish a machine's identity.
    confidence = {"site_match": "title_match", "redirect": "redirect_match",
                  "match": "address_only", "shared": "shared_address"}.get(status, "unknown")
    return {**check, "status": status, "confidence": confidence}


def check_site(request):
    if isinstance(request, str):
        return web_resolution(request)
    name = dns_name(request["name"])
    result = web_resolution(name)
    result["destination"] = destination(name, result, request["nodes"], request["target"])
    return result


def audit(sites):
    names = sorted({name for row in sites for name in [row["domain"], *row.get("aliases", [])] if not name.startswith("*.")})
    observed = {}
    @lru_cache(maxsize=1024)
    def resolve(name, kind):
        return sorted({target for section, owner, target in dig(name, kind) if section == "answer" and owner == name})

    with ThreadPoolExecutor(max_workers=10) as pool:
        def collect(queries):
            for (name, resolver, kind), result in pool.map(lookup, queries):
                observed.setdefault(name, {}).setdefault(resolver, {})[kind] = result

        collect((name, resolver, kind) for name in names for resolver in RESOLVERS for kind in TYPES)
        collect((name, resolver, "NS") for name in names for resolver in RESOLVERS
                if not observed[name][resolver]["A"]["addresses"])
        unresolved = []
        for name in names:
            ns = [records["NS"] for records in observed[name].values() if "NS" in records]
            if ns and not any(r["nameservers"] for r in ns) and not all(r["code"] == "NXDOMAIN" for r in ns):
                unresolved.append(name)
        delegations = dict(zip(unresolved, pool.map(lambda name: parent_delegation(name, resolve), unresolved)))
    when = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return {row["domain"]: {"checkedAt": when, "names": {
        name: {**summarize(observed.get(name, {}), row["sourceAddresses"]),
               **({"delegation": delegations[name]} if delegations.get(name) else {})}
        for name in [row["domain"], *row.get("aliases", [])]
    }} for row in sites}


if __name__ == "__main__":
    import sys
    try:
        if sys.argv[1:] == ["--web"]:
            print(json.dumps(check_site(json.load(sys.stdin))))
        else:
            print(json.dumps(audit(json.load(sys.stdin))))
    except (ValueError, TypeError, KeyError) as error:
        sys.exit(str(error))
