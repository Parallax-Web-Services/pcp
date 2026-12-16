"""Validate the cPanel origin inventory, DNS evidence and operator decisions."""
from datetime import datetime
from pathlib import PurePosixPath
import re
from panel import dns_review

DB = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_$-]{0,63}")
ACCOUNT = re.compile(r"[a-z][a-z0-9_]{0,31}")
ACTIONS = ("review", "migrate", "skip", "archive")


def relative(value):
    if value is None:
        return None
    if not isinstance(value, str) or not value or len(value) > 1024:
        raise ValueError("Invalid cPanel site directory.")
    path = PurePosixPath(value)
    if not path.parts or path.is_absolute() or ".." in path.parts or "\\" in value or any(ord(c)<32 for c in value):
        raise ValueError("Use a directory beneath the cPanel account home.")
    return str(path)


def validate_databases(names):
    if not isinstance(names, list) or len(names) > 512 or any(not isinstance(n,str) or not DB.fullmatch(n) for n in names):
        raise ValueError("Invalid cPanel database selection.")
    return sorted(set(names))


def decision(value, available):
    if not isinstance(value, dict):
        raise ValueError("Invalid migration decision.")
    action, mode = value.get("action","review"), value.get("databaseMode","auto")
    if action not in ACTIONS or mode not in ("auto","selected","none"):
        raise ValueError("Unknown migration or database choice.")
    names = validate_databases(value.get("databases", [])) if mode == "selected" else []
    if mode == "selected" and (not names or not set(names) <= set(available or [])):
        raise ValueError("Choose databases registered to this cPanel account.")
    if action == "migrate" and len(names) > 1:
        raise ValueError("Website migration currently supports one database per site.")
    return {"action":action, "databaseMode":mode, "databases":names}


def metadata(row, domain, aliases, hostname):
    account = row.get("sourceAccount")
    if not isinstance(account,str) or not ACCOUNT.fullmatch(account):
        raise ValueError("Missing or invalid cPanel account name.")
    web = relative(row.get("documentRoot"))
    files = relative(row.get("filesRoot",web))
    if web and (not files or not PurePosixPath(web).is_relative_to(files)):
        raise ValueError("The document root must be within the archived application directory.")
    dbs = row.get("accountDatabases")
    dbs = None if dbs is None else validate_databases(dbs)
    ips = dns_review.addresses(row.get("sourceAddresses", []))
    result = {"sourceAccount":account, "documentRoot":web, "filesRoot":files, "accountDatabases":dbs,
              "sourceAddresses":ips, "decision":decision(row.get("decision",{}),dbs)}
    if row.get("dns") is None:
        return result
    dns = row["dns"]
    if not isinstance(dns,dict) or not isinstance(dns.get("names"),dict) or not isinstance(dns.get("checkedAt"),str):
        raise ValueError("Invalid DNS review.")
    timestamp = datetime.fromisoformat(dns["checkedAt"].replace("Z","+00:00"))
    if timestamp.tzinfo is None:
        raise ValueError("DNS observations need a time zone.")
    results = {}
    for name in [domain,*aliases]:
        provided = dns["names"].get(name,{})
        if not isinstance(provided,dict) or not isinstance(provided.get("responses",{}),dict):
            raise ValueError("Invalid DNS observation.")
        responses = {}
        for resolver in dns_review.RESOLVERS:
            records = provided.get("responses",{}).get(resolver,{})
            if not isinstance(records,dict):
                raise ValueError("Invalid resolver observation.")
            kinds = [*dns_review.TYPES, *(["NS"] if "NS" in records else [])]
            for kind in kinds:
                rr = records.get(kind,{})
                if not isinstance(rr,dict):
                    raise ValueError("Invalid DNS record.")
                code = rr.get("code","UNAVAILABLE")
                cnames, ttl = rr.get("cnames",[]), rr.get("ttl")
                if (code not in (*dns_review.CODES.values(),"ERROR","UNAVAILABLE") or not isinstance(cnames,list) or
                        len(cnames)>16 or (ttl is not None and (not isinstance(ttl,int) or not 0<=ttl<=2147483647))):
                    raise ValueError("Invalid DNS response details.")
                normalized = {"code":code, "ttl":ttl}
                if kind == "NS":
                    normalized["nameservers"] = dns_review.nameservers(rr.get("nameservers", []))
                else:
                    normalized.update(addresses=dns_review.addresses(rr.get("addresses", [])), cnames=[hostname(c) for c in cnames])
                responses.setdefault(resolver,{})[kind] = normalized
        results[name] = dns_review.summarize(responses,ips)
        if "delegation" in provided:
            referral = provided["delegation"]
            if not isinstance(referral, dict):
                raise ValueError("Invalid DNS delegation.")
            parent, zone = hostname(referral.get("parent")), hostname(referral.get("zone"))
            servers = dns_review.nameservers(referral.get("nameservers"))
            if not servers or parent == zone or not dns_review.beneath(zone, parent) or not dns_review.beneath(name, zone):
                raise ValueError("Invalid DNS delegation for this hostname.")
            results[name]["delegation"] = {"parent":parent, "zone":zone, "nameservers":servers}
    result["dns"] = {"checkedAt":timestamp.isoformat(), "names":results}
    return result
