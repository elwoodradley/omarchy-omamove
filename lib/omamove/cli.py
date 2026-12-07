"""omamove command line: send this computer's setup, or receive one."""

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from . import apply, capture, facts, pair, plan, progress, review, util
from .util import Fail, call, clean, collapse, paint, say, warn

STAYS = "passwords, SSH keys, logins, browser data (bookmarks, history, extension settings) and your documents"


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def interactive():
    return sys.stdin.isatty() and sys.stdout.isatty()


def confirm(prompt, default=True):
    if not interactive():
        return False
    if util.have("gum"):
        return call(["gum", "confirm", prompt, "--default=" + ("true" if default else "false")]) == 0
    try:
        ans = input(f"{prompt} [{'Y/n' if default else 'y/N'}] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return False
    return default if ans == "" else ans in ("y", "yes")


def ask(prompt, placeholder=""):
    """One line of text from the person, or '' if they cancel."""
    try:
        if util.have("gum"):
            p = subprocess.run(["gum", "input", "--prompt", prompt + " ", "--placeholder", placeholder, "--char-limit", "40"],
                               stdout=subprocess.PIPE, text=True, env=util._env())
            return p.stdout.strip() if p.returncode == 0 else ""
        return input(prompt + " ").strip()
    except (EOFError, KeyboardInterrupt):
        return ""


def mib(n):
    return f"{n / 1048576:.1f} MB"


def link_cli():
    """Make `omamove` available as a command by linking it into ~/.local/bin."""
    target = Path(__file__).resolve().parents[2] / "bin" / "omamove"
    link = util.HOME / ".local/bin/omamove"
    try:
        if link.is_symlink() and link.resolve() == target:
            return
        if not link.exists() and not link.is_symlink():
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(target)
    except OSError:
        pass


# ------------------------------------------------------------------ describe

def theme_of(item):
    """The theme folder a moved theme file belongs to."""
    parts = item["path"].split("/")
    return parts[4] if len(parts) > 5 else ""


def counts(items):
    by = lambda kind: [i for i in items if i["kind"] == kind]
    value = lambda kind: next((i["value"] for i in by(kind)), "")
    themes = {i["name"] for i in by("theme.git")} | {theme_of(i) for i in by("file") if i["section"] == "omarchy"}
    return {"apps": len(by("pkg.repo")) + len(by("pkg.aur")), "plugins": len(by("plugin")),
            "config": len([i for i in by("file") if i["section"] == "config"]),
            "themes": len(themes - {""}), "extensions": len(by("extension")), "defaults": {i["name"]: i["value"] for i in by("default") + by("shell")},
            "theme": value("theme"), "font": value("font"), "bar": bool(by("bar"))}


def describe(c):
    parts = [f"{c['apps']} apps", f"{c['plugins']} plugins"]
    if c["themes"]:
        parts.append(f"{c['themes']} themes")
    if c["theme"]:
        parts.append(f"theme {clean(c['theme'], 40)} in use")
    if c["font"]:
        parts.append(f"font {clean(c['font'], 40)}")
    if c["bar"]:
        parts.append("bar layout")
    parts.append(f"{c['config']} config files")
    if c["extensions"]:
        parts.append(f"{c['extensions']} browser extensions")
    if c["defaults"]:
        parts.append("default " + ", ".join(f"{k} {v}" for k, v in c["defaults"].items()))
    return " · ".join(parts)


def remember(name, relation, their_facts):
    """Keep a card for a computer this one sent to or received from. Local only."""
    if util.NAME_RE.match(name):
        util.write_json(util.MACHINES_DIR / f"{name}.json",
                        {"name": name, "relation": relation, "when": now(), "facts": facts.sanitize(their_facts)})


def known_machines():
    out = []
    for f in sorted(util.MACHINES_DIR.glob("*.json"))[:50] if util.MACHINES_DIR.is_dir() else []:
        try:
            m = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(m, dict) and util.NAME_RE.match(str(m.get("name", ""))) and m.get("relation") in ("sent", "received"):
            out.append({"name": m["name"], "relation": m["relation"], "when": clean(m.get("when", ""), 40),
                        "facts": facts.sanitize(m.get("facts"))})
    return out


# --------------------------------------------------------------------- stage

def read_state():
    try:
        s = json.loads(util.STATE_FILE.read_text())
    except (OSError, ValueError):
        s = {}
    return {"welcomed": s.get("welcomed") is True, "done": s.get("done") is True} if isinstance(s, dict) else {"welcomed": False, "done": False}


def set_state(**changes):
    """What the bar icon should do: greet a new computer once, and step aside when the move is finished."""
    state = {**read_state(), **changes}
    util.write_json(util.STATE_FILE, state)
    return state


def cmd_stage(a):
    changes = {"welcomed": {"welcomed": True}, "show": {"done": False}, "hide": {"done": True}}.get(a.set, {})
    s = set_state(**changes)
    say("done" if s["done"] else "ready" if s["welcomed"] else "new")
    return 0


# ---------------------------------------------------------------------- send

def cmd_send(a):
    local = capture.Local()
    me = util.machine_name()
    say(paint("Send this setup to a new computer", "bold"))
    manifest, files, notes = capture.build_setup(local, util.load_options())
    say(f"\n  Moves from {me}:  {describe(counts(manifest['items']))}")
    say(f"  Stays here:      {STAYS}")
    for n in notes:
        say(paint(f"  · {clean(n, 200)}", "dim"))

    (util.DATA_DIR / "tmp").mkdir(parents=True, exist_ok=True)
    if a.file:
        out = pair.pack(manifest, files, Path(a.file).expanduser())
        say(f"\n{paint('✓', 'green')} Saved to {collapse(out)} ({mib(out.stat().st_size)}).")
        say(f"  On the new computer: omamove receive --file {out.name}")
        return 0

    code = a.code
    if not code:
        if not interactive():
            raise Fail("give the code from the new computer: omamove send <code>")
        say("\n  On the new computer, open omamove and choose Receive a setup. It shows a code.")
        code = ask("Code from the new computer:", "XXXX-XXXX-XXXX-XXXX")
        if not code:
            raise Fail("cancelled; nothing was sent")
    fp, secret = pair.parse_code(code)

    say("\n  Looking for the new computer…")
    host = pair.find(fp, a.host)
    if not host and not a.host and interactive():
        say("  It was not found automatically. That is normal when the two computers are on different networks.")
        say("  The new computer shows its address under the code.")
        addr = ask("Address of the new computer:", "192.168.1.20")
        if addr:
            a.host = addr
            host = pair.find(fp, addr)
    if not host:
        raise Fail("No computer showing that code was found" + (f" at {clean(a.host, 80)}." if a.host else " on this network.") + "\n"
                   "  · Is the new computer still showing the code? It stops waiting after 15 minutes.\n"
                   "  · Is every character right? Type it again.\n"
                   "  · Is the address right? The new computer shows it under the code.\n"
                   "  · On a guest or public Wi-Fi, computers often cannot reach each other. Use your own network, "
                   "or carry the setup in a file: omamove send --file setup.tar.gz")
    with tempfile.TemporaryDirectory(dir=util.DATA_DIR / "tmp") as tmp:
        bundle = pair.pack(manifest, files, Path(tmp) / "setup.tar.gz")
        got = pair.send(host, fp, secret, bundle, me, facts.collect(local), progress.transfer("Sending  "))
    remember(got["name"], "sent", got["facts"])
    set_state(welcomed=True, done=True)
    say(f"\n{paint('✓', 'green')} Sent to {got['name']}.")
    say("  Finish there: it shows what will change and asks once before it starts.")
    say(paint("  omamove has left the bar. `omamove stage show` brings its icon back.", "dim"))
    return 0


# ------------------------------------------------------------------- receive

def show_code(code):
    if util.have("gum") and util.TTY:
        call(["gum", "style", "--border", "rounded", "--padding", "1 4", "--margin", "1 2", "--bold", code])
    else:
        say(f"\n      {code}\n")


def summarize(results, setup, local):
    """What applying will do, in a few lines."""
    s = plan.summary(results)
    line = lambda section: s.get(section, {"total": 0, "ok": 0, "missing": 0, "different": 0, "blocked": 0})
    apps = {k: line("packages.repo")[k] + line("packages.aur")[k] for k in ("ok", "missing", "blocked")}
    say(paint(f"\nFrom {setup['from']}", "bold") + (f"  (Omarchy {setup['omarchy']})" if setup["omarchy"] else ""))
    say(f"  Apps      {apps['missing']} to install" + (f", {apps['ok']} already here" if apps["ok"] else "")
        + (f", {apps['blocked']} not available for this computer" if apps["blocked"] else ""))
    say(f"  Plugins   {line('plugins')['missing']} to add" + (f", {line('plugins')['ok']} already here" if line("plugins")["ok"] else ""))
    new_themes = ({r["name"] for r in results if r["item"]["kind"] == "theme.git" and r["status"] == "missing"}
                  | {theme_of(r["item"]) for r in results if r["item"]["kind"] == "file" and r["section"] == "omarchy"
                     and r["status"] == "missing"}) - {""}
    if new_themes:
        say(f"  Themes    {len(new_themes)} to add")
    look = [f"{r['name']} {clean(r['item'].get('value', ''), 40)}".strip() if r["item"]["kind"] != "bar" else "bar layout"
            for r in results if r["item"]["kind"] in ("theme", "font", "bar") and r["status"] == "different"]
    say("  Look      " + (", ".join(look) if look else "already matches"))
    defaults = [f"{r['name']} {r['item']['value']}" for r in results if r["item"]["kind"] in ("default", "shell") and r["status"] == "different"]
    if defaults:
        say("  Defaults  " + ", ".join(defaults))
    ext = [r for r in results if r["item"]["kind"] == "extension" and r["status"] == "missing"]
    if ext:
        say(f"  Browser   {len(ext)} extensions to add, fresh from the store and signed out: "
            + ", ".join(clean(r["item"]["title"] or r["item"]["id"], 60) for r in ext[:8]) + (" …" if len(ext) > 8 else ""))
    cfg = line("config")
    say(f"  Config    {cfg['missing']} new files, {cfg['different']} replaced (a backup of each is kept)")
    todo_files = [r["item"] for r in results if r["item"]["kind"] == "file" and r["status"] in ("missing", "different")]
    other = [i["path"] for i in todo_files if i["section"] == "config" and not util.is_default_config(i["path"])]
    if other:
        say("  Also      " + f"{len(other)} files outside the usual config set:")
        for path in other[:25]:
            say(f"            {clean(path, 120)}")
        if len(other) > 25:
            say(f"            … and {len(other) - 25} more")
    gits = [r["item"] for r in results if r["item"]["kind"] in ("plugin", "theme.git") and r["status"] == "missing"]
    if gits:
        say(paint("  Fetched from: " + ", ".join(sorted({clean(i["url"], 100) for i in gits})[:40]), "dim"))
    merged = [i for i in todo_files if i.get("merge") in ("clean", "yours")]
    if merged:
        say(paint(f"            {len(merged)} of them are your changes merged into this computer's newer Omarchy defaults", "dim"))
    for i in [i for i in todo_files if i.get("merge") == "yours"]:
        say(paint(f"            {i['path']}: you and Omarchy changed the same lines; yours were kept", "dim"))
    have = local.omarchy_version()
    if setup["omarchy"] and have and setup["omarchy"] != have:
        say(paint(f"\n  {setup['from']} runs Omarchy {setup['omarchy']}; this computer runs {have}. Your changes are merged "
                  "into this version's defaults where it can be done. If something looks off afterwards, `omamove undo` puts "
                  "this computer's files back.", "dim"))
    for r in results:
        if r["status"] == "blocked" and r["item"]["kind"] not in ("pkg.repo",):
            say(paint(f"  · {clean(r['name'], 80)}: {r['detail']}", "dim"))


def choose(header, options):
    """One of `options`, or '' when cancelled."""
    try:
        if util.have("gum"):
            p = subprocess.run(["gum", "choose", "--header", header] + options, stdout=subprocess.PIPE, text=True, env=util._env())
            return p.stdout.strip() if p.returncode == 0 and p.stdout.strip() in options else ""
        for i, o in enumerate(options, 1):
            say(f"  {i}. {o}")
        n = input(f"{header} [1-{len(options)}] ").strip()
        return options[int(n) - 1] if n.isdigit() and 1 <= int(n) <= len(options) else ""
    except (EOFError, KeyboardInterrupt):
        return ""


def copy_text(text):
    """Put text on the clipboard. wl-copy stays behind to serve it, so it must not hold our pipes."""
    if not util.have("wl-copy"):
        return False
    try:
        p = subprocess.Popen(["wl-copy"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=util._env())
        p.communicate(text.encode(), timeout=5)
        return p.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def look_closely(setup, results, src):
    """Lay the whole setup out. Returns the folder holding it for a coding agent to read."""
    sections = review.inventory(setup, results, src)
    review.show(setup, sections)
    return review.write_pack(setup, sections, src)


def ask_agent(agent, setup, results, src, folder=None):
    """Hand the setup to the person's coding agent, started so that it can read but not act."""
    if folder is None:
        sections = review.inventory(setup, results, src)
        folder = review.write_pack(setup, sections, src)
    copied = copy_text(review.PROMPT)
    started, given = review.launch_agent(agent, folder, review.PROMPT) if agent else (False, False)
    if started and given:
        say(f"\n{paint('✓', 'green')} {agent} is opening in its own window with the setup and the question already in front of it.")
        say(paint("  It is started read-only: it can read the files and look things up, but cannot run or change anything.", "dim"))
        say(paint("  If it first asks whether to open the folder, say yes: that only lets it read the copies in there.", "dim"))
    elif started:
        say(f"\n{paint('✓', 'green')} {agent} is opening in its own window, in the folder holding the setup.")
        say("  Paste the question into it" + (" (it is on your clipboard)." if copied else f": it is saved as {folder}/PROMPT.txt."))
        say(paint("  It was started the ordinary way, so it asks before running anything. Do not let it run commands for this.", "yellow"))
    else:
        say(paint("\nTo get a second opinion from a coding agent", "bold"))
        say(f"  The setup and a description of it are in:\n    {folder}")
        say("  Open your agent in that folder and paste the question" + (" (it is on your clipboard)." if copied else " from PROMPT.txt there."))
        say(paint("  Start it the ordinary way, where it asks before running anything.", "yellow"))
    say(paint("  Its verdict is advice from a careful reader, not a guarantee. If it is unsure, do not apply.", "dim"))
    return folder


def decide(setup, results, src):
    """Apply, or look closer first. True means go ahead."""
    agent = review.default_agent()
    APPLY, LOOK, CANCEL = "Apply", "Look closer first (for a setup that is not from your own computer)", "Cancel"
    AGENT = f"Ask {agent} to check it" if agent else "How to have a coding agent check it"
    folder = None
    say()
    while True:
        answer = choose("Apply this to this computer?", [APPLY, LOOK, AGENT, CANCEL])
        if answer == APPLY:
            return True
        if answer == LOOK:
            folder = look_closely(setup, results, src)
        elif answer == AGENT:
            folder = ask_agent(agent, setup, results, src, folder)
        else:
            return False
        say()


def cmd_review(a):
    """Describe a setup file completely, without changing this computer."""
    local = capture.Local()
    bundle = Path(a.file).expanduser()
    if not bundle.is_file():
        raise Fail(f"{bundle}: no such file")
    (util.DATA_DIR / "tmp").mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="review-", dir=util.DATA_DIR / "tmp") as work:
        src = pair.unpack(bundle, Path(work) / "setup")
        setup = capture.load_setup(src)
        results = plan.build(setup, local)
        summarize(results, setup, local)
        folder = look_closely(setup, results, src)
        agent = review.default_agent()
        if a.agent or (interactive() and confirm(f"\nAsk {agent or 'a coding agent'} to check it too?", default=False)):
            ask_agent(agent, setup, results, src, folder)
        else:
            say(paint(f"\n  For a second opinion from your coding agent: omamove review --agent {bundle}", "dim"))
    say(f"\nNothing was changed. To apply it: omamove receive --file {bundle}")
    return 0


def _stop_cleanly():
    """Turn a closed terminal or a kill into the same thing as Ctrl+C, so `finally` blocks run. Returns the old handlers."""
    import signal

    def stop(signum, frame):
        raise KeyboardInterrupt
    return {sig: signal.signal(sig, stop) for sig in (signal.SIGTERM, signal.SIGHUP)}


def _ignore_stops(old):
    import signal
    for sig in list(old) + [signal.SIGINT]:
        old.setdefault(sig, signal.getsignal(sig))
        signal.signal(sig, signal.SIG_IGN)


def _restore_stops(old):
    import signal
    for sig, handler in old.items():
        signal.signal(sig, handler)


def cmd_receive(a):
    local = capture.Local()
    me = util.machine_name()
    if not a.yes and not interactive():
        raise Fail("receive needs a terminal, because it asks before changing this computer")
    say(paint("Receive a setup on this computer", "bold"))
    say(f"\n  {me} will get another computer's apps, plugins, look and config.")
    say(f"  It will not get: {STAYS}.")
    say("  Every file that changes is backed up first; `omamove undo` puts them back.")

    (util.DATA_DIR / "tmp").mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="receive-", dir=util.DATA_DIR / "tmp"))
    work.chmod(0o700)
    try:
        if a.file:
            bundle, sender_facts = Path(a.file).expanduser(), None
            if not bundle.is_file():
                raise Fail(f"{bundle}: no such file")
        else:
            cert, key, fp = pair.new_identity(work)
            secret = pair.new_secret()
            opened = None
            if pair.firewall_active():
                say("\n  Your password is needed to let the other computer connect, and later to install apps.")
                if call(["sudo", "-v"]) != 0:
                    raise Fail("cancelled; nothing was changed")
            stopped = _stop_cleanly()                     # a closed window or a kill still runs the cleanup below
            try:
                if pair.firewall_active():
                    opened = pair.open_firewall()
                    if opened is None:
                        warn("could not open the firewall for pairing; the other computer may not be able to connect")
                show_code(pair.show_code(fp, secret))
                say("  On your other computer, open omamove, choose Send this setup, and type this code.")
                mine = pair.my_addresses()
                if mine:
                    say(paint(f"  If it asks for this computer's address: {' or '.join(mine)}", "dim"))
                say(paint("  Waiting… it stops by itself after 15 minutes. Ctrl+C cancels.", "dim"))
                got = pair.receive(work, cert, key, secret, me, facts.collect(local), progress.transfer("Receiving"))
            except KeyboardInterrupt:
                raise Fail("cancelled; nothing was changed")
            finally:
                _ignore_stops(stopped)                    # nothing may interrupt putting the firewall back
                try:
                    if not pair.close_firewall(opened):
                        warn(f"the firewall could not be put back the way it was. Check it with: sudo ufw status"
                             + (f"\n  and remove the pairing rule with: sudo ufw delete allow {pair.PORT}/tcp comment '{pair.RULE_COMMENT}'" if opened["added"] else ""))
                finally:
                    _restore_stops(stopped)
            bundle, sender_facts = got["bundle"], got["facts"]

        src = pair.unpack(bundle, work / "setup")
        setup = capture.load_setup(src)
        if sender_facts is not None:
            remember(setup["from"], "received", sender_facts)
        results = plan.build(setup, local)
        todo = plan.todo(results)
        summarize(results, setup, local)
        if not todo:
            say(f"\n{paint('✓', 'green')} This computer already matches {setup['from']}. Nothing to do.")
            return 0
        if not a.yes and not decide(setup, results, src):
            raise Fail("cancelled; nothing was changed")
        say(paint("\n  Apps and themes download now; this is the long part. Omarchy asks about each third-party plugin.", "dim"))
        r = apply.run_plan(todo, src, local, setup)
        if r.failed:
            warn(f"{len(r.failed)} step(s) did not finish (marked ✗ above). Receive the setup again to retry just those.")
            return 1
        set_state(welcomed=True, done=True)
        say(f"\n{paint('✓', 'green')} Done. {me} now matches {setup['from']}.")
        say(f"  Not moved, by design: {STAYS}.")
        say("  Log out and back in for everything to take effect.")
        say("  To put this computer's old config files back: omamove undo")
        say(paint("  omamove has left the bar. `omamove stage show` brings its icon back.", "dim"))
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ------------------------------------------------------------- undo / status

