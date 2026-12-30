import secrets
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory


def openssl(*args, check=True):
    result = subprocess.run(["openssl", *args], capture_output=True, text=True)
    if check and result.returncode:
        raise ValueError(f"OpenSSL failed: {result.stderr.strip()}")
    return result


def root_certificate(state):
    authority = state / "authority"
    certificate = authority / "public" / "root.crt"
    if authority.exists():
        if not certificate.is_file() or not (authority / "root.key").is_file():
            raise ValueError(f"Incomplete local CA in {authority}")
        return certificate

    with TemporaryDirectory(dir=state) as directory:
        pending = Path(directory) / "authority"
        pending.mkdir(mode=0o700)
        (pending / "public").mkdir()
        openssl(
            "req", "-new", "-x509", "-newkey", "rsa:3072", "-nodes", "-sha256",
            "-days", "3650", "-subj", "/CN=Loko Local CA",
            "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign",
            "-keyout", pending / "root.key", "-out", pending / "public" / "root.crt",
        )
        pending.rename(authority)
    return certificate


def server_certificate(state, name, *domains):
    ca = root_certificate(state)
    directory = state / "certificates" / name
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    current = directory / "current"
    certificate = current / "cert.pem"
    if certificate.is_file() and (current / "key.pem").is_file():
        valid = openssl("verify", "-CAfile", ca, "-purpose", "sslserver", certificate, check=False)
        fresh = openssl("x509", "-checkend", str(14 * 86400), "-noout", "-in", certificate, check=False)
        san = openssl("x509", "-noout", "-ext", "subjectAltName", "-in", certificate, check=False)
        names = {name.strip() for name in san.stdout.partition("\n")[2].split(",")}
        covers_domains = {f"DNS:{domain}" for domain in domains} <= names
        if valid.returncode == fresh.returncode == san.returncode == 0 and covers_domains:
            return current.resolve()

    token = secrets.token_hex(16)
    with TemporaryDirectory(dir=directory) as work:
        work = Path(work)
        pending = work / "certificate"
        pending.mkdir(mode=0o700)
        extensions = work / "extensions.cnf"
        extensions.write_text(
            "basicConstraints=critical,CA:FALSE\n"
            "keyUsage=critical,digitalSignature,keyEncipherment\n"
            "extendedKeyUsage=serverAuth\n"
            "subjectAltName=" + ",".join(f"DNS:{domain}" for domain in domains) + "\n",
            encoding="utf-8",
        )
        request = work / "request.pem"
        openssl(
            "req", "-new", "-newkey", "rsa:2048", "-nodes", "-sha256",
            "-subj", "/CN=Loko Development Server",
            "-keyout", pending / "key.pem", "-out", request,
        )
        openssl(
            "x509", "-req", "-in", request, "-sha256", "-days", "90",
            "-CA", ca, "-CAkey", ca.parent.parent / "root.key",
            "-set_serial", f"0x{token}", "-extfile", extensions, "-out", pending / "cert.pem",
        )
        published = directory / token
        pending.rename(published)
        link = work / "current"
        link.symlink_to(published.name)
        link.replace(current)
    return published
