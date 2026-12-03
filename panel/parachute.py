"""Translate operator-provided inventories into Parachute's portable hosting manifest."""

import hashlib
import ipaddress
import json
import re
from datetime import datetime, timezone

FORMAT = "parachute.hosting-migration.v1"
SOURCES = {
    "whm": "cPanel / WHM",
    "cpanel-domains": "cPanel / WHM",
    "forge": "Laravel Forge",
    "plesk": "Plesk",
}
DESTINATION = "Parallax Control Panel"
MAX_BYTES = 4 * 1024 * 1024
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
PHP = re.compile(r"(?:php[- ]?)?\d{1,2}(?:\.\d{1,2}){0,2}", re.I)
MIGRATION_CHECKS = {
    "runtime": "Confirm the document root, PHP version, extensions, aliases and redirects.",
    "restore": "Restore the application, database and uploads on the private destination.",
    "login": "Sign in, verify existing records and save a new record.",
    "release": "Deploy a Git release and verify rollback with the saved data.",
    "jobs": "Map scheduled jobs and verify each as the site's Unix user.",
    "backup": "Restore a backup into a separate site and check its database and uploads.",
    "https": "Verify public HTTPS and certificate renewal for the intended hostnames.",
    "cutover": "Reconcile writes, confirm the return path and obtain cutover approval.",
}


def default_checks():
    return [
        {"id": key, "task": task, "verified": False}
        for key, task in MIGRATION_CHECKS.items()
    ]


def supports_php83(value):
    if value is None or value == "":
        return True
    return isinstance(value, str) and bool(
        re.fullmatch(r"(?:php[- ]?)?(?:83|8\.3(?:\.\d{1,2})?)", value, re.I)
    )


def hostname(value, wildcard=False):
    if not isinstance(value, str):
        raise ValueError("Each site needs a hostname.")
    name = value.strip().lower().removesuffix(".")
    host = name.removeprefix("*.") if wildcard else name
    if len(host) > 253 or not all(LABEL.fullmatch(part) for part in host.split(".")):
        raise ValueError("A site or alias contains an invalid hostname.")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return name
    raise ValueError("Use a site hostname rather than an IP address.")


def source_checks(value):
    if not isinstance(value, list) or len(value) > 64:
        raise ValueError("Invalid Parachute checklist.")
    checks = []
    seen = set()
    for row in value:
        if not isinstance(row, dict):
            raise ValueError("Invalid Parachute checklist entry.")
        key, task, verified = row.get("id"), row.get("task"), row.get("verified")
        if not (
            isinstance(key, str)
            and re.fullmatch(r"[\w-]{1,48}", key)
            and isinstance(task, str)
            and 0 < len(task) <= 1000
            and isinstance(verified, bool)
        ):
            raise ValueError("Invalid Parachute checklist entry.")
        if key in seen:
            raise ValueError("The Parachute checklist contains a duplicate step.")
        seen.add(key)
        checks.append({"id": key, "task": task, "verified": verified})
    return checks


