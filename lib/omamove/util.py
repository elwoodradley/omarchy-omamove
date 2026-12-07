"""Shared helpers: paths, subprocess, output, and what must never travel."""

import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

HOME = Path(os.environ.get("HOME") or Path.home())
CONFIG_DIR = Path(os.environ.get("OMAMOVE_CONFIG") or HOME / ".config/omamove")
DATA_DIR = Path(os.environ.get("OMAMOVE_DATA") or HOME / ".local/share/omamove")
BACKUP_DIR = DATA_DIR / "backups"
MACHINES_DIR = DATA_DIR / "machines"
STATE_FILE = DATA_DIR / "state.json"
OPTIONS_FILE = CONFIG_DIR / "options.toml"
PLUGINS_DIR = HOME / ".config/omarchy/plugins"
SHELL_JSON = HOME / ".config/omarchy/shell.json"

VERSION = "0.8.4"
PLUGIN_ID = "io.github.elwoodradley.omamove"
MAX_FILE_BYTES = 1024 * 1024
MAX_ASSET_BYTES = 16 * 1024 * 1024       # theme images and the like
MAX_THEME_BYTES = 64 * 1024 * 1024
MAX_BUNDLE_BYTES = 512 * 1024 * 1024
MAX_DIR_FILES = 200

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
PKG_RE = re.compile(r"^[a-z0-9@_+][a-z0-9@._+-]{0,127}$")
PLUGIN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
SECTIONS = ["omarchy", "plugins", "packages.repo", "packages.aur", "config", "extensions"]
TITLES = {"omarchy": "Look", "plugins": "Plugins", "packages.repo": "Apps", "packages.aur": "AUR apps", "config": "Config", "extensions": "Browser extensions"}


class Fail(Exception):
    """A problem to show the user and exit on."""


# ---------------------------------------------------------------- processes

def _env(extra=None):
    env = dict(os.environ)
    omarchy_bin = Path(env.get("OMARCHY_PATH") or "/usr/share/omarchy") / "bin"
    parts = env.get("PATH", "/usr/bin").split(":")
    if omarchy_bin.is_dir() and str(omarchy_bin) not in parts:
        env["PATH"] = ":".join(parts + [str(omarchy_bin)])
    env["LC_ALL"] = "C.UTF-8"
    if extra:
        env.update(extra)
    return env


def run(cmd, *, input=None, timeout=120, env=None):
    """Run quietly. Returns (code, stdout, stderr); never raises for a missing tool."""
    try:
        p = subprocess.run(cmd, input=input, capture_output=True, text=True, timeout=timeout, env=_env(env))
        return p.returncode, p.stdout, p.stderr
    except FileNotFoundError:
        return 127, "", f"{cmd[0]}: not found"
    except subprocess.TimeoutExpired:
        return 124, "", f"{cmd[0]}: timed out"


def call(cmd, *, env=None):
    """Run attached to the terminal so prompts (sudo, pacman, Omarchy's plugin warning) are visible."""
    try:
        return subprocess.call(cmd, env=_env(env))
    except FileNotFoundError:
        return 127
    except KeyboardInterrupt:
        return 130


def have(cmd):
    return shutil.which(cmd, path=_env()["PATH"]) is not None


# ------------------------------------------------------------------- output

TTY = sys.stdout.isatty()
COLORS = {"red": 31, "green": 32, "yellow": 33, "accent": 34, "dim": 2, "bold": 1}


def paint(text, color):
    return f"\033[{COLORS[color]}m{text}\033[0m" if TTY and color in COLORS else text


def say(text=""):
    print(text, flush=True)


def warn(text):
    print(paint("! " + text, "yellow"), file=sys.stderr, flush=True)


def clean(text, limit=300):
    """Printable, single-line version of text that came from a file or another machine."""
    s = "".join(ch if ch.isprintable() else "?" for ch in str(text))
    return s if len(s) <= limit else s[: limit - 1] + "…"


