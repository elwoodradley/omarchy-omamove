"""Look at this computer, and describe its setup so another one can match it."""

import json
import os
import tempfile
import subprocess
import re
import stat
from datetime import datetime, timezone
from pathlib import Path

from . import util
from .util import Fail, collapse, expand, run

BAR_SECTIONS = ("left", "centerBegin", "center", "centerEnd", "right", "tray")
URL_OK = lambda u: isinstance(u, str) and 0 < len(u) <= 500 and not u.startswith("-") and all(c.isprintable() and not c.isspace() for c in u)


def bar_state(obj):
    """The part of shell.json that says which widgets and plugins are on, and where."""
    bar = obj.get("bar") if isinstance(obj.get("bar"), dict) else {}
    layout = bar.get("layout") if isinstance(bar.get("layout"), dict) else {}
    entries = lambda v: [e for e in v if isinstance(e, dict) and isinstance(e.get("id"), str)] if isinstance(v, list) else []
    return {
        "layout": {s: entries(layout[s]) for s in BAR_SECTIONS if isinstance(layout.get(s), list)},
        "plugins": entries(obj.get("plugins")),
        "disabledPlugins": [e for e in obj.get("disabledPlugins", []) if isinstance(e, str)]
                           if isinstance(obj.get("disabledPlugins"), list) else [],
    }


def bar_filter(state, known):
    """Drop widgets and plugins this computer does not have."""
    return {
        "layout": {s: [e for e in entries if e["id"] in known] for s, entries in state["layout"].items()},
        "plugins": [e for e in state["plugins"] if e["id"] in known],
        "disabledPlugins": [e for e in state["disabledPlugins"] if e in known],
    }


# Settings the bar itself turns into a command, a QML file or a click action. They never travel.
BAR_UNSAFE = re.compile(r"^(type|exec|source|interval|on[A-Z_].*)$|command|script|cmd", re.I)


def bar_entry(e):
    """One bar entry as it may travel: Omarchy's own widgets keep their plain settings; any other widget is only named."""
    if not e["id"].startswith("omarchy."):
        return {"id": e["id"]}
    return {k: v for k, v in e.items() if k == "id" or not BAR_UNSAFE.search(str(k))}


def bar_safe(state):
    return {"layout": {s: [bar_entry(e) for e in entries] for s, entries in state["layout"].items()},
            "plugins": [bar_entry(e) for e in state["plugins"]],
            "disabledPlugins": list(state["disabledPlugins"])}


def bar_canon(state):
    return json.dumps(util.scrub(bar_safe(state)), sort_keys=True)


def read_file(path, limit=util.MAX_FILE_BYTES):
    """Bytes of a regular file within the size limit, 'unreadable', or None when absent."""
    try:
        st = os.stat(path)
        if not stat.S_ISREG(st.st_mode) or st.st_size > limit:
            return "unreadable"
        with open(path, "rb") as fh:
            return fh.read(limit + 1)
    except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
        return None
    except OSError:
        return "unreadable"


def file_mode(path):
    try:
        return stat.S_IMODE(os.stat(path).st_mode) & 0o777
    except OSError:
        return None


def stock_path(path):
    """Where Omarchy ships its own default for this home path, or None."""
    shown = collapse(path)
    if not shown.startswith("~/.config/") or ".." in Path(shown).parts:
        return None
    return Path(os.environ.get("OMARCHY_PATH") or "/usr/share/omarchy") / "config" / shown[len("~/.config/"):]


def merge_config(yours, base, stock):
    """Carry the changes someone made to an Omarchy default onto a newer default.

    yours: their file. base: the default they started from. stock: this computer's default.
    Returns (bytes, how): how is "same" (the default did not change, their file is used as it is),
    "clean" (their changes applied to the new default), "yours" (both changed the same lines; theirs win
    there) or "whole" (could not merge; their file is used as it is).
    """
    if base == stock:
        return yours, "same"
    try:
        for data in (yours, base, stock):
            data.decode("utf-8")
    except UnicodeDecodeError:
        return yours, "whole"
    with tempfile.TemporaryDirectory() as tmp:
        names = []
        for name, data in (("yours", yours), ("base", base), ("stock", stock)):
            (Path(tmp) / name).write_bytes(data)
            names.append(str(Path(tmp) / name))
        try:
            p = subprocess.run(["git", "merge-file", "-p"] + names, capture_output=True, timeout=30, env=util._env())
            if p.returncode == 0:
                return p.stdout, "clean"
            if 0 < p.returncode < 128:
                p = subprocess.run(["git", "merge-file", "-p", "--ours"] + names, capture_output=True, timeout=30, env=util._env())
                if p.returncode == 0:
                    return p.stdout, "yours"
        except (OSError, subprocess.TimeoutExpired):
            pass
    return yours, "whole"


