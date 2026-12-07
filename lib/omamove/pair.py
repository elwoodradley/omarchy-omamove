"""Pairing: the new computer shows a code, the old one types it, and the setup travels between them.

There is no home-made cryptography here. The connection is ordinary TLS 1.3,
and the code ties it to the two computers in front of you:

 - The receiver makes a throwaway TLS certificate for this one pairing.
 - The first 12 characters of the code are 60 bits of the SHA-256 of that
   certificate's public key. The sender only talks to a computer whose TLS
   handshake proves it holds that key, so nobody else on the network can pose
   as the new computer.
 - The last 4 characters are a random secret. The sender gives it inside the
   TLS connection; the receiver accepts a setup only with it and stops after
   three wrong tries, so nobody else can push a setup to the new computer.

The listener exists only while `omamove receive` is waiting, takes one setup,
and is gone. Nothing leaves the local network; no account or server is used.
"""

import base64
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import ssl
import tarfile
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import util
from .util import Fail, run

PORT = int(os.environ.get("OMAMOVE_PORT") or 47800)
ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"      # no I, L, O, U: nothing to misread
FP_CHARS, SECRET_CHARS = 12, 4
WAIT_SECONDS = 15 * 60
MAX_WRONG = 3


# ---------------------------------------------------------------------- code

def _enc(n, chars):
    return "".join(ALPHABET[(n >> (5 * i)) & 31] for i in reversed(range(chars)))


def fingerprint(digest):
    """The 12 characters that stand for a certificate's public key."""
    return _enc(int.from_bytes(digest[:8], "big") >> 4, FP_CHARS)


def new_secret():
    return _enc(secrets.randbelow(32 ** SECRET_CHARS), SECRET_CHARS)


def show_code(fp, secret):
    s = fp + secret
    return "-".join(s[i:i + 4] for i in range(0, len(s), 4))


def parse_code(text):
    """(fingerprint, secret) from what a person typed; forgiving about case, spaces, dashes and look-alikes."""
    s = "".join(ch for ch in str(text).upper() if ch not in " -\t\n")
    s = s.replace("O", "0").replace("I", "1").replace("L", "1")
    if len(s) != FP_CHARS + SECRET_CHARS or any(ch not in ALPHABET for ch in s):
        raise Fail("That is not a complete code. It is 16 letters and digits, shown on the new computer.")
    return s[:FP_CHARS], s[FP_CHARS:]


# ------------------------------------------------------------------ identity

def spki_digest(cert_pem):
    """SHA-256 of the public key inside a certificate."""
    code, out, _ = run(["openssl", "x509", "-pubkey", "-noout"], input=cert_pem, timeout=20)
    body = "".join(line for line in out.splitlines() if line and not line.startswith("-----"))
    if code != 0 or not body:
        raise Fail("could not read the pairing certificate (is openssl installed?)")
    return hashlib.sha256(base64.b64decode(body)).digest()


def new_identity(folder):
    """A certificate and key that live only for this pairing. Returns (cert path, key path, fingerprint)."""
    cert, key = Path(folder) / "cert.pem", Path(folder) / "key.pem"
    code, _, err = run(["openssl", "req", "-x509", "-newkey", "ed25519", "-nodes", "-days", "2", "-subj", "/CN=omamove",
                        "-keyout", str(key), "-out", str(cert)], timeout=30)
    if code != 0:
        raise Fail(f"could not create the pairing certificate: {util.clean(err.strip(), 200)}")
    key.chmod(0o600)
    return cert, key, fingerprint(spki_digest(cert.read_text()))


# ------------------------------------------------------------------ messages

def _send(tls, obj):
    tls.sendall((json.dumps(obj) + "\n").encode())


def _recv(tls, limit=65536, seconds=10):
    """One JSON line, or None for a connection that said nothing sensible in time."""
    buf, until = bytearray(), time.monotonic() + seconds
    while len(buf) < limit:
        if time.monotonic() > until:
            return None
        ch = tls.recv(1)
        if not ch:
            break
        if ch == b"\n":
            try:
                obj = json.loads(buf.decode("utf-8"))
            except (ValueError, RecursionError):
                return None
            return obj if isinstance(obj, dict) else None
        buf += ch
    return None


# ------------------------------------------------------------------ receiver

