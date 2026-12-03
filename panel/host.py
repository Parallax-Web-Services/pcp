import json
import socket
from django.conf import settings
from .parachute import hostname


def receipt(domain):
    path = settings.HOST_RECEIPTS / (hostname(domain) + ".json")
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return None


def host_domains():
    return [p.stem for p in settings.HOST_RECEIPTS.glob("*.json")]


def request_action(action, domain, *, release=None, webroot=None, job=None, name=None):
    payload = {"action": action, "domain": domain}
    if release:
        payload["release"] = release
    if webroot:
        payload["webroot"] = webroot
    if job is not None:
        payload["job"] = job
    if name is not None:
        payload["name"] = name
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as stream:
        stream.settimeout(90)
        try:
            stream.connect(settings.OPS_SOCKET)
            stream.sendall(json.dumps(payload).encode() + b"\n")
            with stream.makefile("rb") as response:
                line = response.readline(8193)
            result = json.loads(line)
        except (OSError, ValueError) as exc:
            raise ValueError(
                "The host did not confirm this operation. Refresh the site before retrying."
            ) from exc
    if not result.get("ok"):
        raise ValueError(result.get("error", "The host rejected this operation."))