# -------------------------------------------------------------------- paths

def expand(path):
    s = str(path)
    if s == "~":
        return HOME
    return HOME / s[2:] if s.startswith("~/") else Path(s)


def collapse(path):
    s, h = str(path), str(HOME)
    if s == h:
        return "~"
    return "~/" + s[len(h) + 1:] if s.startswith(h + "/") else s


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def inside(path, root):
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except ValueError:
        return False


def machine_name():
    """This computer's name: its hostname, reduced to the characters a name may contain."""
    try:
        name = Path("/etc/hostname").read_text().strip()
    except OSError:
        name = ""
    name = re.sub(r"[^A-Za-z0-9._-]", "-", name).strip("-.")[:64]
    return name if NAME_RE.match(name or "") else "computer"


# --------------------------------------------------------- what never moves

SECRET_DIRS = [
    "~/.ssh", "~/.gnupg", "~/.pki", "~/.password-store", "~/.local/share/keyrings",
    "~/.aws", "~/.azure", "~/.kube", "~/.docker", "~/.config/gcloud", "~/.config/gh",
    "~/.config/op", "~/.config/1Password", "~/.config/rclone", "~/.config/hey",
    "~/.mozilla", "~/.config/mozilla", "~/.librewolf", "~/.config/librewolf",
    "~/.config/chromium", "~/.config/BraveSoftware", "~/.config/google-chrome", "~/.config/microsoft-edge",
    "~/.zen", "~/.config/zen",
    "~/.claude", "~/.codex", "~/.local/share/omamove", "~/.config/omamove",
]
SECRET_NAMES = [
    ".env", ".env.*", "*.env", "*.pem", "*.key", "*.p12", "*.pfx", "*.kdbx", "*.gpg", "*.asc",
    "id_rsa*", "id_ed25519*", "id_ecdsa*", "id_dsa*", ".netrc", ".pgpass", ".git-credentials",
    "credentials", "credentials.*", "*credential*", "*token*", "*secret*", "*.keyring",
    "auth.json", "hosts.yml",
]
SECRET_CONTENT = re.compile(
    rb"-----BEGIN [A-Z ]*PRIVATE KEY-----"
    rb"|\bgh[pousr]_[A-Za-z0-9]{30,}"
    rb"|\bgithub_pat_[A-Za-z0-9_]{30,}"
    rb"|\bxox[abprs]-[A-Za-z0-9-]{10,}"
    rb"|\bAKIA[0-9A-Z]{16}\b"
    rb"|\bsk-ant-[A-Za-z0-9_-]{20,}"
    rb"|\bsk-[A-Za-z0-9]{40,}"
    rb"|\bsk-proj-[A-Za-z0-9_-]{20,}"
    rb"|\b[sr]k_live_[A-Za-z0-9]{16,}"
    rb"|\bglpat-[A-Za-z0-9_-]{16,}"
    rb"|\bAIza[0-9A-Za-z_-]{30,}"
    rb"|\bhf_[A-Za-z0-9]{30,}"
    rb"|\bnpm_[A-Za-z0-9]{30,}"
    rb"|\btskey-[A-Za-z0-9-]{16,}"
    rb"|[a-z][a-z0-9+.-]*://[^/\s:@'\"]+:[^/\s:@'\"]{3,}@"                                  # scheme://user:password@host
    # NAME_TOKEN=value, export API_KEY="value", set -x SECRET value ... with a real value, not a $reference
    rb"|(?im:^)\s*(?:export\s+|set\s+-\w+\s+|setenv\s+)?\w*(?i:TOKEN|SECRET|PASSWORD|PASSWD|API_?KEY|ACCESS_KEY|PRIVATE_KEY)\w*[= \t]+[\"']?[^\s\"'$]{8,}"
)
SECRET_KEY = re.compile(r"token|secret|passw(or)?d|api[-_]?key|credential|bearer|private[-_]?key|auth|cookie|session|webhook|\bpat\b", re.I)