def receive(folder, cert, key, secret, my_name, my_facts, progress=None, wait=WAIT_SECONDS):
    """Wait for the one sender that knows the code. Returns {"from", "facts", "bundle"}."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(str(cert), str(key))
    bundle = Path(folder) / "incoming.tar.gz"
    wrong, deadline = 0, time.monotonic() + wait
    with socket.create_server(("", PORT)) as server:
        server.settimeout(1)
        while time.monotonic() < deadline:
            try:
                conn, _ = server.accept()
            except socket.timeout:
                continue
            conn.settimeout(5)
            try:
                tls = ctx.wrap_socket(conn, server_side=True)
            except (ssl.SSLError, OSError):
                conn.close()
                continue
            try:
                hello = _recv(tls, 65536)
                if not hello or hello.get("omamove") != 1:
                    continue                                   # a sender only checking who we are
                offered = hello.get("secret")
                offered = offered if isinstance(offered, str) and offered.isascii() and len(offered) <= 64 else ""
                if not hmac.compare_digest(offered.encode(), secret.encode()):
                    wrong += 1
                    _send(tls, {"ok": False})
                    if wrong >= MAX_WRONG:
                        raise Fail("The code was entered wrongly three times, so pairing was stopped. Start again for a new code.")
                    continue
                size = hello.get("size")
                if not isinstance(size, int) or isinstance(size, bool) or not 0 < size <= util.MAX_BUNDLE_BYTES:
                    _send(tls, {"ok": False})
                    raise Fail("The other computer offered a setup of an impossible size; nothing was received.")
                sender = hello["from"] if util.NAME_RE.match(str(hello.get("from", ""))) else "another-computer"
                _send(tls, {"ok": True, "name": my_name})
                tls.settimeout(60)
                got = 0
                with open(os.open(bundle, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as out:
                    while got < size:
                        chunk = tls.recv(min(262144, size - got))
                        if not chunk:
                            raise Fail("The connection dropped before the whole setup arrived. Start again on both computers.")
                        out.write(chunk)
                        got += len(chunk)
                        if progress:
                            progress(got, size)
                _send(tls, {"ok": True, "facts": my_facts})
                return {"from": sender, "facts": hello.get("facts") if isinstance(hello.get("facts"), dict) else {}, "bundle": bundle}
            except (ssl.SSLError, OSError, ValueError, RecursionError):
                continue
            finally:
                try:
                    tls.close()
                except OSError:
                    pass
    raise Fail("Nothing arrived in 15 minutes, so pairing was stopped. Start again when you are ready.")


# -------------------------------------------------------------------- sender

def _connect(host, fp, timeout=6):
    """A TLS connection to `host` if, and only if, it holds the key the code names."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE          # the certificate is self-made; the code is what vouches for it, below
    try:
        tls = ctx.wrap_socket(socket.create_connection((host, PORT), timeout=timeout))
    except (ssl.SSLError, OSError):
        return None
    try:
        der = tls.getpeercert(binary_form=True)
        if der and hmac.compare_digest(fingerprint(spki_digest(ssl.DER_cert_to_PEM_cert(der))), fp):
            return tls
    except Fail:
        pass
    tls.close()
    return None


def lan_hosts():
    """Addresses on this computer's local networks, nearest first. Read from `ip`; nothing is sent."""
    code, out, _ = run(["ip", "-j", "-4", "addr"], timeout=10)
    try:
        links = json.loads(out) if code == 0 else []
    except ValueError:
        links = []
    hosts, mine = [], set()
    for link in links if isinstance(links, list) else []:
        name = str(link.get("ifname", ""))
        if name == "lo" or name.startswith(("docker", "veth", "br-", "virbr")):
            continue
        for a in link.get("addr_info") or []:
            try:
                net = ipaddress.ip_network(f"{a['local']}/{a['prefixlen']}", strict=False)
            except (KeyError, ValueError):
                continue
            mine.add(a["local"])
            if 20 <= net.prefixlen <= 30 and net.is_private:
                me = int(ipaddress.ip_address(a["local"]))
                hosts += sorted((str(h) for h in net.hosts()), key=lambda h: abs(int(ipaddress.ip_address(h)) - me))
    return [h for h in dict.fromkeys(hosts) if h not in mine][:8192]


