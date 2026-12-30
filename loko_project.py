from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

from loko_gateway import SHARED_PROJECT, TEMPLATES, file_lock, register_project_route, start_shared_services
from loko_tls import server_certificate


SERVICE_VERSIONS = {"redis": "7", "rabbitmq": "4", "mysql": "8.4", "postgres": "17"}
DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


@dataclass(frozen=True)
class Template:
    directory: Path
    app_service: str
    web_service: str
    defaults: dict[str, str]
    commands: dict[str, list[str]]

    @classmethod
    def load(cls, name):
        manifest = TEMPLATES / name / "template.json"
        if not DNS_LABEL.fullmatch(name) or not manifest.is_file():
            raise ValueError(f"unsupported template {name!r}")
        data = json.loads(manifest.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"{manifest}: expected a JSON object")
        app, web = (data.get(key) for key in ("app_service", "web_service"))
        if any(not isinstance(service, str) or not DNS_LABEL.fullmatch(service)
               or service in SERVICE_VERSIONS for service in (app, web)):
            raise ValueError(f"{manifest}: app_service and web_service must name template services")
        defaults, commands = (data.get(key, {}) for key in ("defaults", "commands"))
        if not isinstance(defaults, dict) or any(
            not re.fullmatch(r"[A-Z][A-Z0-9_]*_(VERSION|ENABLED)", key) or not isinstance(value, str)
            for key, value in defaults.items()
        ):
            raise ValueError(f"{manifest}: defaults must map version and service settings to strings")
        if not isinstance(commands, dict) or any(
            not DNS_LABEL.fullmatch(key) or not isinstance(args, list) or not args
            or any(not isinstance(arg, str) or not arg for arg in args)
            for key, args in commands.items()
        ):
            raise ValueError(f"{manifest}: commands must map names to nonempty argument lists")
        return cls(manifest.parent, app, web, defaults, commands)


def find_config():
    cwd = Path.cwd()
    for directory in (cwd, *cwd.parents):
        config = directory / ".loko"
        if config.is_file():
            return config
    return None


@dataclass(frozen=True)
class Project:
    config: Path
    state: Path
    template: Template
    settings: dict[str, str]

    @classmethod
    def load(cls, state, config=None):
        config = config or find_config()
        if config is None:
            raise ValueError(f"No .loko configuration found in {Path.cwd()} or its parents")
        values = {}
        lines = {}
        for number, line in enumerate(config.read_text(encoding="utf-8").splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, separator, value = line.partition("=")
            key = key.strip()
            try:
                if not separator:
                    raise ValueError(f"missing '=': {key}")
                if key in values:
                    raise ValueError(f"duplicate setting: {key}")
                tokens = shlex.split(value, comments=True)
                if len(tokens) != 1 or not tokens[0]:
                    raise ValueError(f"{key} requires one value")
            except ValueError as error:
                raise ValueError(f"{config}:{number}: {error}") from error
            values[key] = tokens[0]
            lines[key] = number

        try:
            template = Template.load(values.get("TEMPLATE", "laravel"))
        except ValueError as error:
            raise ValueError(f"{config}: {error}") from error
        settings = template.defaults | {"TEMPLATE": "laravel"}
        for service, version in SERVICE_VERSIONS.items():
            settings.setdefault(f"{service.upper()}_VERSION", version)
            settings[f"{service.upper()}_ENABLED"] = "false"
        for key in values:
            if key not in settings and key not in ("PROJECT_NAME", "APP_PORT"):
                raise ValueError(f"{config}:{lines[key]}: unknown setting: {key}")
        settings.update(values)
        name = settings.get("PROJECT_NAME", "")
        if not DNS_LABEL.fullmatch(name):
            raise ValueError(f"{config}: PROJECT_NAME must be a DNS label, e.g. example-project")
        if name in (SHARED_PROJECT, "traefik", "mailpit"):
            raise ValueError(f"{config}: PROJECT_NAME {name!r} is reserved for shared services")
        for key, value in settings.items():
            if key.endswith("_ENABLED") and value not in ("true", "false"):
                raise ValueError(f"{config}: {key} must be true or false")
            if key.endswith("_VERSION") and not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}", value):
                raise ValueError(f"{config}: {key} must be a Docker image tag")
        return cls(config, state, template, settings)

    @property
    def name(self):
        return self.settings["PROJECT_NAME"]

    @property
    def domain(self):
        return f"{self.name}.loko.test"

    @property
    def route(self):
        return self.state / "routes" / f"{self.name}.yaml"

    def lock(self):
        return file_lock(self.state / "project-locks" / f"{self.name}.lock")

    @property
    def local_compose(self):
        path = self.config.parent / "compose.loko.yaml"
        return path if path.is_file() else None

    @property
    def compose(self):
        command = [
            "docker", "compose", "--project-name", self.name,
            "--project-directory", str(self.config.parent), "--env-file", os.devnull,
            "--file", str(self.template.directory / "compose.yaml"),
            "--file", str(TEMPLATES / "project-services.yaml"),
        ]
        local = self.local_compose
        if local:
            command.extend(("--file", str(local)))
        return command

    def environment(self):
        env = os.environ | {f"LOKO_{key}": value for key, value in self.settings.items()}
        host_prefix = self.name
        # Leave room in the kernel hostname for the longest service suffix.
        if len(host_prefix) > 54:
            suffix = hashlib.blake2s(host_prefix.encode(), digest_size=6).hexdigest()
            host_prefix = f"{host_prefix[:41]}-{suffix}"
        env.update(
            LOKO_HOST_PREFIX=host_prefix,
            LOKO_APP_SERVICE=self.template.app_service,
            LOKO_PROJECT_DIR=str(self.config.parent),
            LOKO_TEMPLATES_DIR=str(TEMPLATES),
            LOKO_TEMPLATE_DIR=str(self.template.directory),
            LOKO_CA_DIR=str(self.state / "authority" / "public"),
            LOKO_TLS_DIR=str(self.state / "certificates" / self.name / "current"),
            LOKO_UID=str(os.getuid()),
            LOKO_GID=str(os.getgid()),
            LOKO_ROOTLESS_USER="",
        )
        env.pop("COMPOSE_PROFILES", None)
        return env


