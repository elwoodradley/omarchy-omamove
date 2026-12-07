"""Make this computer match a setup, keeping a backup and a journal so it can be undone."""

import json
import os
import tempfile
from datetime import datetime
from pathlib import Path

from . import capture, progress, util
from .capture import read_file
from .util import call, collapse, paint, run, say


def _write_home(data, dest, mode):
    """Write a file under the home folder, atomically. Never follows a path out of it, never into a secret place."""
    dest = util.real_path(dest)              # a symlinked folder on the way must not lead somewhere it should not
    if not util.inside(dest.parent, util.HOME) or util.secret_reason(dest):
        return False
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=".omamove-")
    except OSError:
        return False
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, dest)
        return True
    except OSError:
        if os.path.exists(tmp):
            os.unlink(tmp)
        return False


def _drop_outside_links(folder):
    """A fetched theme may not contain links that point out of its own folder."""
    root = folder.resolve()
    for p in list(folder.rglob("*")):
        if p.is_symlink():
            try:
                p.resolve().relative_to(root)
            except (ValueError, OSError):
                p.unlink(missing_ok=True)


class Run:
    def __init__(self, src, local, setup):
        self.src, self.local = Path(src), local
        self.stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.dir = util.BACKUP_DIR / self.stamp
        (self.dir / "files").mkdir(parents=True, exist_ok=True)
        self.journal = {"when": self.stamp, "from": setup.get("from", ""), "actions": []}
        self.failed = []
        self.theme_files = 0
        self.theme_names = set()
        self._n = 0

    def log(self, **action):
        self.journal["actions"].append(action)
        util.write_json(self.dir / "journal.json", self.journal)

    def step(self, label, ok):
        say((paint("  ✓ ", "green") if ok else paint("  ✗ ", "red")) + util.clean(label))
        if not ok:
            self.failed.append(label)
        return ok

    def _backup(self, existing):
        self._n += 1
        name = f"files/{self._n:04d}"
        (self.dir / name).write_bytes(existing)
        (self.dir / name).chmod(0o600)
        return name

    def packages(self, names, aur):
        if not names:
            return
        tool = ["yay", "-S", "--needed", "--"] if aur else ["sudo", "pacman", "-S", "--needed", "--"]
        say(paint(f"\nInstalling {len(names)} {'AUR ' if aur else ''}apps", "bold"))
        ok = call(tool + names) == 0
        installed = set(run(["pacman", "-Qq"])[1].split())
        done = [n for n in names if n in installed]
        if done:
            self.log(type="pkg", aur=aur, names=done)
        self.step(f"{len(done)} of {len(names)} {'AUR ' if aur else ''}apps installed", ok and len(done) == len(names))

    def plugin(self, res):
        # Always through `omarchy plugin add`, without --yes, so Omarchy's own
        # third-party warning is shown on this computer too.
        item, pid = res["item"], res["name"]
        ok = (call(["omarchy", "plugin", "add", item["url"]] + (["--enable"] if item["enabled"] else [])) == 0
              and (util.PLUGINS_DIR / pid).is_dir())
        if ok:
            self.log(type="plugin", id=pid)
        self.step(f"plugin {pid}", ok)

    def file(self, res):
        item = res["item"]
        dest = util.expand(item["path"])
        if util.code_reason(util.real_path(dest)) or util.secret_reason(util.real_path(dest)):
            return self.step(item["path"] + " (it leads somewhere a setup may not write)", False)
        data = read_file(self.src / item["store"], util.MAX_ASSET_BYTES)
        if not isinstance(data, bytes) or util.sha256(data) != item["sha256"]:
            return self.step(item["path"] + " (the copy in the setup is damaged)", False)
        existing = read_file(dest, util.MAX_ASSET_BYTES)
        if existing == "unreadable":
            return self.step(item["path"] + " (cannot read the file here to back it up)", False)
        backup = self._backup(existing) if existing is not None else None
        old_mode = capture.file_mode(dest)
        ok = _write_home(data, dest, item["mode"])
        if ok:
            self.log(type="file", path=str(dest), backup=backup, mode=old_mode)
        if ok and res["section"] == "omarchy":
            self.theme_files += 1          # a theme is many images; one line for all of them, below
            self.theme_names.add(Path(item["path"]).parts[4] if len(Path(item["path"]).parts) > 5 else "")
            return True
        self.step(item["path"], ok)

    def bar(self, res):
        """Same widgets, same places, same plugins on. Everything else in shell.json stays."""
        obj = self.local.shell_obj()
        existing = read_file(util.SHELL_JSON)
        if obj is None or not isinstance(existing, bytes):
            return self.step("bar layout (this computer's bar settings cannot be read)", False)
        known = set(capture.Local().plugins())          # after any plugins this move just added
        want = capture.bar_safe(capture.bar_filter(res["item"]["data"], known))
        have = capture.bar_state(obj)
        # A widget keeps this computer's own token-like settings wherever it ends up on the bar.
        mine = {e["id"]: e for entries in list(have["layout"].values()) + [have["plugins"]] for e in entries}
        # Omarchy's own widgets take the sender's plain settings; any other widget keeps the settings it has here.
        keep = lambda entries: [util.restore(e, mine.get(e["id"])) if e["id"].startswith("omarchy.") else dict(mine.get(e["id"]) or e)
                                for e in entries]
        new = dict(obj)
        new["bar"] = dict(obj["bar"]) if isinstance(obj.get("bar"), dict) else {}
        new["bar"]["layout"] = {section: keep(entries) for section, entries in want["layout"].items()}
        if want["plugins"] or "plugins" in obj:
            new["plugins"] = keep(want["plugins"])
        if want["disabledPlugins"] or "disabledPlugins" in obj:
            new["disabledPlugins"] = want["disabledPlugins"]
        backup = self._backup(existing)
        mode = capture.file_mode(util.SHELL_JSON) or 0o644
        ok = _write_home((json.dumps(new, indent=2, ensure_ascii=False) + "\n").encode(), util.SHELL_JSON, mode)
        if ok:
            self.log(type="file", path=str(util.SHELL_JSON), backup=backup, mode=mode)
        self.step("bar layout", ok)

    def themes(self, todo):
        """Fetch themes from the same git addresses the other computer got them from. None is switched to."""
        jobs = []
        for t in todo:
            slug, url = t["name"], t["item"]["url"]
            dest = util.THEMES_DIR / slug
            if (util.THEME_RE.match(slug) and not dest.exists()
                    and (not util.have("omarchy-git-url-check") or run(["omarchy-git-url-check", url])[0] == 0)):
                jobs.append((slug, url, dest))
            else:
                self.step(f"theme {slug} (its address was refused)", False)
        if not jobs:
            return
        say(paint(f"\nDownloading {len(jobs)} themes", "bold"))
        util.THEMES_DIR.mkdir(parents=True, exist_ok=True)
        for slug, ok in progress.clone_all("Themes", jobs).items():
            if ok:
                _drop_outside_links(util.THEMES_DIR / slug)
                self.log(type="theme", slug=slug)
            else:
                self.failed.append(f"theme {slug}")

    def default(self, res):
        what, value = res["name"], res["item"]["value"]
        before = self.local.default_app(what)
        ok = value in util.DEFAULTS[what] and call(["omarchy", "default", what, "--install", value]) == 0
        if ok:
            self.log(type="default", what=what, previous=before)
        self.step(f"default {what}: {value}", ok)

    def shell(self, res):
        path = util.shell_path(res["item"]["value"])
        before = self.local.login_shell()
        ok = path is not None and call(["sudo", "chsh", "-s", path, util.USER]) == 0
        if ok:
            self.log(type="shell", previous=before)
        self.step(f"login shell: {res['item']['value']}", ok)

    def extensions(self, todo):
        """Name the extensions the way each browser documents; it installs them from its own store on next start."""
        for browser, b in util.BROWSERS.items():
            mine = [t["item"] for t in todo if t["item"]["browser"] == browser]
            if not mine:
                continue
            names = ", ".join(it["title"] or it["id"] for it in mine[:6]) + (" and more" if len(mine) > 6 else "")
            label = f"{len(mine)} {browser} extensions: {names}"
            if not util.have(b["cmd"]):
                self.step(f"{label} ({browser} is not installed here)", False)
                continue
            ok = self._chromium_list(browser, mine) if browser in util.CHROMIUM_BROWSERS else self._firefox_policy(browser, mine)
            self.step(f"{label} (they install when {browser} next starts)" if ok else label, ok)

    def _system_write(self, browser, files):
        """Write files outside the home folder (as root), recording what each held before so undo can put it back."""
        done, ok = [], True
        with tempfile.TemporaryDirectory() as tmp:
            for n, (path, data) in enumerate(files):
                before = _read_system(path)
                if before == data:
                    continue                 # already exactly this: nothing to change, nothing to undo
                src = Path(tmp) / str(n)
                src.write_bytes(data)
                entry = {"path": path, "sha": util.sha256(data), "backup": self._backup(before) if before is not None else None,
                         "mode": (os.stat(path).st_mode & 0o777) if before is not None else None}
                if not system_put(str(src), path, 0o644):
                    ok = False
                    break
                done.append(entry)
        if done:
            self.log(type="system", browser=browser, files=done)
        return ok

    def _chromium_list(self, browser, items):
        folder = util.ext_dir(browser)
        return self._system_write(browser, [(f"{folder}/{it['id']}.json",
                                             (json.dumps({"external_update_url": util.STORES[it["store"]]}) + "\n").encode()) for it in items])

    def _firefox_policy(self, browser, items):
        path = util.FIREFOX_BROWSERS[browser]["policy"]
        doc, _ = util.read_policy(browser)
        if doc is None:
            say(paint(f"    {browser}'s policy file here cannot be read as JSON, so it is left alone", "dim"))
            return False
        policies = doc.setdefault("policies", {})
        settings = policies.setdefault("ExtensionSettings", {})
        if not isinstance(settings, dict):
            return False
        added = [it["id"] for it in items if it["id"] not in settings]
        if not added:
            return True
        for ext in added:
            settings[ext] = {"installation_mode": "normal_installed", "install_url": util.ADDON_URL.format(ext)}
        return self._system_write(browser, [(path, (json.dumps(doc, indent=2) + "\n").encode())])

    def look(self, res):
        item, what = res["item"], res["item"]["kind"]
        before = self.local.theme() if what == "theme" else self.local.font()
        if what == "theme" and not self.local.has_theme(item["value"]):
            if not item.get("url") or call(["omarchy", "theme", "install", item["url"]]) != 0:
                return self.step(f"theme {item['value']} (it could not be installed here)", False)
        ok = call(["omarchy", what, "set", item["value"]]) == 0
        if ok:
            self.log(type="look", what=what, previous=before)
        self.step(f"{what} {item['value']}", ok)