def _git_url(folder):
    c, o, _ = run(["git", "-C", str(folder), "remote", "get-url", "origin"])
    url = re.sub(r"^(https?://)[^/@]+@", r"\1", o.strip()) if c == 0 else ""
    return url if URL_OK(url) else None


def _chromium_extensions(browser):
    out = {}
    for root in map(expand, util.CHROMIUM_BROWSERS[browser]["profiles"]):
        for ext in sorted(root.glob("*/Extensions/*")) if root.is_dir() else []:
            if not util.EXT_ID_RE.match(ext.name) or ext.name in out:
                continue
            for mf in sorted(ext.glob("*/manifest.json"), reverse=True)[:1]:
                try:
                    m = json.loads(mf.read_text(errors="replace")[:2_000_000])
                except (OSError, ValueError):
                    continue
                store = next((k for k, u in util.STORES.items() if isinstance(m, dict) and str(m.get("update_url", "")).startswith(u)), None)
                if store:
                    name = str(m.get("short_name") or m.get("name") or "")
                    out[ext.name] = {"title": "" if name.startswith("__MSG_") else util.clean(name, 60), "store": store}
    return out


def _firefox_extensions(browser):
    """Add-ons the person installed from addons.mozilla.org: not built-in ones, themes, or ones put there by a policy."""
    out = {}
    for root in map(expand, util.FIREFOX_BROWSERS[browser]["profiles"]):
        for f in sorted(root.glob("*/extensions.json")) if root.is_dir() else []:
            try:
                addons = json.loads(f.read_text(errors="replace")[:20_000_000]).get("addons", [])
            except (OSError, ValueError, AttributeError):
                continue
            for a in addons if isinstance(addons, list) else []:
                if (isinstance(a, dict) and a.get("type") == "extension" and a.get("location") == "app-profile"
                        and a.get("signedState") == 2 and str(a.get("sourceURI", "")).startswith("https://addons.mozilla.org/")
                        and util.ADDON_ID_RE.match(str(a.get("id", ""))) and a["id"] not in out):
                    name = a.get("defaultLocale", {}).get("name", "") if isinstance(a.get("defaultLocale"), dict) else ""
                    out[a["id"]] = {"title": util.clean(str(name), 60)}
    return out