def tailnet_hosts():
    """Your own other computers that are online in Tailscale, if this one uses it. Read from the local daemon."""
    if not util.have("tailscale"):
        return []
    code, out, _ = run(["tailscale", "status", "--json"], timeout=10)
    try:
        st = json.loads(out) if code == 0 else {}
        me = (st.get("Self") or {}).get("UserID")
        peers = (st.get("Peer") or {}).values()
    except (ValueError, AttributeError):
        return []
    hosts = []
    for p in peers:
        if not isinstance(p, dict) or not p.get("Online") or p.get("UserID") != me or p.get("OS") != "linux":
            continue
        for a in p.get("TailscaleIPs") or []:
            if re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", str(a)):
                hosts.append(a)
    return hosts[:256]


def my_addresses():
    """This computer's own addresses, to show next to the code in case the sender has to be told one."""
    code, out, _ = run(["ip", "-j", "-4", "addr"], timeout=10)
    try:
        links = json.loads(out) if code == 0 else []
    except ValueError:
        return []
    found = []
    for link in links if isinstance(links, list) else []:
        name = str(link.get("ifname", ""))
        if name == "lo" or name.startswith(("docker", "veth", "br-", "virbr")):
            continue
        found += [a["local"] for a in link.get("addr_info") or [] if re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", str(a.get("local", "")))]
    return found[:4]


def _open(host):
    try:
        with socket.create_connection((host, PORT), timeout=1.5):
            return host
    except OSError:
        return None


def find(fp, host=None):
    """The address of the computer showing this code, or None."""
    if host:
        candidates = [host]
    else:
        with ThreadPoolExecutor(max_workers=256) as pool:
            candidates = [h for h in pool.map(_open, list(dict.fromkeys(tailnet_hosts() + lan_hosts()))) if h]
    for h in candidates:
        tls = _connect(h, fp)
        if tls:
            tls.close()
            return h
    return None


def send(host, fp, secret, bundle, my_name, my_facts, progress=None):
    """Deliver the setup. Returns the receiver's {"name", "facts"}."""
    tls = _connect(host, fp)
    if not tls:
        raise Fail("The new computer stopped answering. Check it is still waiting, then try again.")
    try:
        size = os.path.getsize(bundle)
        _send(tls, {"omamove": 1, "secret": secret, "from": my_name, "size": size, "facts": my_facts})
        reply = _recv(tls)
        if not reply or reply.get("ok") is not True:
            raise Fail("The new computer did not accept that code. Check the last four characters and try again.")
        name = reply["name"] if util.NAME_RE.match(str(reply.get("name", ""))) else "new-computer"
        tls.settimeout(60)
        sent = 0
        with open(bundle, "rb") as fh:
            while chunk := fh.read(262144):
                tls.sendall(chunk)
                sent += len(chunk)
                if progress:
                    progress(sent, size)
        tls.settimeout(120)
        done = _recv(tls, 262144)
        if not done or done.get("ok") is not True:
            raise Fail("The new computer did not confirm it got the whole setup. Start again on both computers.")
        return {"name": name, "facts": done.get("facts") if isinstance(done.get("facts"), dict) else {}}
    except (ssl.SSLError, OSError):
        raise Fail("The connection dropped while sending. Start again on both computers.")
    finally:
        tls.close()


# ------------------------------------------------------------------ firewall

RULE_COMMENT = "omamove pairing"


def firewall_active():
    return (not os.environ.get("OMAMOVE_NO_FIREWALL") and util.have("ufw")
            and run(["systemctl", "is-active", "ufw"])[1].strip() == "active")


def _sudo(cmd, timeout=60):
    """Run a fixed system command as root. Uses the password already given; asks again in the terminal if it has lapsed."""
    code, out, _ = run(["sudo", "-n"] + cmd, timeout=timeout)
    if code != 0 and util.call(["sudo", "-v"]) == 0:
        code, out, _ = run(["sudo", "-n"] + cmd, timeout=timeout)
    return code, out


def firewall_rules():
    """The rules the person has added, one per line, or None when they cannot be read."""
    code, out = _sudo(["ufw", "show", "added"])
    return [line.strip() for line in out.splitlines() if line.strip().startswith("ufw ")] if code == 0 else None


def sort_rules(rules, port=None):
    """(rules this plugin added for pairing, other rules that name the pairing port)."""
    port = PORT if port is None else port
    ours = [r for r in rules if RULE_COMMENT in r]
    theirs = [r for r in rules if RULE_COMMENT not in r and re.search(rf"(?<![0-9]){port}(?![0-9])", r)]
    return ours, theirs


def open_firewall():
    """Let the sender in while we wait. Returns what close_firewall needs, or None if nothing was opened.

    A rule for the pairing port that the person made themselves is never touched: then nothing is added
    and nothing will be removed. A rule left behind by an earlier pairing that was killed is ours, by its
    comment, and is cleaned up with this one."""
    before = firewall_rules()
    if before is None:
        return None
    ours, theirs = sort_rules(before)
    if theirs:
        return {"added": False, "keep": before}
    if not ours and _sudo(["ufw", "allow", f"{PORT}/tcp", "comment", RULE_COMMENT])[0] != 0:
        return None
    return {"added": True, "keep": [r for r in before if r not in ours]}


def close_firewall(state):
    """Remove the pairing rule if it is ours, then check the rules are what they were. True when they are."""
    if not state:
        return True
    if state["added"]:
        # Named with its comment, ufw removes only the exact rule this plugin added: a rule for the same
        # port that the person made meanwhile (without that comment) does not match and is left in place.
        _sudo(["ufw", "delete", "allow", f"{PORT}/tcp", "comment", RULE_COMMENT])
    after = firewall_rules()
    return after is not None and sorted(after) == sorted(state["keep"])


# -------------------------------------------------------------------- bundle

def pack(manifest, files, out):
    """Write a setup as one .tar.gz, readable only by you."""
    out = Path(out)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        root = Path(tmp)
        (root / "setup.json").write_text(json.dumps(manifest, indent=1) + "\n")
        for store, data in files.items():
            p = root / store
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh, tarfile.open(fileobj=fh, mode="w:gz") as tar:
            tar.add(root / "setup.json", arcname="setup.json")
            for top in ("files", "base"):
                if (root / top).is_dir():
                    tar.add(root / top, arcname=top)
    return out


MAX_MEMBERS = 20000
MAX_EXPANDED_BYTES = 1024 * 1024 * 1024


DISK_MARGIN_BYTES = 256 * 1024 * 1024         # never unpack into the last of the disk


def _free_bytes(path):
    import shutil
    probe = Path(path)
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        return shutil.disk_usage(probe).free
    except OSError:
        return 0


class _Budget:
    """Reads the uncompressed stream and stops once it has given out more than the budget, so a small
    file that expands enormously cannot fill memory or the disk."""

    def __init__(self, raw, limit):
        self.raw, self.left = raw, limit

    def read(self, n=-1):
        data = self.raw.read(min(n, 1 << 20) if n and n > 0 else 1 << 20)
        self.left -= len(data)
        if self.left < 0:
            raise Fail("that setup is larger than omamove accepts")
        return data


def unpack(bundle, dest, max_members=None, max_bytes=None):
    """Extract a setup into `dest`. Only setup.json and plain files and folders under files/ and base/ come out.

    The archive is read as a stream: the number of entries and the expanded size are counted as it goes,
    and extraction stops the moment either budget is passed."""
    import gzip
    max_members = MAX_MEMBERS if max_members is None else max_members
    max_bytes = MAX_EXPANDED_BYTES if max_bytes is None else max_bytes
    dest = Path(dest)
    count = 0
    try:
        with gzip.open(bundle, "rb") as raw, tarfile.open(fileobj=_Budget(raw, max_bytes), mode="r|") as tar:
            for m in tar:
                count += 1
                if count > max_members:
                    raise Fail("that setup has too many files")
                if (m.name in ("setup.json", "files", "base") or m.name.startswith(("files/", "base/"))) and (m.isfile() or m.isdir()):
                    if m.isfile() and m.size + DISK_MARGIN_BYTES > _free_bytes(dest):
                        raise Fail("there is not enough free disk space to unpack that setup")
                    tar.extract(m, dest, filter="data")
    except Fail:
        import shutil
        shutil.rmtree(dest, ignore_errors=True)
        raise
    except (tarfile.TarError, OSError, EOFError) as e:
        raise Fail(f"that file is not an omamove setup: {util.clean(e, 120)}")
    return dest
