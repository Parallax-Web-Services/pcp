"""Per-site PHP jobs. systemd runs each command as its site's Unix identity."""

import json
from pathlib import Path, PurePosixPath
import re
import subprocess

from siteconfig import (
    HOMES,
    REGISTRY,
    active_release,
    atomic,
    publish,
    read,
    run,
    spec_for,
)

FREQUENCIES = {
    "1min": "*-*-* *:*:00",
    "5min": "*-*-* *:00/5:00",
    "hourly": "hourly",
    "daily": "daily",
    "weekly": "weekly",
}
JOB_NAME = re.compile(r"[a-z][a-z0-9-]{0,31}")
PART = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,79}")
ARG = re.compile(r"[a-zA-Z0-9_./:=-]{1,80}")


def definitions(domain):
    path = REGISTRY / domain / "schedules.json"
    return read(path) if path.exists() else {}


def validate(name, script, frequency, arguments):
    if not isinstance(name, str) or not JOB_NAME.fullmatch(name):
        raise ValueError("Use a job name of 1–32 lowercase letters, digits or hyphens.")
    if not isinstance(script, str) or not script or len(script) > 300:
        raise ValueError("Choose a PHP entry point in the current release.")
    path = PurePosixPath(script)
    if (
        path.as_posix() != script
        or not all(PART.fullmatch(part) for part in path.parts)
        or not (path.suffix == ".php" or path.name == "artisan")
    ):
        raise ValueError("Choose a relative PHP script or artisan entry point.")
    if not isinstance(frequency, str) or frequency not in FREQUENCIES:
        raise ValueError("Choose a supported schedule.")
    if (
        not isinstance(arguments, list)
        or len(arguments) > 12
        or not all(isinstance(x, str) and ARG.fullmatch(x) for x in arguments)
    ):
        raise ValueError("Use simple command arguments, separated by spaces.")


def require_scripts(domain, release):
    for job in definitions(domain).values():
        if job["enabled"] and not (release / job["script"]).is_file():
            raise ValueError(
                f"Release lacks {job['script']} for enabled job {job['name']}."
            )


def save(domain, name, script, frequency, arguments, enabled=True):
    spec = spec_for(domain)
    validate(name, script, frequency, arguments)
    active = active_release(domain)
    if enabled and (
        not active or not (HOMES / domain / "releases" / active / script).is_file()
    ):
        raise ValueError("Deploy the PHP entry point before enabling this job.")
    jobs = definitions(domain)
    user = spec["user"]
    unit = f"parallax-job-{user}-{name}"
    base = Path("/etc/systemd/system")
    marker = f"# Managed by Parallax CP for {domain}\n"
    shared = HOMES / domain / "shared"
    current = HOMES / domain / "current"
    command = " ".join(["/usr/bin/php", str(current / script), *arguments])
    service = (
        marker
        + f"""[Unit]
Description=Parallax CP site job {name} for {domain}

[Service]
Type=oneshot
User={user}
Group={user}
WorkingDirectory={current}
ExecStart={command}
Environment=PCP_DB_NAME={user} PCP_DB_USER={user} PCP_DB_SOCKET=/run/mysqld/mysqld.sock PCP_UPLOADS={shared}/uploads
NoNewPrivileges=yes
PrivateTmp=yes
ProtectHome=yes
ProtectSystem=strict
ReadWritePaths={shared}
UMask=0077
"""
    )
    timer = (
        marker
        + f"""[Unit]
Description=Schedule {name} for {domain}

[Timer]
OnCalendar={FREQUENCIES[frequency]} UTC
Persistent=false
Unit={unit}.service

[Install]
WantedBy=timers.target
"""
    )
    paths = {base / (unit + ".service"): service, base / (unit + ".timer"): timer}
    job = {
        "name": name,
        "script": script,
        "frequency": frequency,
        "arguments": arguments,
        "enabled": enabled,
    }
    previous = {}
    for path in paths:
        previous[path] = path.read_text() if path.exists() else None
        if previous[path] is not None and not previous[path].startswith(marker):
            raise ValueError("An unrelated systemd unit already uses this name.")
    try:
        for path, content in paths.items():
            atomic(path, content, 0o644)
        run(["systemctl", "daemon-reload"])
        if enabled:
            run(["systemctl", "enable", "--now", unit + ".timer"])
            run(["systemctl", "restart", unit + ".timer"])
        else:
            run(["systemctl", "disable", "--now", unit + ".timer"])
        atomic(REGISTRY / domain / "schedules.json", json.dumps({**jobs, name: job}))
    except Exception:
        subprocess.run(["systemctl", "disable", "--now", unit + ".timer"], check=False)
        for path, content in previous.items():
            if content is None:
                path.unlink(missing_ok=True)
            else:
                atomic(path, content, 0o644)
        run(["systemctl", "daemon-reload"])
        if name in jobs and jobs[name]["enabled"]:
            run(["systemctl", "enable", "--now", unit + ".timer"])
        raise
    return publish(domain)


def disable(domain, name):
    spec_for(domain)
    if not isinstance(name, str) or name not in definitions(domain):
        raise ValueError("Choose an existing job.")
    old = definitions(domain)[name]
    return save(domain, name, old["script"], old["frequency"], old["arguments"], False)