class Local:
    """Lazy, cached view of this computer. Tests replace the probes."""

    def __init__(self):
        self._cache = {}

    def _once(self, key, fn):
        if key not in self._cache:
            self._cache[key] = fn()
        return self._cache[key]

    def omarchy_version(self):
        return self._once("ver", lambda: run(["omarchy", "version"])[1].strip())

    def theme(self):
        return self._once("theme", lambda: run(["omarchy", "theme", "current"])[1].strip())

    def font(self):
        return self._once("font", lambda: run(["omarchy", "font", "current"])[1].strip())

    def theme_dir(self):
        """The current theme's folder when it is user-installed, else None (stock themes ship with Omarchy)."""
        try:
            slug = (util.HOME / ".local/state/omarchy/current/theme.name").read_text().strip()
        except OSError:
            return None
        d = util.HOME / ".config/omarchy/themes" / slug
        return d if re.fullmatch(r"[A-Za-z0-9._-]{1,100}", slug) and d.is_dir() and not d.is_symlink() else None

    def user_themes(self):
        """{folder name: git address or None} for every theme installed in the home folder."""
        def probe():
            out = {}
            for d in sorted(util.THEMES_DIR.iterdir()) if util.THEMES_DIR.is_dir() else []:
                if d.is_dir() and not d.is_symlink() and util.THEME_RE.match(d.name):
                    out[d.name] = _git_url(d) if (d / ".git").exists() else None
            return out
        return self._once("user_themes", probe)

    def has_theme_dir(self, slug):
        stock = Path(os.environ.get("OMARCHY_PATH") or "/usr/share/omarchy") / "themes" / slug
        return (util.THEMES_DIR / slug).is_dir() or stock.is_dir()

    def default_app(self, what):
        """Omarchy's default browser, terminal or editor, when it is one Omarchy knows how to set."""
        v = self._once("default." + what, lambda: run(["omarchy", "default", what], timeout=15)[1].strip())
        return v if v in util.DEFAULTS[what] else ""

    def login_shell(self):
        def probe():
            try:
                import pwd
                return Path(pwd.getpwuid(os.getuid()).pw_shell).name
            except (KeyError, OSError):
                return ""
        return self._once("login_shell", probe)

    def extensions(self, browser):
        """{id: {"title", "store"}} of the store extensions installed in this browser. Reads ids and names only."""
        return self._once("ext." + browser, lambda: (_chromium_extensions if browser in util.CHROMIUM_BROWSERS
                                                     else _firefox_extensions)(browser))

    def extension_listed(self, browser, ext):
        """Already installed in this browser here, or already named for it."""
        if ext in self.extensions(browser):
            return True
        if browser in util.CHROMIUM_BROWSERS:
            return any((Path(d) / f"{ext}.json").is_file() for d in util.CHROMIUM_BROWSERS[browser]["dirs"])
        doc, _ = util.read_policy(browser)
        settings = (doc or {}).get("policies", {}).get("ExtensionSettings")
        return isinstance(settings, dict) and ext in settings

    def has_theme(self, name):
        slug = name.lower().replace(" ", "-")
        if not re.fullmatch(r"[a-z0-9._-]{1,100}", slug):
            return False
        stock = Path(os.environ.get("OMARCHY_PATH") or "/usr/share/omarchy") / "themes" / slug
        return (util.HOME / ".config/omarchy/themes" / slug).is_dir() or stock.is_dir()

    def shell_obj(self):
        """Parsed shell.json, or None when it is missing or not JSON."""
        try:
            obj = json.loads(util.SHELL_JSON.read_text())
        except (OSError, ValueError):
            return None
        return obj if isinstance(obj, dict) else None

    def plugins(self):
        """{id: {enabled, first_party, url}} for every plugin Omarchy knows here."""
        def probe():
            code, out, _ = run(["omarchy", "plugin", "list", "--json"])
            try:
                rows = json.loads(out) if code == 0 else []
            except ValueError:
                rows = []
            found = {}
            for r in rows if isinstance(rows, list) else []:
                pid = r.get("id") if isinstance(r, dict) else None
                if not isinstance(pid, str) or not util.PLUGIN_ID_RE.match(pid):
                    continue
                first = bool(r.get("firstParty"))
                d = util.PLUGINS_DIR / pid
                url = _git_url(d) if not first and (d / ".git").exists() else None
                found[pid] = {"enabled": bool(r.get("enabled")), "first_party": first, "url": url}
            return found
        return self._once("plugins", probe)

    def _pkgs(self, key, args):
        return self._once(key, lambda: set(run(["pacman"] + args)[1].split()))

    def installed(self):
        return self._pkgs("installed", ["-Qq"])

    def explicit_repo(self):
        return self._pkgs("qen", ["-Qqen"])

    def explicit_aur(self):
        return self._pkgs("qem", ["-Qqem"])

    def in_repos(self):
        return self._pkgs("sl", ["-Slq"])

    def default_pkgs(self):
        """Everything Omarchy itself installs on some computer: its default set and every list its installer ships."""
        def probe():
            names = set(run(["omarchy-pkg-defaults"])[1].split())
            lists = Path(os.environ.get("OMARCHY_PATH") or "/usr/share/omarchy") / "install"
            for f in sorted(lists.glob("*.packages")):
                try:
                    names |= {line.split("#", 1)[0].strip() for line in f.read_text().splitlines()} - {""}
                except OSError:
                    pass
            return names
        return self._once("defaults", probe)

    def kernel_pkgs(self):
        """Installed kernels, whatever they are called, and their headers."""
        def probe():
            images = [str(p) for p in Path("/usr/lib/modules").glob("*/vmlinuz")]
            names = set(run(["pacman", "-Qqo"] + images)[1].split()) if images else set()
            return names | {n + "-headers" for n in names}
        return self._once("kernels", probe)

    def file_bytes(self, item):
        return read_file(expand(item["path"]), util.MAX_ASSET_BYTES)