def run_plan(todo, src, local, setup):
    r = Run(src, local, setup)
    by = lambda kind: [t for t in todo if t["item"]["kind"] == kind]
    r.packages([t["name"] for t in by("pkg.repo")], aur=False)
    r.packages([t["name"] for t in by("pkg.aur")], aur=True)
    # look goes last, after a theme's files; default apps and the shell after the apps they name are installed
    r.extensions(by("extension"))
    r.themes(by("theme.git"))
    rest = by("plugin") + by("file") + by("default") + by("shell") + by("bar") + by("theme") + by("font")
    if rest:
        say(paint("\nPlugins, config and look", "bold"))
    for t in rest:
        kind = t["item"]["kind"]
        if kind not in ("file", "plugin") and r.theme_files:
            r.step(f"{len(r.theme_names)} themes copied", True)
            r.theme_files = 0
        {"plugin": r.plugin, "file": r.file, "bar": r.bar, "theme": r.look, "font": r.look,
         "default": r.default, "shell": r.shell}[kind](t)
    if r.theme_files:
        r.step(f"{len(r.theme_names)} themes copied", True)
    r.log(type="end", failed=r.failed)
    return r


# ---------------------------------------------------------------------- undo

def last_journal():
    """The most recent move into this computer that has not been undone: (folder, journal) or (None, None)."""
    if not util.BACKUP_DIR.is_dir():
        return None, None
    for d in sorted(util.BACKUP_DIR.iterdir(), reverse=True):
        try:
            j = json.loads((d / "journal.json").read_text())
        except (OSError, ValueError):
            continue
        if isinstance(j, dict) and not j.get("undone") and any(a.get("type") != "end" for a in j.get("actions", [])):
            return d, j
    return None, None


