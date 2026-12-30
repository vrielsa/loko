from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import subprocess

from loko_tls import root_certificate, server_certificate


TEMPLATES = Path(__file__).resolve().parent / "templates"
SHARED_PROJECT = "loko-gateway"


@contextmanager
def file_lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def local_ca(state):
    with file_lock(state / "lock"):
        return root_certificate(state)


def write_route(path, content):
    if path.is_file() and path.read_text(encoding="utf-8") == content:
        return
    pending = path.with_suffix(".tmp")
    pending.write_text(content, encoding="utf-8")
    pending.replace(path)


def shared_compose(state, *args, certs=None):
    return subprocess.call([
        "docker", "compose", "--project-name", SHARED_PROJECT, "--env-file", os.devnull,
        "--file", str(TEMPLATES / "shared" / "compose.yaml"), *args,
    ], env=os.environ | {
        "LOKO_ROUTES_DIR": str(state / "routes"),
        "LOKO_TLS_DIR": str(certs or state / "certificates" / SHARED_PROJECT / "current"),
        "LOKO_CA_DIR": str(state / "authority" / "public"),
    })


def start_shared_services(state):
    with file_lock(state / "lock"):
        certs = server_certificate(state, SHARED_PROJECT, "*.loko.test")
        routes = state / "routes"
        routes.mkdir(parents=True, exist_ok=True)
        for name in ("dashboard", "tls", "mailpit"):
            config = TEMPLATES / "shared" / f"{name}.yaml"
            write_route(routes / f"_traefik-{name}.yaml", config.read_text(encoding="utf-8"))
        return shared_compose(state, "up", "--detach", certs=certs)


def stop_shared_services(state):
    with file_lock(state / "lock"):
        return shared_compose(state, "--profile", "*", "stop")


def register_project_route(path, domain, web_host, *, reverb_host=None):
    name = path.stem
    config = f"""http:
  routers:
    "{name}":
      entryPoints: [websecure]
      rule: Host(`{domain}`)
      service: "{name}"
      tls: {{}}
  services:
    "{name}":
      loadBalancer:
        serversTransport: loko-tls
        servers:
          - url: https://{web_host}
"""
    if reverb_host:
        config += f"""tcp:
  routers:
    "{name}":
      entryPoints: [websecure]
      rule: HostSNI(`{reverb_host}`)
      service: "{name}"
      tls:
        passthrough: true
  services:
    "{name}":
      loadBalancer:
        servers:
          - address: {web_host}:443
"""
    write_route(path, config)