# ------------------------------------------------------------------- capture

def build_setup(local, options=None):
    """Returns (manifest dict, {store path: bytes}, [notes])."""
    options = options or {"extra_files": [], "skip_packages": [], "include_hardware": False}
    items, files, notes, untouched = [], {}, [], []

    def add(section, name, kind, **payload):
        items.append({"key": f"{section}:{name}", "section": section, "name": name, "kind": kind, **payload})

    def add_file(section, path, limit=util.MAX_FILE_BYTES):
        shown = collapse(path)
        why = util.secret_reason(path) or util.secret_reason(Path(path).resolve())
        if why:
            notes.append(f"{shown}: {why}; secrets never move")
            return
        if util.code_reason(path):
            notes.append(f"{shown}: {util.code_reason(path)}; left out")
            return
        data = read_file(path, limit)
        if data is None:
            return
        if data == "unreadable":
            notes.append(f"{shown}: not a readable file under {limit // (1024 * 1024)} MiB; left out")
            return
        if util.secret_content(data):
            notes.append(f"{shown}: {util.secret_content(data)}; left out")
            return
        extra = {}
        stock = stock_path(path) if section == "config" else None
        base = read_file(stock) if stock else None
        if isinstance(base, bytes):
            if base == data:
                untouched.append(shown)        # never changed from Omarchy's default: the new computer keeps its own, newer one
                return
            files["base/home/" + shown[2:]] = base
            extra = {"base": "base/home/" + shown[2:], "base_sha256": util.sha256(base)}
        store = "files/home/" + shown[2:]
        files[store] = data
        add(section, shown, "file", path=shown, store=store, sha256=util.sha256(data), mode=file_mode(path) or 0o644, **extra)

    # look: theme, font, bar
    theme_dir = local.theme_dir()
    if local.theme():
        url = _git_url(theme_dir) if theme_dir and (theme_dir / ".git").exists() else None
        add("omarchy", "theme", "theme", value=local.theme(), **({"url": url} if url else {}))
    if local.font():
        add("omarchy", "font", "font", value=local.font())
    shell = local.shell_obj()
    if shell is not None:
        add("omarchy", "bar", "bar", data=util.scrub(bar_safe(bar_state(shell))))
    for what in ("browser", "terminal", "editor"):
        if local.default_app(what):
            add("omarchy", what, "default", value=local.default_app(what))
    if local.login_shell() in util.LOGIN_SHELLS:
        add("omarchy", "shell", "shell", value=local.login_shell())

    # every theme you installed: ones from git are fetched again from the same place, the rest move as files
    current = theme_dir.name if theme_dir else ""
    slugs = sorted(local.user_themes(), key=lambda s: (s != current, s))       # the one in use first, in case of a size limit
    all_bytes, left = 0, 0
    for slug in slugs:
        url = local.user_themes()[slug]
        if url:
            add("omarchy", slug, "theme.git", url=url)
            continue
        found = sorted(p for p in (util.THEMES_DIR / slug).rglob("*") if p.is_file() and not p.is_symlink()
                       and ".git" not in p.relative_to(util.THEMES_DIR).parts)[: util.MAX_DIR_FILES]
        size = sum(p.stat().st_size for p in found)
        if size > util.MAX_THEME_BYTES or all_bytes + size > util.MAX_ALL_THEMES_BYTES:
            left += 1
            continue
        all_bytes += size
        for f in found:
            add_file("omarchy", f, util.MAX_ASSET_BYTES)
    if left:
        notes.append(f"{left} themes are too large to send and stay here")

    # plugins: third-party ones by git URL; which built-in ones are on is part of the bar
    off = 0
    for pid, p in sorted(local.plugins().items()):
        if p["first_party"] or pid == util.PLUGIN_ID:      # the new computer already has omamove: it is receiving with it
            continue
        if not p["enabled"]:                               # turned off here, so not wanted there
            off += 1
            continue
        if not p["url"]:
            notes.append(f"plugin {pid} has no git address; it cannot be installed elsewhere")
            continue
        add("plugins", pid, "plugin", url=p["url"], enabled=p["enabled"])

    if off:
        notes.append(f"{off} plugin{'s' if off != 1 else ''} you turned off stay{'s' if off == 1 else ''} here")

    # apps: what you installed, minus Omarchy's own and anything tied to this hardware
    skip = set(options["skip_packages"]) | local.default_pkgs()
    kept_here = 0
    for section, kind, names in (("packages.repo", "pkg.repo", local.explicit_repo()), ("packages.aur", "pkg.aur", local.explicit_aur())):
        for name in sorted(names - skip):
            if not util.PKG_RE.match(name):
                continue
            if (util.is_hardware(name) or name in local.kernel_pkgs()) and not options["include_hardware"]:
                kept_here += 1
                continue
            add(section, name, kind)
    if kept_here:
        notes.append(f"{kept_here} hardware packages (drivers, kernel, firmware) stay on this computer")

    # browser extensions: the list only; the browser fetches each one fresh from its store
    for browser in util.BROWSERS:
        for ext, info in sorted(local.extensions(browser).items()):
            add("extensions", f"{browser}/{ext}", "extension", browser=browser, id=ext, **info)

    # config
    for raw in [p for p in util.DEFAULT_CONFIG if p not in options["extra_files"]] + options["extra_files"]:
        root = expand(raw)
        if not raw.startswith("~/") or ".." in Path(raw).parts or not util.inside(root, util.HOME):
            notes.append(f"{raw}: only files under your home can move; left out")
            continue
        found = sorted(p for p in root.rglob("*") if p.is_file())[: util.MAX_DIR_FILES] if root.is_dir() else [root]
        for f in found:
            if collapse(f) in util.SKIP_FILES:
                continue
            if collapse(f) in util.MACHINE_LOCAL:
                notes.append(f"{collapse(f)}: describes this computer's screens; left out")
                continue
            add_file("config", f)

    if untouched:
        notes.append(f"{len(untouched)} config files you never changed stay as Omarchy ships them on the new computer")

    manifest = {
        "schema": 1,
        "from": util.machine_name(),
        "omarchy": local.omarchy_version(),
        "captured": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "items": items,
    }
    return manifest, files, notes


