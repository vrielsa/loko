import os
from pathlib import Path
import shutil
import ssl
import subprocess
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]


class LokoTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.workspace = Path(directory.name)
        self.project = self.workspace / "first"
        self.project.mkdir()
        (self.project / ".loko").write_text((ROOT / ".loko.example").read_text())
        self.subdirectory = self.project / "app"
        self.subdirectory.mkdir()
        self.state = self.workspace / "data" / "loko"
        docker = self.workspace / "docker"
        docker.write_text(
            '#!/bin/sh\n'
            '[ "$1" = ps ] && exit 0\n'
            'if [ "$1" = info ]; then printf "%s\\n" "$DOCKER_SECURITY_OPTIONS"; exit 0; fi\n'
            'case " $* " in\n'
            '  *" up --detach --build "*)\n'
            '    if [ -n "$BUILD_GATE" ]; then\n'
            '      touch "$BUILD_GATE.ready"\n'
            '      while [ ! -f "$BUILD_GATE.release" ]; do sleep 0.02; done\n'
            '    fi ;;\n'
            'esac\n'
            'printf "%s\\n" "$LOKO_UID:$LOKO_GID:${LOKO_ROOTLESS_USER:-www-data}" "$LOKO_HOST_PREFIX" "$LOKO_MYSQL_VERSION" "$@"\n'
        )
        docker.chmod(0o755)
        self.env = os.environ | {
            "PATH": f"{self.workspace}{os.pathsep}{os.environ['PATH']}",
            "XDG_DATA_HOME": str(self.state.parent),
            "DOCKER_SECURITY_OPTIONS": "null",
        }

    def invoke(self, *args, cwd=None, security_options="null", executable=ROOT / "loko"):
        return subprocess.run(
            [executable, *args],
            cwd=cwd or self.subdirectory,
            env=self.env | {"DOCKER_SECURITY_OPTIONS": security_options},
            text=True, capture_output=True, check=True, timeout=8,
        ).stdout.splitlines()

    def test_install_and_self_update(self):
        source = self.workspace / "source"
        self.env.update(HOME=str(self.workspace), GIT_CONFIG_NOSYSTEM="1")
        source.mkdir()
        for name in (".gitignore", "loko", "loko_gateway.py", "loko_project.py", "loko_tls.py", "templates"):
            if name == "templates":
                shutil.copytree(ROOT / name, source / name)
            else:
                shutil.copy(ROOT / name, source / name)

        def git(*args):
            return self.invoke(*args, executable="git", cwd=source)

        git("init")
        self.env["GIT_CONFIG_GLOBAL"] = str(self.workspace / ".gitconfig")
        git("config", "--global", f"url.{source}.insteadOf", "https://github.com/vrielsa/loko.git")
        git("add", ".")
        git("-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "initial")
        installed = self.invoke(executable=ROOT / "install.sh")
        self.assertEqual(installed[-2:], ["up", "--detach"])
        cli = self.workspace / ("bin" if os.uname().sysname == "Darwin" else ".local/bin") / "loko"
        self.assertEqual(cli.resolve(), self.state / "cli/loko")
        git("tag", "v1.9.0")
        (source / "version").write_text("new")
        git("add", "version")
        git("-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "release")
        git("tag", "1.10.0")
        (source / "version").write_text("preview")
        git("-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-am", "preview")
        git("tag", "v2.0.0-rc1")
        updated = self.invoke("self-update", executable=cli)
        self.assertEqual(updated[-2:], ["up", "--detach"])
        self.assertEqual((cli.resolve().parent / "version").read_text(), "new")
        (self.workspace / "docker").write_text("#!/bin/sh\nexit 1\n")
        with self.assertRaises(subprocess.CalledProcessError) as failure:
            self.invoke("self-update", executable=cli)
        self.assertIn("loko service start", failure.exception.stderr)

    def test_shared_services_and_project_commands(self):
        workspace = self.workspace
        project = self.project
        ca, = self.invoke("service", "ca", cwd=workspace)
        self.assertEqual(list(Path(ca).parent.iterdir()), [Path(ca)])
        original_ca = Path(ca).read_bytes()
        shared = self.invoke("service", "start", cwd=workspace)
        self.assertIn("loko-gateway", shared)
        self.assertEqual(shared[-2:], ["up", "--detach"])
        routes = workspace / "data" / "loko" / "routes"
        dashboard = routes / "_traefik-dashboard.yaml"
        self.assertIn("Host(`traefik.loko.test`)", dashboard.read_text())
        self.assertIn("service: api@internal", dashboard.read_text())
        mailpit = routes / "_traefik-mailpit.yaml"
        self.assertIn("Host(`mailpit.loko.test`)", mailpit.read_text())
        self.assertIn("http://mailpit.loko.test:8025", mailpit.read_text())
        start = self.invoke("start")
        self.assertIn(str(project), start)
        self.assertIn(f"{os.getuid()}:{os.getgid()}:www-data", start)
        self.assertIn("example-project", start)
        self.assertIn("8.4", start)
        stop_index = start.index("stop")
        self.assertEqual(start[stop_index + 1:stop_index + 3], ["rabbitmq", "mysql"])
        self.assertEqual(start[-7:], [
            "up", "--detach", "--build", "caddy", "redis", "postgres",
            "https://example-project.loko.test",
        ])
        self.assertEqual(self.invoke("ssh")[-4:], ["exec", "-T", "app", "/bin/bash"])
        self.assertEqual(self.invoke("art", "migrate", "--pretend")[-7:], [
            "exec", "-T", "app", "php", "artisan", "migrate", "--pretend",
        ])
        self.assertEqual(self.invoke("art", "--help")[-3:], ["php", "artisan", "--help"])

        config = project / ".loko"
        config.write_text(config.read_text().replace("MYSQL_ENABLED=false", "MYSQL_ENABLED=true")
                          + "\nMYSQL_VERSION=8.0\n")
        start = self.invoke("start")
        self.assertIn("8.0", start)
        self.assertEqual(start[-8:], [
            "up", "--detach", "--build", "caddy", "redis", "mysql", "postgres",
            "https://example-project.loko.test",
        ])

        second = workspace / "second"
        second.mkdir()
        (second / ".loko").write_text("PROJECT_NAME=second\n")
        rootless = self.invoke("start", cwd=second, security_options='["name=seccomp,profile=builtin","name=rootless"]')
        self.assertIn("0:0:root", rootless)
        self.assertEqual(rootless[-1], "https://second.loko.test")

        first_route = routes / "example-project.yaml"
        second_route = routes / "second.yaml"
        self.assertIn("Host(`example-project.loko.test`)", first_route.read_text())
        self.assertIn("- url: https://caddy.second.loko.test\n", second_route.read_text())
        self.invoke("service", "stop", cwd=workspace)
        self.assertTrue(first_route.is_file())
        self.assertTrue(second_route.is_file())
        self.assertEqual(self.invoke("stop")[-3:], ["--profile", "*", "stop"])
        self.assertFalse(first_route.exists())
        self.assertTrue(second_route.is_file())
        self.assertTrue(dashboard.is_file())
        self.assertTrue(mailpit.is_file())
        self.assertEqual(Path(ca).read_bytes(), original_ca)

        certificates = routes.parent / "certificates"
        for name, hosts in {
            "loko-gateway": ["traefik.loko.test", "example-project.loko.test"],
            "second": ["second.loko.test", "caddy.second.loko.test"],
        }.items():
            tls = certificates / name / "current"
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(tls / "cert.pem", tls / "key.pem")
            self.assertEqual((tls / "key.pem").stat().st_mode & 0o777, 0o600)
            for host in hosts:
                subprocess.run(
                    ["openssl", "verify", "-CAfile", ca, "-purpose", "sslserver",
                     "-verify_hostname", host, tls / "cert.pem"],
                    capture_output=True, check=True,
                )

    def test_service_stop_without_project_or_certificates(self):
        stopped = self.invoke("service", "stop", cwd=self.workspace)
        self.assertIn("loko-gateway", stopped)
        self.assertIn(str(ROOT / "templates" / "shared" / "compose.yaml"), stopped)
        self.assertEqual(stopped[-3:], ["--profile", "*", "stop"])
        self.assertFalse((self.state / "authority").exists())
        self.assertFalse((self.state / "certificates").exists())

    def test_project_logs_forward_options_and_include_disabled_profiles(self):
        logs = self.invoke("logs", "--tail", "100", "-f", "reverb")
        project_name = logs.index("--project-name")
        self.assertEqual(logs[project_name + 1], "example-project")
        project_dir = logs.index("--project-directory")
        self.assertEqual(logs[project_dir + 1], str(self.project))
        self.assertEqual(logs[-7:], ["--profile", "*", "logs", "--tail", "100", "-f", "reverb"])
        self.assertFalse(self.state.exists())

    def test_project_compose_adds_workers_and_cron_to_the_lifecycle(self):
        overlay = self.project / "compose.loko.yaml"
        overlay.write_text(
            "services:\n"
            "  messenger:\n"
            "    extends: {file: '${LOKO_TEMPLATES_DIR}/jobs.yaml', service: worker}\n"
            "    command: [php, 'bin/console', 'messenger:consume', async]\n"
            "  schedule:\n"
            "    extends: {file: '${LOKO_TEMPLATES_DIR}/jobs.yaml', service: cron}\n"
        )
        start = self.invoke("start")
        self.assertIn(str(overlay), start)
        self.assertEqual(start[-8:], [
            "--profile", "redis", "--profile", "postgres", "up", "--detach", "--build",
            "https://example-project.loko.test",
        ])
        self.assertIn(str(overlay), self.invoke("logs", "messenger", "schedule"))
        self.assertIn(str(overlay), self.invoke("stop"))

    def test_vite_starts_and_stops_with_its_project_flag(self):
        config = self.project / ".loko"
        original = config.read_text()
        config.write_text(original.replace("VITE_ENABLED=false", "VITE_ENABLED=true"))
        start = self.invoke("start")
        self.assertEqual(start[-10:], [
            "--profile", "vite", "up", "--detach", "--build", "caddy", "redis", "postgres", "vite",
            "https://example-project.loko.test",
        ])

        config.write_text(original)
        start = self.invoke("start")
        stop = start.index("stop")
        self.assertEqual(start[stop + 1:stop + 4], ["rabbitmq", "mysql", "vite"])
        self.assertEqual(start[-7:], [
            "up", "--detach", "--build", "caddy", "redis", "postgres", "https://example-project.loko.test",
        ])

    def test_reverb_can_run_alongside_vite_and_be_disabled_separately(self):
        config = self.project / ".loko"
        vite = config.read_text().replace("VITE_ENABLED=false", "VITE_ENABLED=true")
        self.invoke("start")
        route = self.state / "routes" / "example-project.yaml"
        tls = self.state / "certificates" / "example-project" / "current"
        previous_certificate = tls.resolve()
        self.assertNotIn("HostSNI", route.read_text())

        config.write_text(vite.replace("REVERB_ENABLED=false", "REVERB_ENABLED=true"))
        start = self.invoke("start")
        self.assertEqual(start[-13:], [
            "--profile", "vite", "--profile", "reverb", "up", "--detach", "--build",
            "caddy", "redis", "postgres", "vite", "reverb", "https://example-project.loko.test",
        ])
        self.assertIn("HostSNI(`reverb.example-project.loko.test`)", route.read_text())
        self.assertIn("passthrough: true", route.read_text())
        self.assertIn("address: caddy.example-project.loko.test:443", route.read_text())
        self.assertNotEqual(tls.resolve(), previous_certificate)
        ca = self.state / "authority" / "public" / "root.crt"
        subprocess.run(
            ["openssl", "verify", "-CAfile", ca, "-verify_hostname", "reverb.example-project.loko.test",
             tls / "cert.pem"],
            capture_output=True, check=True,
        )

        config.write_text(vite)
        start = self.invoke("start")
        stop = start.index("stop")
        self.assertEqual(start[stop + 1:stop + 4], ["rabbitmq", "mysql", "reverb"])
        self.assertEqual(start[-8:], [
            "up", "--detach", "--build", "caddy", "redis", "postgres", "vite", "https://example-project.loko.test",
        ])
        self.assertNotIn("HostSNI", route.read_text())

    def test_mailpit_hostname_is_reserved(self):
        (self.project / ".loko").write_text("PROJECT_NAME=mailpit\n")
        with self.assertRaises(subprocess.CalledProcessError) as error:
            self.invoke("start")
        self.assertIn("PROJECT_NAME 'mailpit' is reserved", error.exception.stderr)

    def test_second_template_controls_services_and_commands(self):
        installation = self.workspace / "installation"
        installation.mkdir()
        for name in ("loko", "loko_gateway.py", "loko_project.py", "loko_tls.py"):
            shutil.copy2(ROOT / name, installation / name)
        shutil.copytree(ROOT / "templates", installation / "templates")
        template = installation / "templates" / "magento"
        template.mkdir()
        (template / "template.json").write_text(
            '{"app_service":"php","web_service":"storefront","commands":{"magento":["php","bin/magento"]}}'
        )
        (template / "compose.yaml").write_text(
            "services:\n  php:\n    image: php:8.4-cli\n  storefront:\n"
            "    image: caddy:2-alpine\n    depends_on: [php]\n"
        )
        (self.project / ".loko").write_text("PROJECT_NAME=shop\nTEMPLATE=magento\nREDIS_ENABLED=true\n")
        executable = installation / "loko"
        start = self.invoke("start", executable=executable)
        self.assertEqual(start[-6:], ["up", "--detach", "--build", "storefront", "redis", "https://shop.loko.test"])
        self.assertIn(str(installation / "templates" / "project-services.yaml"), start)
        route = self.state / "routes" / "shop.yaml"
        self.assertIn("https://storefront.shop.loko.test", route.read_text())
        self.assertEqual(self.invoke("magento", "--help", executable=executable)[-6:], [
            "exec", "-T", "php", "php", "bin/magento", "--help",
        ])

    def test_build_does_not_block_shared_ca_or_other_project(self):
        gate = self.workspace / "build"
        with subprocess.Popen(
            [ROOT / "loko", "start"], cwd=self.project,
            env=self.env | {"BUILD_GATE": str(gate)}, stdout=subprocess.DEVNULL,
        ) as build:
            try:
                deadline = time.monotonic() + 8
                while not gate.with_suffix(".ready").is_file() and time.monotonic() < deadline:
                    self.assertIsNone(build.poll())
                    time.sleep(0.02)
                self.assertTrue(gate.with_suffix(".ready").is_file())
                ca, = self.invoke("service", "ca", cwd=self.workspace)
                self.assertTrue(Path(ca).is_file())
                second = self.workspace / "second"
                second.mkdir()
                (second / ".loko").write_text("PROJECT_NAME=second\n")
                self.assertEqual(self.invoke("start", cwd=second)[-1], "https://second.loko.test")
                self.assertIsNone(build.poll())
            finally:
                gate.with_suffix(".release").touch()
            self.assertEqual(build.wait(timeout=8), 0)


if __name__ == "__main__":
    unittest.main()