def cmd_undo(a):
    d, journal = apply.last_journal()
    if not d:
        say("Nothing to undo: no setup has been received on this computer.")
        return 0
    n = sum(1 if x.get("type") == "file" else len(x.get("files", [])) if x.get("type") == "system" else 0 for x in journal["actions"])
    say(f"The setup received from {clean(journal.get('from') or 'another computer', 64)} changed {n} files here.")
    if not a.yes and not confirm("Put those files back the way they were?"):
        raise Fail("cancelled; nothing was changed")
    return 1 if apply.undo(d, journal) else 0


def cmd_status(a):
    """Everything the panel shows. Reads this computer only; changes nothing."""
    local = capture.Local()
    manifest, _, notes = capture.build_setup(local, util.load_options())
    d, journal = apply.last_journal()
    out = {
        "omamove": util.VERSION, "name": util.machine_name(), "facts": facts.sanitize(facts.collect(local)),
        "moves": counts(manifest["items"]), "notes": [clean(n, 200) for n in notes[:20]],
        "machines": known_machines(),
        "undo": {"from": clean(journal.get("from", ""), 64), "when": clean(journal.get("when", ""), 40)} if d else None,
    }
    say(json.dumps(out) if a.json else json.dumps(out, indent=1))
    return 0


# ---------------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(prog="omamove", description="Move your Omarchy setup to a new computer.")
    ap.add_argument("--version", action="version", version=f"omamove {util.VERSION}")
    sub = ap.add_subparsers(dest="cmd", metavar="command")

    s = sub.add_parser("send", help="send this computer's setup to a new one")
    s.add_argument("code", nargs="?", help="the code the new computer shows (asked for when left out)")
    s.add_argument("--host", help="the new computer's address, when it is not on the same local network")
    s.add_argument("--file", metavar="OUT.tar.gz", help="save the setup to a file instead, to carry over on a USB stick")
    s.set_defaults(fn=cmd_send)

    s = sub.add_parser("receive", help="receive a setup on this computer")
    s.add_argument("--file", metavar="IN.tar.gz", help="read the setup from a file made with `omamove send --file`")
    s.add_argument("--yes", action="store_true", help="apply without asking")
    s.set_defaults(fn=cmd_receive)

    s = sub.add_parser("review", help="list everything in a setup file, and prepare it for a coding agent to check")
    s.add_argument("file", metavar="SETUP.tar.gz")
    s.add_argument("--agent", action="store_true", help="also open your coding agent, read-only, to check it")
    s.set_defaults(fn=cmd_review)

    s = sub.add_parser("undo", help="put back the config files the last received setup changed")
    s.add_argument("--yes", action="store_true")
    s.set_defaults(fn=cmd_undo)

    s = sub.add_parser("stage", help="show or set whether the bar icon is visible: omamove stage show | hide")
    s.add_argument("set", nargs="?", choices=["welcomed", "show", "hide"])
    s.set_defaults(fn=cmd_stage)

    s = sub.add_parser("status", help="what would move, as JSON (used by the panel)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_status)

    a = ap.parse_args(argv)
    if not a.cmd:
        ap.print_help()
        return 0
    link_cli()
    try:
        return a.fn(a)
    except Fail as e:
        print(paint(f"omamove: {e}", "red"), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nomamove: cancelled", file=sys.stderr)
        return 130