def _read_system(path):
    try:
        return Path(path).read_bytes() if Path(path).is_file() else None
    except OSError:
        return None


def system_put(src, path, mode):
    """Install one file outside the home folder. Only fixed system tools are run as root, never anything of ours."""
    return call(["sudo", "/usr/bin/install", "-D", "-m", f"{mode:o}", "--", src, path]) == 0


def system_remove(path):
    return call(["sudo", "/usr/bin/rm", "-f", "--", path]) == 0


def _undo_system(d, a):
    """Put browser files outside the home folder back exactly as they were. Returns (failures, files left alone)."""
    bad, left = 0, []
    for f in reversed(a.get("files", [])):
        path, now = f["path"], _read_system(f["path"])
        if now is None and not f.get("backup"):
            continue                         # it was not here before and is not here now
        if now is None or util.sha256(now) != f.get("sha"):
            left.append(path)                # changed since the move: someone else's edits are not ours to throw away
            continue
        if f.get("backup"):
            ok, verb = system_put(str(d / f["backup"]), path, f.get("mode") or 0o644), "put back"
        else:
            ok, verb = system_remove(path), "removed (it was not here before)"
        say((paint("  ✓ ", "green") if ok else paint("  ✗ ", "red")) + f"{path} {verb}")
        bad += 0 if ok else 1
    return bad, left