# ------------------------------------------------------------------- loading

def _valid_item(it, src):
    """Why an entry from another computer is refused, or None. A setup is never trusted as-is."""
    if not isinstance(it, dict):
        return "not an object"
    section, name, kind = it.get("section"), it.get("name"), it.get("kind")
    if section not in util.SECTIONS or not isinstance(name, str) or not name or len(name) > 400:
        return "bad section or name"
    if it.get("key") != f"{section}:{name}":
        return "key does not match section and name"
    if kind in ("theme", "font"):
        if section != "omarchy" or name != kind:
            return "misplaced"
        if "url" in it and (kind != "theme" or not URL_OK(it["url"])):
            return "bad theme address"
        v = it.get("value")
        return None if isinstance(v, str) and v and len(v) < 200 and not v.startswith("-") and v.isprintable() else "bad value"
    if kind == "theme.git":
        return None if section == "omarchy" and util.THEME_RE.match(name) and URL_OK(it.get("url")) else "bad theme entry"
    if kind == "default":
        return None if section == "omarchy" and name in util.DEFAULTS and it.get("value") in util.DEFAULTS[name] else "bad default app"
    if kind == "shell":
        return None if section == "omarchy" and name == "shell" and it.get("value") in util.LOGIN_SHELLS else "bad shell"
    if kind == "extension":
        b, ext, title = it.get("browser"), it.get("id"), it.get("title")
        ok = (section == "extensions" and b in util.BROWSERS and util.ext_ok(b, ext, it.get("store"))
              and name == f"{b}/{ext}" and isinstance(title, str) and len(title) <= 60 and title.isprintable())
        return None if ok else "bad browser extension"
    if kind == "bar":
        d = it.get("data")
        if section != "omarchy" or name != "bar" or not isinstance(d, dict) or len(json.dumps(d)) > 300000:
            return "bad bar layout"
        layout, plugins, off = d.get("layout"), d.get("plugins"), d.get("disabledPlugins")
        entry_ok = lambda e: isinstance(e, dict) and isinstance(e.get("id"), str) and bool(util.PLUGIN_ID_RE.match(e["id"]))
        if (not isinstance(layout, dict) or any(s not in BAR_SECTIONS or not isinstance(v, list) or not all(map(entry_ok, v))
                                                for s, v in layout.items())
                or not isinstance(plugins, list) or not all(map(entry_ok, plugins))
                or not isinstance(off, list) or not all(isinstance(e, str) and util.PLUGIN_ID_RE.match(e) for e in off)):
            return "bad bar layout"
        return None
    if kind == "plugin":
        if section != "plugins" or not util.PLUGIN_ID_RE.match(name) or ".." in name or name.startswith("omarchy."):
            return "bad plugin id"
        return None if URL_OK(it.get("url")) and isinstance(it.get("enabled"), bool) else "bad plugin entry"
    if kind in ("pkg.repo", "pkg.aur"):
        return None if section == "packages." + kind[4:] and util.PKG_RE.match(name) else "bad package name"
    if kind == "file":
        path, store = it.get("path"), it.get("store")
        if section not in ("omarchy", "config") or not isinstance(path, str) or path != name or not isinstance(store, str):
            return "bad file entry"
        if not isinstance(it.get("sha256"), str) or not isinstance(it.get("mode"), int) or isinstance(it.get("mode"), bool):
            return "bad file entry"
        sp = Path(src) / store
        if (".." in Path(store).parts or not store.startswith("files/home/") or sp.is_symlink()
                or not sp.is_file() or not util.inside(sp, Path(src) / "files")):
            return "stored copy missing or outside the setup"
        if not path.startswith("~/") or ".." in Path(path).parts or store != "files/home/" + path[2:]:
            return "not a plain path under your home"
        if section == "omarchy" and not path.startswith("~/.config/omarchy/themes/"):
            return "not a theme file"
        if "base" in it:
            base, bp = it.get("base"), Path(src) / str(it.get("base"))
            if (section != "config" or base != "base/home/" + path[2:] or bp.is_symlink() or not bp.is_file()
                    or not util.inside(bp, Path(src) / "base") or not isinstance(it.get("base_sha256"), str)):
                return "bad merge base"
        why = util.secret_reason(expand(path)) or util.secret_reason(util.real_path(expand(path)))
        if why:
            return f"secret path ({why})"
        return util.code_reason(expand(path)) or util.code_reason(util.real_path(expand(path)))
    return "unknown kind"