# Places that run code on their own, or that Omarchy and omamove manage themselves. A setup may put
# config in your home folder, but never here, even when asked to with extra_files.
CODE_DIRS = [
    "~/.config/omarchy/plugins", "~/.config/omarchy/hooks", "~/.config/omarchy/bar", "~/.config/omarchy/extensions",
    "~/.config/autostart", "~/.config/systemd", "~/.config/environment.d",
    "~/.local/bin", "~/.local/share/applications", "~/.local/share/mise", "~/.local/share/omarchy", "~/.local/state/omarchy",
]
CODE_FILES = ["~/.config/omarchy/shell.json", "~/.pam_environment"]
CODE_NAMES = ["*-flags.conf"]

# Packages every computer already has the right version of for its own hardware,
# plus Omarchy's own packages and the base system. They stay where they are.
HARDWARE_PACKAGES = [
    "linux", "linux-lts", "linux-zen", "linux-hardened", "linux-headers", "linux-*-headers", "linux-firmware*",
    "*-firmware", "*-ucode", "*-dkms", "mesa", "lib32-mesa", "mesa-utils", "vulkan-radeon", "lib32-vulkan-radeon",
    "vulkan-intel", "lib32-vulkan-intel", "vulkan-nouveau", "lib32-vulkan-nouveau", "vulkan-swrast",
    "xf86-video-*", "xf86-input-*", "nvidia*", "lib32-nvidia*", "libva-*-driver", "intel-media-driver",
    "intel-gmmlib", "intel-compute-runtime", "intel-gpu-tools", "vpl-gpu-rt", "onevpl-*", "libvdpau-va-gl",
    "rocm-*", "hip-runtime-amd", "opencl-amd", "opencl-nvidia", "opencl-rusticl-mesa", "cuda*", "broadcom-wl*",
    "lact", "corectrl", "radeontop", "amdgpu_top", "tlp", "tlp-*", "thermald", "throttled", "thinkfan", "tpacpi-bat",
    "fprintd", "libfprint*", "iio-sensor-proxy", "asusctl", "supergfxctl", "framework-*", "fw-ectool*", "t2-*",
    "apple-*", "asahi-*", "limine*", "grub", "refind", "efibootmgr", "mkinitcpio*", "dracut", "plymouth*",
    "snapper", "btrfs-progs", "cryptsetup", "lvm2", "mdadm", "zram-generator", "power-profiles-daemon",
    "omarchy", "omarchy-*", "base", "sudo",
]

# The config people expect to follow them. Files that do not exist are skipped.
DEFAULT_CONFIG = [
    "~/.bashrc", "~/.config/starship.toml",
    "~/.config/alacritty/alacritty.toml", "~/.config/ghostty/config", "~/.config/kitty/kitty.conf", "~/.config/foot/foot.ini",
    "~/.config/hypr/bindings.lua", "~/.config/hypr/looknfeel.lua", "~/.config/hypr/input.lua",
    "~/.config/hypr/bindings.conf", "~/.config/hypr/looknfeel.conf", "~/.config/hypr/input.conf",
    "~/.config/btop/btop.conf", "~/.config/lazygit/config.yml", "~/.config/fastfetch/config.jsonc",
    "~/.blerc", "~/.config/blesh", "~/.config/fish", "~/.zshrc",
]

# Left behind even inside a folder that moves: fish keeps machine state and exported variables here.
SKIP_FILES = ["~/.config/fish/fish_variables"]

# The choices `omarchy default <what>` accepts. Nothing else is ever passed to it.
DEFAULTS = {
    "browser": ["chromium", "chrome", "brave", "brave-origin", "edge", "firefox", "zen"],
    "terminal": ["alacritty", "foot", "ghostty", "kitty"],
    "editor": ["code", "cursor", "zed", "zeditor", "sublime_text", "subl", "helix", "vim", "emacs", "nvim"],
}
LOGIN_SHELLS = ["bash", "fish", "zsh", "nu"]