def undo(d, journal):
    """Put back every file the move changed; say how to reverse the rest. Returns the number of failures."""
    bad, others = 0, []
    for a in reversed(journal["actions"]):
        if a.get("type") == "system":
            failed, left = _undo_system(d, a)
            bad += failed
            if left:
                others.append({"type": "left", "browser": a.get("browser", ""), "paths": left})
            continue
        if a.get("type") != "file":
            if a.get("type") != "end":
                others.append(a)
            continue
        dest = Path(a["path"])
        if a.get("backup"):
            ok = _write_home((d / a["backup"]).read_bytes(), dest, a.get("mode") or 0o644)
            verb = "put back"
        else:
            try:
                if util.inside(dest.parent, util.HOME):
                    dest.unlink(missing_ok=True)
                ok = not dest.exists()
            except OSError:
                ok = False
            verb = "removed (it was not here before)"
        say((paint("  ✓ ", "green") if ok else paint("  ✗ ", "red")) + f"{collapse(dest)} {verb}")
        bad += 0 if ok else 1
    if others:
        say("\nApps, plugins and the look are left as they are. To reverse them yourself:")
        for a in others:
            if a["type"] == "pkg":
                say(f"  {'yay' if a.get('aur') else 'sudo pacman'} -Rns {' '.join(a['names'])}")
            elif a["type"] == "plugin":
                say(f"  omarchy plugin remove {a['id']}")
            elif a["type"] == "look" and a.get("previous"):
                say(f"  omarchy {a['what']} set {json.dumps(a['previous'])}")
            elif a["type"] == "extensions":
                say(f"  sudo rm {' '.join(a['paths'])}   (then remove them inside {a['browser']})")
            elif a["type"] == "policy":
                say(f"  sudoedit {a['path']}   (remove from ExtensionSettings: {', '.join(a['ids'])})")
            elif a["type"] == "left":
                say(f"  {' '.join(a['paths'])}   (changed since the move, so left alone; edit by hand to take the {a['browser']} extensions out)")
            elif a["type"] == "theme":
                say(f"  rm -rf ~/.config/omarchy/themes/{a['slug']}")
            elif a["type"] == "default" and a.get("previous"):
                say(f"  omarchy default {a['what']} {a['previous']}")
            elif a["type"] == "shell" and a.get("previous"):
                say(f"  chsh -s /usr/bin/{a['previous']}")
    if not bad:
        journal["undone"] = True
        util.write_json(d / "journal.json", journal)
    return bad
