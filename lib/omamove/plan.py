"""Compare a setup with this computer. Read-only."""

from . import capture, util


def _state(item, local):
    """(status, detail): ok | missing | different | blocked."""
    kind = item["kind"]
    if kind in ("theme", "font"):
        have = local.theme() if kind == "theme" else local.font()
        return ("ok", "") if have == item["value"] else ("different", f"{have or 'none'} here")
    if kind == "theme.git":
        return ("ok", "") if local.has_theme_dir(item["name"]) else ("missing", "")
    if kind == "default":
        have = local.default_app(item["name"])
        return ("ok", "") if have == item["value"] else ("different", f"{have or 'something else'} here")
    if kind == "shell":
        if local.login_shell() == item["value"]:
            return "ok", ""
        return ("different", f"{local.login_shell() or 'another shell'} here") if util.shell_path(item["value"]) \
            else ("blocked", f"{item['value']} is not installed here")
    if kind == "extension":
        return ("ok", "") if local.extension_listed(item["browser"], item["id"]) else ("missing", "")
    if kind == "bar":
        obj = local.shell_obj()
        if obj is None:
            return "blocked", "this computer's bar settings cannot be read"
        known = set(local.plugins())
        same = (capture.bar_canon(capture.bar_filter(item["data"], known))
                == capture.bar_canon(capture.bar_filter(capture.bar_state(obj), known)))
        return ("ok", "") if same else ("different", "")
    if kind == "plugin":
        return ("ok", "") if item["name"] in local.plugins() else ("missing", "")
    if kind == "pkg.repo":
        if item["name"] in local.installed():
            return "ok", ""
        return ("missing", "") if item["name"] in local.in_repos() else ("blocked", "not in this computer's package sources")
    if kind == "pkg.aur":
        return ("ok", "") if item["name"] in local.installed() else ("missing", "")
    if kind == "file":
        data = local.file_bytes(item)
        if data is None:
            return "missing", ""
        if data == "unreadable":
            return "blocked", "the file here cannot be read"
        return ("ok", "") if util.sha256(data) == item["sha256"] else ("different", "")
    return "blocked", "unknown item"


def build(setup, local):
    """One result per item, in the setup's order."""
    out = []
    for item in setup["items"]:
        status, detail = _state(item, local)
        out.append({"key": item["key"], "section": item["section"], "name": item["name"],
                    "status": status, "detail": detail, "item": item})
    return out


def todo(results):
    """What a move does: add what is missing, and make what differs match."""
    return [r for r in results if r["status"] in ("missing", "different")]


def summary(results):
    """Counts per section, for the short description shown before anything changes."""
    out = {}
    for r in results:
        s = out.setdefault(r["section"], {"total": 0, "ok": 0, "missing": 0, "different": 0, "blocked": 0})
        s["total"] += 1
        s[r["status"]] += 1
    return out