# Browsers and their documented way to pre-install extensions from their own store.
# Only extension ids and names are ever read from a profile, never its data.
#
# Chromium family: one small <id>.json per extension in a folder the browser scans at start.
# The first folder whose parent exists is used, so each browser gets its own list.
CHROMIUM_BROWSERS = {
    "chromium": {"cmd": "chromium", "profiles": ["~/.config/chromium"],
                 "dirs": ["/usr/lib/chromium/extensions", "/usr/share/chromium/extensions"]},
    "chrome": {"cmd": "google-chrome-stable", "profiles": ["~/.config/google-chrome"],
               "dirs": ["/opt/google/chrome/extensions", "/usr/share/google-chrome/extensions"]},
    "brave": {"cmd": "brave", "profiles": ["~/.config/BraveSoftware/Brave-Browser"],
              "dirs": ["/opt/brave-bin/extensions", "/opt/brave.com/brave/extensions", "/usr/share/chromium/extensions"]},
    "brave-origin": {"cmd": "brave-origin", "profiles": ["~/.config/BraveSoftware/Brave-Origin"],
                     "dirs": ["/opt/brave-origin-bin/extensions", "/usr/share/chromium/extensions"]},
    "edge": {"cmd": "microsoft-edge-stable", "profiles": ["~/.config/microsoft-edge"],
             "dirs": ["/usr/share/microsoft-edge/extensions"]},
}
STORES = {"chrome": "https://clients2.google.com/service/update2/crx",
          "edge": "https://edge.microsoft.com/extensionwebstorebase/v1/crx"}
EXT_ID_RE = re.compile(r"^[a-p]{32}$")

# Firefox family: an ExtensionSettings entry per add-on in the system policy file. When that file
# does not exist yet it is started from the one shipped beside the browser, because the browser
# reads only one of the two.
FIREFOX_BROWSERS = {
    "firefox": {"cmd": "firefox", "profiles": ["~/.mozilla/firefox", "~/.config/mozilla/firefox"],
                "policy": "/etc/firefox/policies/policies.json",
                "shipped": ["/usr/lib/firefox/distribution/policies.json"]},
    "zen": {"cmd": "zen-browser", "profiles": ["~/.zen", "~/.config/zen"],
            "policy": "/etc/zen/policies/policies.json",
            "shipped": ["/opt/zen-browser-bin/distribution/policies.json"]},
}
ADDON_ID_RE = re.compile(r"^(\{[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\}|[A-Za-z0-9._-]{1,80}@[A-Za-z0-9._-]{1,80})$")
ADDON_URL = "https://addons.mozilla.org/firefox/downloads/latest/{}/latest.xpi"
BROWSERS = {**CHROMIUM_BROWSERS, **FIREFOX_BROWSERS}


def ext_dir(browser):
    dirs = CHROMIUM_BROWSERS[browser]["dirs"]
    return next((d for d in dirs if Path(d).parent.is_dir()), dirs[-1])


def ext_ok(browser, ext, store=None):
    """Is this a well-formed extension entry for this browser?"""
    if browser in CHROMIUM_BROWSERS:
        return isinstance(ext, str) and bool(EXT_ID_RE.match(ext)) and store in STORES
    return browser in FIREFOX_BROWSERS and isinstance(ext, str) and bool(ADDON_ID_RE.match(ext)) and store is None


def read_policy(browser):
    """(the policy document this browser uses now, whether it is the system one). A broken file gives (None, ...)."""
    b = FIREFOX_BROWSERS[browser]
    for path, system in [(b["policy"], True)] + [(p, False) for p in b["shipped"]]:
        if Path(path).is_file():
            try:
                doc = json.loads(Path(path).read_text())
            except (OSError, ValueError):
                return None, system
            return (doc if isinstance(doc, dict) and isinstance(doc.get("policies", {}), dict) else None), system
    return {"policies": {}}, False