def _merge_item(it, src):
    """If this computer's Omarchy ships a different default than the sender started from, merge onto it."""
    stock = stock_path(expand(it["path"])) if "base" in it else None
    new = read_file(stock) if stock else None
    yours, base = read_file(src / it["store"]), read_file(src / it["base"]) if "base" in it else None
    if not (isinstance(new, bytes) and isinstance(yours, bytes) and isinstance(base, bytes)):
        return
    if util.sha256(yours) != it["sha256"] or util.sha256(base) != it["base_sha256"]:
        return
    merged, how = merge_config(yours, base, new)
    it["merge"] = how
    if how in ("clean", "yours") and not util.secret_content(merged):
        out = src / "merged/home" / it["path"][2:]
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(merged)
        it["store"], it["sha256"] = "merged/home/" + it["path"][2:], util.sha256(merged)


def load_setup(src):
    """Read and vet a setup folder. Entries that fail a check are dropped with a warning."""
    f = Path(src) / "setup.json"
    try:
        m = json.loads(f.read_text())
    except (OSError, ValueError):
        raise Fail("that is not an omamove setup")
    if not isinstance(m, dict) or m.get("schema") != 1 or not isinstance(m.get("items"), list):
        raise Fail("that setup was made by a newer omamove; update the plugin on this computer")
    good, seen = [], set()
    for it in m["items"][:20000]:
        why = _valid_item(it, src)
        if why or it["key"] in seen:
            util.warn(f"left out {util.clean(it.get('key') if isinstance(it, dict) else it, 80)}: {why or 'duplicate'}")
            continue
        seen.add(it["key"])
        if it["kind"] == "file":
            it["mode"] = it["mode"] & 0o755           # never group- or world-writable, never setuid
            _merge_item(it, Path(src))
        if it["kind"] == "bar":
            it["data"] = bar_safe(bar_state({"bar": {"layout": it["data"]["layout"]}, "plugins": it["data"]["plugins"],
                                             "disabledPlugins": it["data"]["disabledPlugins"]}))
        good.append(it)
    return {
        "items": good,
        "from": m["from"] if util.NAME_RE.match(str(m.get("from", ""))) else "another-computer",
        "omarchy": util.clean(m.get("omarchy", ""), 40),
        "captured": util.clean(m.get("captured", ""), 40),
    }