def normalize(raw, kind):
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("Choose a nonempty inventory of at most 4 MiB.")
    try:
        contents = raw.decode("utf-8-sig")
    except UnicodeError as exc:
        raise ValueError("Save this export as UTF-8 text.") from exc
    partial, inventory_type, timestamp = False, "local-export", None
    if kind in ("plesk", "cpanel-domains"):
        rows = [
            {"domain": line.strip()} for line in contents.splitlines() if line.strip()
        ]
        source = SOURCES[kind]
        if kind == "cpanel-domains":
            inventory_type = "local-capture"
    else:
        try:
            data = json.loads(contents)
        except (ValueError, RecursionError) as exc:
            raise ValueError("This file is not valid JSON.") from exc
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object for one server.")
        if kind == "parachute":
            if (
                data.get("format") != FORMAT
                or data.get("source") not in SOURCES.values()
            ):
                raise ValueError(
                    "Choose a Parachute hosting migration v1 manifest from Forge, cPanel or Plesk."
                )
            if data.get("destination") not in (
                None,
                "",
                "My own server or VM",
                DESTINATION,
                "PCP",
            ):
                raise ValueError(
                    "This plan selects another destination. In Parachute choose My own server or VM for PCP."
                )
            source, rows = data["source"], data.get("sites")
            inventory_type = data.get("inventoryType", "local-export")
            if inventory_type not in ("local-export", "local-capture", "sample"):
                raise ValueError("The manifest has an unknown inventory type.")
            partial = data.get("additionalPagesAdvertised", False)
            if not isinstance(partial, bool):
                raise ValueError("Invalid pagination flag.")
            timestamp = data.get("createdAt")
            if timestamp is not None:
                try:
                    stamp = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                    if stamp.tzinfo is None:
                        raise ValueError
                    timestamp = stamp.astimezone(timezone.utc).isoformat()
                except (AttributeError, TypeError, ValueError) as exc:
                    raise ValueError("Invalid Parachute creation date.") from exc
        elif kind == "whm":
            header = data.get("metadata", {})
            if (
                not isinstance(header, dict)
                or str(header.get("result", 1)) != "1"
                or str(data.get("status", 1)) == "0"
            ):
                raise ValueError("WHM reported an unsuccessful account export.")
            source = SOURCES[kind]
            rows = (
                data["data"].get("acct") if isinstance(data.get("data"), dict) else None
            )
        elif kind == "forge":
            source = SOURCES[kind]
            rows = data.get("sites", data.get("data"))
            links, meta = data.get("links") or {}, data.get("meta") or {}
            if not isinstance(links, dict) or not isinstance(meta, dict):
                raise ValueError("Invalid Forge pagination metadata.")
            partial = bool(links.get("next") or meta.get("next_cursor"))
        else:
            raise ValueError("Choose a supported inventory format.")
    if not isinstance(rows, list) or not rows or len(rows) > 10000:
        raise ValueError("Expected 1 to 10,000 site records for one server.")
    sites, seen = [], set()
    for index, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            raise ValueError(f"Site {index} is not a record.")
        if kind == "forge":
            row = row.get("attributes", row)
            if not isinstance(row, dict):
                raise ValueError(f"Invalid Forge site at row {index}.")
        domain = hostname(row.get("name") if kind == "forge" else row.get("domain"))
        if domain in seen:
            raise ValueError(f"Duplicate site {domain}. Review the source file.")
        seen.add(domain)
        aliases = row.get("aliases", []) if kind in ("forge", "parachute") else []
        if not isinstance(aliases, list) or len(aliases) > 1000:
            raise ValueError(f"Invalid alias list for {domain}.")
        aliases = sorted(
            {hostname(alias, wildcard=True) for alias in aliases} - {domain}
        )
        php = None
        if kind == "parachute":
            php = row.get("phpVersion")
        elif kind == "forge":
            php = row.get("php_version", row.get("phpVersion"))
        if php is not None and (not isinstance(php, str) or not PHP.fullmatch(php)):
            raise ValueError(f"Unrecognized PHP version for {domain}.")
        checks = source_checks(row.get("checklist", [])) if kind == "parachute" else []
        sites.append(
            {
                "domain": domain,
                "aliases": aliases,
                "phpVersion": php,
                "checklist": checks,
            }
        )
    document = {
        "format": FORMAT,
        "source": source,
        "inventoryType": inventory_type,
        "destination": DESTINATION,
        "infrastructure": None,
        "additionalPagesAdvertised": partial,
        "sites": sites,
    }
    # A provider export and a Parachute download with untouched default checks describe the same intake.
    identity_rows = [
        {
            **row,
            "checklist": []
            if row["checklist"] == default_checks()
            else row["checklist"],
        }
        for row in sites
    ]
    canonical = json.dumps(
        {**document, "sites": identity_rows}, sort_keys=True, separators=(",", ":")
    ).encode()
    digest = hashlib.sha256(canonical).hexdigest()
    document["createdAt"] = timestamp or datetime.now(timezone.utc).isoformat()
    return document, digest