THEME_RE = re.compile(r"^[a-z0-9_][a-z0-9._+-]{0,99}$")
THEMES_DIR = HOME / ".config/omarchy/themes"
MAX_ALL_THEMES_BYTES = 256 * 1024 * 1024

# Config that describes one computer's hardware; it never moves.
MACHINE_LOCAL = ["~/.config/hypr/monitors.lua", "~/.config/hypr/monitors.conf"]


def shell_path(name):
    """Where a login shell lives, if this computer lists it in /etc/shells."""
    try:
        listed = [line.strip() for line in Path("/etc/shells").read_text().splitlines()]
    except OSError:
        return None
    for path in (f"/usr/bin/{name}", f"/bin/{name}"):
        if path in listed and os.access(path, os.X_OK):
            return path
    return None


def is_hardware(name):
    return any(fnmatch.fnmatch(name, pat) for pat in HARDWARE_PACKAGES)


def secret_reason(path):
    """Why this home path must never move, or None."""
    p = Path(os.path.normpath(str(expand(path))))
    for d in SECRET_DIRS:
        root = expand(d)
        if p == root or root in p.parents:
            return f"inside {d}"
    for pat in SECRET_NAMES:
        if fnmatch.fnmatch(p.name.lower(), pat):
            return f"name matches {pat}"
    return None


def code_reason(path):
    """Why a setup may never write this home path, or None."""
    p = Path(os.path.normpath(str(expand(path))))
    for d in CODE_DIRS:
        root = expand(d)
        if p == root or root in p.parents:
            return f"inside {d}, which runs code or belongs to Omarchy"
    if any(p == expand(f) for f in CODE_FILES) or (p.parent == expand("~/.config") and any(fnmatch.fnmatch(p.name, n) for n in CODE_NAMES)):
        return "a file Omarchy manages itself"
    return None


def real_path(path):
    """Where a write to this path would really land, following every symlink on the way."""
    p = Path(path)
    return (p.resolve() if p.is_symlink() else p.parent.resolve() / p.name)


def is_default_config(shown):
    """Is this ~/path one of the config files omamove moves without being asked?"""
    return any(shown == d or shown.startswith(d + "/") for d in DEFAULT_CONFIG)


def secret_content(data):
    return "looks like it holds a private key or access token" if SECRET_CONTENT.search(data) else None


def scrub(obj):
    """A JSON value with token-like keys removed."""
    if isinstance(obj, dict):
        return {k: scrub(v) for k, v in obj.items() if not SECRET_KEY.search(str(k))}
    if isinstance(obj, list):
        return [scrub(v) for v in obj]
    return obj


def restore(base, local):
    """`base` with this computer's own token-like values from `local` put back in place."""
    if isinstance(base, dict) and isinstance(local, dict):
        out = {k: restore(v, local.get(k)) for k, v in base.items()}
        for k, v in local.items():
            if k not in base and SECRET_KEY.search(str(k)):
                out[k] = v
        return out
    return base


# ------------------------------------------------------------------ options

def load_options():
    """Optional ~/.config/omamove/options.toml on the sending computer. Nothing needs it."""
    if not OPTIONS_FILE.is_file():
        return {"extra_files": [], "skip_packages": [], "include_hardware": False}
    try:
        d = tomllib.loads(OPTIONS_FILE.read_text())
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise Fail(f"cannot read {collapse(OPTIONS_FILE)}: {e}")
    out = {"include_hardware": d.get("include_hardware") is True}
    for key in ("extra_files", "skip_packages"):
        v = d.get(key, [])
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            raise Fail(f"{collapse(OPTIONS_FILE)}: {key} must be a list of strings")
        out[key] = v
    return out


def write_json(path, obj, mode=0o600):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, sort_keys=True) + "\n")
    tmp.chmod(mode)
    os.replace(tmp, path)
