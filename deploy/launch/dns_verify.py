"""Prove ownership and check the public route of every name before issuing TLS."""

from concurrent.futures import ThreadPoolExecutor
import ipaddress
import re
import subprocess


RESOLVERS = ("1.1.1.1", "8.8.8.8")
CHALLENGE = "_pcp-verify."
HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?")
PRIVATE_SUFFIXES = (".test", ".invalid", ".example", ".localhost", ".local", ".internal", ".onion", ".lan", ".home.arpa")


def _name(value):
    return (isinstance(value, str) and len(value) <= 253 and HOST.fullmatch(value)
            and not value.endswith(PRIVATE_SUFFIXES))


def _ip(value):
    if not isinstance(value, str) or "%" in value:
        raise ValueError
    ip = ipaddress.ip_address(value)
    if (not ip.is_global or ip.is_multicast or ip.is_reserved
            or (ip.version == 6 and (ip.is_site_local or ip.ipv4_mapped is not None))):
        raise ValueError
    return ip


def _records(owner, resolver, kind):
    # Ignore per-user dig defaults and search domains. No token travels in argv.
    error = f"{owner} {kind} lookup failed at {resolver}. Check DNS and retry."
    try:
        result = subprocess.run(
            ["/usr/bin/dig", "-r", "@" + resolver, "+time=2", "+tries=1", "+nosearch",
             "+noall", "+comments", "+answer", "+noidnout", "-q", owner + ".", "-t", kind],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={"LANG": "C", "PATH": "/usr/bin:/bin"}, encoding="ascii", timeout=3,
        )
    except (OSError, subprocess.TimeoutExpired, UnicodeError):
        raise ValueError(error) from None
    text = result.stdout
    if result.returncode or len(text) > 65536:
        raise ValueError(error)
    statuses = re.findall(r"^;; ->>HEADER<<- opcode: QUERY, status: (\w+),", text, re.M)
    if statuses == ["NXDOMAIN"]:
        raise ValueError(f"{owner} {kind} is missing at {resolver}. Publish the DNS record and retry.")
    flags = re.findall(r"^;; flags: ([\w ]+); QUERY: 1, ANSWER: (\d{1,5}),", text, re.M)
    if statuses != ["NOERROR"] or len(flags) != 1:
        raise ValueError(error)
    words, count = flags[0]
    if "qr" not in words.split() or "tc" in words.split() or int(count) > 64:
        raise ValueError(error)
    records = []
    answer = False
    for line in text.splitlines():
        if line.startswith(";;"):
            answer = line.strip() == ";; ANSWER SECTION:"
        elif answer and line.strip():
            fields = line.split(None, 4)
            if len(fields) != 5 or not fields[0].endswith(".") or fields[2] != "IN":
                raise ValueError(error)
            records.append((fields[0][:-1].lower(), fields[3], fields[4]))
    if len(records) != int(count):
        raise ValueError(error)
    return records


def _lookup(query):
    name, resolver, kind, proof = query
    if kind == "TXT":
        owner = CHALLENGE + name
        records = _records(owner, resolver, kind)
        # A CNAME or a matching TXT at a different owner cannot authorize this name.
        # One TXT record can contain several quoted character strings.
        if (len(records) != 1 or records[0][:2] != (owner, "TXT")
                or not re.fullmatch(r'"[a-z0-9=-]+"(?: "[a-z0-9=-]+")*', records[0][2])
                or records[0][2][1:-1].replace('" "', '') != proof):
            raise ValueError(f"Set one matching TXT record at {owner}. Check the value at {resolver}.")
        return None

    records = _records(name, resolver, kind)
    # Follow only the chain rooted at the requested name, even for unordered answers.
    aliases = {}
    addresses = {}
    try:
        for owner, record, value in records:
            if record == "CNAME" and value.endswith(".") and owner not in aliases:
                target = value[:-1].lower()
                if not _name(target):
                    raise ValueError
                aliases[owner] = target
            elif record == kind:
                ip = _ip(value)
                if ip.version != (4 if kind == "A" else 6):
                    raise ValueError
                addresses.setdefault(owner, set()).add(str(ip))
            else:
                raise ValueError
        chain = [name]
        while chain[-1] in aliases:
            target = aliases.pop(chain[-1])
            if target in chain or len(chain) > 16:
                raise ValueError
            chain.append(target)
        values = addresses.pop(chain[-1], set())
        if aliases or addresses:
            raise ValueError
    except ValueError:
        raise ValueError(f"Check {name} for conflicting CNAMEs or invalid {kind} records at {resolver}.") from None
    return chain, values


def verify(job, addresses):
    """Return each name's verified addresses or fail the entire launch."""
    if not isinstance(job, dict) or not isinstance(job.get("aliases"), list) or len(job["aliases"]) > 9:
        raise ValueError("Choose one primary domain and up to nine aliases.")
    names = [job.get("domain"), *job["aliases"]]
    if (not all(_name(n) and len(CHALLENGE + n) <= 253 for n in names)
            or len(names) != len(set(names))):
        raise ValueError("Choose unique, lowercase public hostnames that fit the verification record.")
    token = job.get("token")
    if not isinstance(token, str) or not re.fullmatch(r"[a-f0-9]{48}", token):
        raise ValueError("Request a fresh verification token.")
    try:
        if not isinstance(addresses, list) or not addresses:
            raise ValueError
        allowed = {str(_ip(value)) for value in addresses}
    except ValueError:
        raise ValueError("Configure the public IPv4 or IPv6 addresses of this server.") from None

    proof = "pcp-verification=" + token
    queries = [(n, r, kind, proof) for n in names for r in RESOLVERS for kind in ("TXT", "A", "AAAA")]
    # At most 60 queries, five batches of 12 bounded subprocesses.
    verified = {}
    with ThreadPoolExecutor(max_workers=12) as pool:
        results = pool.map(_lookup, queries)
        for name in names:
            previous = chain = None
            for resolver in RESOLVERS:
                next(results)  # ownership TXT
                found = set()
                for kind in ("A", "AAAA"):
                    path, values = next(results)
                    if values or len(path) > 1:
                        if chain is not None and path != chain:
                            raise ValueError(f"Conflicting CNAMEs for {name}. Wait for DNS to agree.")
                        chain = path
                    if not values <= allowed:
                        raise ValueError(f"Point every {kind} record for {name} to this server. Check {resolver}.")
                    found.update(values)
                if not found:
                    raise ValueError(f"Add an A or AAAA record for {name}. No addresses found at {resolver}.")
                if previous is not None and found != previous:
                    raise ValueError(f"Public DNS addresses disagree for {name}. Wait for DNS propagation.")
                previous = found
            verified[name] = sorted(previous)
    return verified
