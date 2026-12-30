#!/usr/bin/env python3
"""Verify PCP's plan on a disposable loopback Aperture gateway."""

import argparse
from contextlib import contextmanager, ExitStack
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time


ROOT = Path(__file__).resolve().parents[1]
STATIC_HOST = "static.pcp.test"
PHP_HOST = "php.pcp.test"


def free_ports(count):
    with ExitStack() as stack:
        listeners = [stack.enter_context(socket.socket()) for _ in range(count)]
        for listener in listeners:
            listener.bind(("127.0.0.1", 0))
        return [listener.getsockname()[1] for listener in listeners]


@contextmanager
def running(argv, work, env):
    log_path = work / (Path(argv[0]).name + ".log")
    with log_path.open("wb") as log:
        process = subprocess.Popen(argv, cwd=work, env=env, stdout=log, stderr=log)
        try:
            yield process
        finally:
            stop(process)
            if process.returncode not in (0, -15):
                print(log_path.read_text(errors="replace").strip(), flush=True)


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def get(port, hostname, path="/"):
    client = HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        client.request("GET", path, headers={"Host": hostname})
        response = client.getresponse()
        return response.status, response.read()
    finally:
        client.close()


def wait_for(check, description, process):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Process exited while waiting for {description}.")
        try:
            if check():
                return
        except OSError:
            pass
        time.sleep(0.1)
    raise RuntimeError(f"Timed out waiting for {description}.")


def expect(actual, expected):
    if actual != expected:
        raise AssertionError(f"Expected {expected!r}, got {actual!r}.")


def plan(profile, name, host, origin):
    return json.loads(subprocess.check_output(
        ["php", str(ROOT / "bin/pcp"), "plan", profile, name, host, str(origin)],
        timeout=5,
    ))


def verify(binaries, bwrap, release, work):
    if not (release / "vendor/autoload.php").is_file():
        raise RuntimeError(f"Install the locked Laravel fixture dependencies in {release} with Composer.")
    stream_port, admin_port, static_port = free_ports(3)
    static = work / "static"
    static.mkdir()
    (static / "index.html").write_text("static from PCP\n")
    origin_socket = work / "php.sock"
    registry, pool = work / "vhosts", work / "pool.json"
    registry.mkdir(mode=0o700)
    static_plan = plan("static", "static", STATIC_HOST, f"127.0.0.1:{static_port}")
    php_plan = plan("laravel-php", "php", PHP_HOST, origin_socket)
    pool.write_text(json.dumps({
        "mode": "round_robin",
        "backends": [static_plan["backend_fragment"], php_plan["backend_fragment"]],
    }))
    env = {
        "PATH": os.environ["PATH"],
        "APERTURE_STREAM_BIND": "127.0.0.1",
        "APERTURE_STREAM_PORT": str(stream_port),
        "APERTURE_ADMIN_PORT": str(admin_port),
        "APERTURE_BALANCER_CONFIG": str(pool),
        "APERTURE_VHOST_DIR": str(registry),
    }
    gateway = binaries / "aperture"

    def invoke(argv):
        return subprocess.run(
            [gateway, *argv[1:]], cwd=work, env=env, text=True, capture_output=True, timeout=3,
        )

    def apply(argv):
        result = invoke(argv)
        if result.returncode:
            raise RuntimeError(result.stderr or result.stdout)
        return json.loads(result.stdout)

    for item in (static_plan, php_plan):
        expect(apply(item["park_argv"])["created"], True)

    with running([gateway], work, env) as server:
        wait_for(lambda: b"is parked" in get(stream_port, PHP_HOST)[1], "parked PHP host", server)
        if invoke(php_plan["bind_argv"]).returncode == 0:
            raise AssertionError("Aperture bound the PHP host before its worker was ready.")
        expect(b"is parked" in get(stream_port, PHP_HOST)[1], True)

        with ExitStack() as workers:
            static_worker = workers.enter_context(running(
                [binaries / "aperture-static", static, "--port", str(static_port)],
                work, env,
            ))
            php_worker = workers.enter_context(running(
                [binaries / "aperture-php", release, "--socket", origin_socket, "--bwrap", bwrap],
                work, env,
            ))
            for item, worker in ((static_plan, static_worker), (php_plan, php_worker)):
                wait_for(lambda: invoke(item["bind_argv"]).returncode == 0, item["hostname"], worker)
                expect(apply(item["bind_argv"])["bound"], False)

            expect(get(stream_port, STATIC_HOST), (200, b"static from PCP\n"))
            status, body = get(stream_port, PHP_HOST, "/inspect/pcp")
            expect(status, 200)
            response = json.loads(body)
            expect((response["sapi"], response["host"], response["label"]),
                   ("fpm-fcgi", PHP_HOST, "pcp"))

            stop(php_worker)
            wait_for(lambda: get(stream_port, PHP_HOST)[0] == 503, "PHP worker outage", server)
            expect(get(stream_port, STATIC_HOST), (200, b"static from PCP\n"))

    print("Aperture preview passed: parked hosts, refusal before readiness, repeat bind, static and PHP responses, and isolated worker loss.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin-dir", type=Path, default=ROOT / "upstream/aperture/target/debug")
    parser.add_argument("--bwrap", type=Path, default=Path("/usr/bin/bwrap"))
    parser.add_argument("--php-release", type=Path, default=ROOT / "upstream/aperture/demo/php/laravel")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="pcp-preview-", dir="/tmp") as tmp:
        verify(args.bin_dir.resolve(), args.bwrap.resolve(), args.php_release.resolve(), Path(tmp))