def stop_legacy_proxy(project):
    containers = subprocess.check_output([
        "docker", "ps", "--quiet",
        "--filter", f"label=com.docker.compose.project={project.name}",
        "--filter", f"label=com.docker.compose.project.config_files={project.template.directory / 'compose.yaml'}",
        "--filter", "label=com.docker.compose.service=traefik",
    ], text=True).split()
    return subprocess.call(["docker", "stop", *containers]) if containers else 0


def app_user(env):
    security_options = json.loads(subprocess.check_output(
        ["docker", "info", "--format", "{{json .SecurityOptions}}"], env=env, text=True,
    ))
    if "name=rootless" in (security_options or []):
        # Container UID/GID 0 map to the daemon user's host IDs in rootless Docker.
        env.update(LOKO_UID="0", LOKO_GID="0", LOKO_ROOTLESS_USER="root")


def start_project(project):
    with project.lock():
        status = stop_legacy_proxy(project)
        if status:
            return status
        env = project.environment()
        app_user(env)
        status = start_shared_services(project.state)
        if status:
            return status

        web_service = project.template.web_service
        web_host = f"{web_service}.{project.domain}"
        domains = [project.domain, web_host]
        reverb_host = None
        if project.settings.get("REVERB_ENABLED") == "true":
            reverb_host = f"reverb.{project.domain}"
            domains.append(reverb_host)
        env["LOKO_TLS_DIR"] = str(server_certificate(project.state, project.name, *domains))
        services = dict.fromkeys([
            *SERVICE_VERSIONS,
            *(key.removesuffix("_ENABLED").lower() for key in project.template.defaults if key.endswith("_ENABLED")),
        ])
        enabled = [service for service in services if project.settings[f"{service.upper()}_ENABLED"] == "true"]
        disabled = [service for service in services if service not in enabled]
        compose = project.compose
        if disabled:
            status = subprocess.call([*compose, "--profile", "*", "stop", *disabled], env=env)
            if status:
                return status
        for service in enabled:
            compose.extend(("--profile", service))
        targets = [] if project.local_compose else [web_service, *enabled]
        status = subprocess.call([*compose, "up", "--detach", "--build", *targets], env=env)
        if status:
            return status

        register_project_route(project.route, project.domain, web_host, reverb_host=reverb_host)
        if "APP_PORT" in project.settings:
            print("loko: APP_PORT is deprecated. Traefik listens on the shared HTTP port 80.", file=sys.stderr)
        print(f"https://{project.domain}")
        return 0


def stop_project(project):
    with project.lock():
        status = stop_legacy_proxy(project)
        if status:
            return status
        status = subprocess.call([*project.compose, "--profile", "*", "stop"], env=project.environment())
        if not status:
            project.route.unlink(missing_ok=True)
        return status


def project_logs(project, args):
    return subprocess.call(
        [*project.compose, "--profile", "*", "logs", *args], env=project.environment(),
    )


def exec_app(project, args):
    tty = [] if sys.stdin.isatty() and sys.stdout.isatty() else ["-T"]
    return subprocess.call(
        [*project.compose, "exec", *tty, project.template.app_service, *args], env=project.environment(),
    )
