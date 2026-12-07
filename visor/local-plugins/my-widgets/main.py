#!/usr/bin/env python3
"""visor Plugin `my-widgets`: personal, coloured Widgets.

- my-prs:     my open PRs (GitHub + Bitbucket) via the Herdr app's prs-panel helper,
              with its own cache dir so it never consumes the app's notification diffs.
- reviews:    GitHub PRs requesting my review, bots left out, via the `gh` CLI.
- jira-color: Jira issues from a JQL search, via the Jira Cloud REST API.

Speaks visor's JSON-RPC 2.0 protocol over stdio; stdout is the protocol, logs go to stderr.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

PROTOCOL = 1
HELPER = Path.home() / ".config/herdr-app/mods/prs-panel/forge-helper.py"
CACHE_DIR = Path.home() / ".cache/herdr-forge-visor"
# Per-type settings kept out of git (e.g. {"jira-color": {"email": "you@example.com"}}).
LOCAL_SETTINGS = Path(__file__).resolve().with_name("settings.local.json")


def local_settings(widget_type: str) -> dict:
    """Settings from settings.local.json for this widget type; config.toml values win when set."""
    try:
        return json.loads(LOCAL_SETTINGS.read_text()).get(widget_type, {})
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        log.warning("ignoring %s: %s", LOCAL_SETTINGS.name, exc)
        return {}

logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="my-widgets: %(message)s")
log = logging.getLogger(__name__)

# widget id -> {"type": ..., "settings": {...}}
widgets: dict[str, dict] = {}


# ── shared helpers ──────────────────────────────────────────────────────────

def span(text: str, token: str, bold: bool = False) -> dict:
    out = {"text": text, "token": token}
    if bold:
        out["bold"] = True
    return out


def age(iso: str) -> str:
    try:
        then = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return ""
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    secs = (datetime.now(timezone.utc) - then).total_seconds()
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if secs >= size:
            return f"{int(secs // size)}{unit}"
    return "now"


def summary_line(total: int, total_label: str, parts: list[tuple[int, str, str]]) -> dict:
    spans = [span(f"{total} {total_label}", "bright", bold=True)]
    for n, label, tok in parts:
        if n:
            spans += [span("  ·  ", "faint"), span(f"{n} {label}", tok)]
    return {"spans": spans}


def error_update(reason: str, exc: Exception, hint: str) -> dict:
    log.warning("%s: %s", reason, exc)
    return {"status": {"state": "error", "reason": reason, "message": str(exc)[:200], "hint": hint}}


def link_actions(url: str, branch: str = "") -> list[dict]:
    actions = [
        {"id": "open", "label": "open in browser", "key": "o", "primary": True, "verb": "open", "target": url},
        {"id": "copy", "label": "copy URL", "key": "y", "verb": "copy", "target": url},
    ]
    if branch:
        actions.append({"id": "copy-branch", "label": "copy branch", "key": "b", "verb": "copy", "target": branch})
    return actions


class ActionError(Exception):
    """An Action that failed; reported to visor as a JSON-RPC error."""


# ── my-prs ──────────────────────────────────────────────────────────────────

def ci_span(state: str) -> dict:
    state = state.lower()
    if state in ("success", "passed", "successful"):
        return span("●", "ok")
    if state in ("failure", "failed", "error"):
        return span("●", "bad")
    if state in ("pending", "running", "in_progress", "queued"):
        return span("●", "warn")
    return span("○", "faint")


def review_field(pr: dict) -> list[dict]:
    if pr.get("changesRequested"):
        return [span(f"✗ {pr['changesRequested']} changes", "bad")]
    if pr.get("approvals"):
        return [span(f"✓ {pr['approvals']} approved", "ok")]
    if pr.get("unresolvedCount"):
        return [span(f"💬 {pr['unresolvedCount']} open", "warn")]
    return [span("awaiting review", "dim")]


def my_prs_update(settings: dict) -> dict:
    if not HELPER.exists():
        return {"status": {"state": "setup", "message": f"Herdr app prs-panel helper not found at {HELPER}"}}
    env = {**os.environ, "HERDR_FORGE_CACHE_DIR": str(CACHE_DIR)}
    try:
        proc = subprocess.run([sys.executable, str(HELPER), "sync"], capture_output=True, text=True,
                              env=env, timeout=90, check=False)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip().splitlines()[-1] if proc.stderr.strip() else "helper failed")
        prs = [p for p in json.loads(proc.stdout).get("prs", []) if p.get("isMine")]
    except Exception as exc:
        return error_update("fetch failed", exc, "Check the Profiles dialog in the Herdr app's PR panel")

    if not settings.get("drafts", True):
        prs = [p for p in prs if not p.get("draft")]
    prs.sort(key=lambda p: (p.get("repoShort") or p.get("repo", ""), p.get("updatedAt", "")))

    items = []
    for pr in prs:
        repo = pr.get("repoShort") or pr.get("repo", "")
        title = [span(pr.get("title", ""), "dim" if pr.get("draft") else "fg")]
        if pr.get("draft"):
            title.insert(0, span("draft ", "faint"))
        if pr.get("conflicts"):
            title.append(span("  ⚠ conflict", "warn", bold=True))
        url = pr.get("url", "")
        items.append({
            "id": pr.get("key") or f"{repo}#{pr['number']}",
            "group": ("" if pr.get("provider") == "github" else "◆ ") + repo,
            "fields": [
                [ci_span(str(pr.get("ciState", "")))],
                [span(f"#{pr['number']}", "accent")],
                title,
                review_field(pr),
                [span(age(pr.get("updatedAt", "")), "faint")],
            ],
            "values": {"url": url, "repo": repo, "number": str(pr["number"]),
                       "branch": pr.get("sourceBranch", ""), "title": pr.get("title", "")},
            "actions": link_actions(url, pr.get("sourceBranch", "")),
        })

    failing = sum(1 for p in prs if str(p.get("ciState", "")).lower() in ("failure", "failed", "error"))
    approved = sum(1 for p in prs if p.get("approvals") and not p.get("changesRequested"))
    changes = sum(1 for p in prs if p.get("changesRequested"))
    return {"status": {"state": "ok"}, "payload": {
        "lines": [summary_line(len(prs), "open", [(approved, "approved", "ok"), (changes, "changes", "bad"),
                                                  (failing, "CI failing", "bad")])],
        "columns": [{"priority": 0}, {"priority": 2}, {"flex": True, "priority": 0},
                    {"priority": 1, "right": True}, {"priority": 3, "right": True}],
        "items": items, "count": len(items), "empty": "No open PRs of yours. 🎉",
    }}


# ── reviews ─────────────────────────────────────────────────────────────────

def is_bot(author: dict) -> bool:
    login = str(author.get("login", ""))
    return author.get("type") == "Bot" or bool(author.get("is_bot")) or login.endswith("[bot]") \
        or login.startswith("app/")


def reviews_update(settings: dict) -> dict:
    fields = "number,title,url,repository,author,isDraft,updatedAt,createdAt"
    try:
        proc = subprocess.run(["gh", "search", "prs", "--review-requested=@me", "--state=open",
                               "--limit", "100", "--json", fields],
                              capture_output=True, text=True, timeout=60, check=False)
    except FileNotFoundError:
        return {"status": {"state": "setup", "message": "Install the GitHub CLI (gh) and run `gh auth login`"}}
    if proc.returncode != 0:
        return error_update("gh failed", RuntimeError(proc.stderr.strip()[:200]), "Run `gh auth status` in a shell")

    excluded = {s.strip().lower() for s in str(settings.get("exclude", "")).split(",") if s.strip()}
    prs, hidden = [], 0
    for pr in json.loads(proc.stdout or "[]"):
        author = pr.get("author") or {}
        if (settings.get("hide_bots", True) and is_bot(author)) or str(author.get("login", "")).lower() in excluded:
            hidden += 1
            continue
        if pr.get("isDraft") and not settings.get("drafts", False):
            continue
        prs.append(pr)
    prs.sort(key=lambda p: p.get("createdAt", ""))  # oldest request first: it has waited longest

    items, old = [], 0
    for pr in prs:
        repo = pr["repository"]["nameWithOwner"]
        waited = age(pr.get("createdAt", ""))
        days = int(waited[:-1]) if waited.endswith("d") else 0
        old += days >= 3
        wait_tok = "bad" if days >= 3 else "warn" if days >= 1 else "dim"
        title = [span(pr.get("title", ""), "dim" if pr.get("isDraft") else "fg")]
        if pr.get("isDraft"):
            title.insert(0, span("draft ", "faint"))
        url = pr.get("url", "")
        items.append({
            "id": url or f"{repo}#{pr['number']}",
            "group": repo.split("/", 1)[-1],
            "fields": [
                [span(f"#{pr['number']}", "accent")],
                title,
                [span("@" + str((pr.get("author") or {}).get("login", "?")), "alt")],
                [span(waited, wait_tok, bold=days >= 3)],
            ],
            "values": {"url": url, "repo": repo, "number": str(pr["number"]), "title": pr.get("title", "")},
            "actions": link_actions(url) + [
                {"id": "approve", "label": "approve PR", "key": "a", "confirm": True},
                {"id": "checkout", "label": "copy `gh pr checkout` command", "key": "c", "verb": "copy",
                 "target": f"gh pr checkout {pr['number']} -R {repo}"},
            ],
        })

    parts = [(old, "waiting 3d+", "bad"), (hidden, "bot PRs hidden", "faint")]
    return {"status": {"state": "ok"}, "payload": {
        "lines": [summary_line(len(items), "to review", parts)],
        "columns": [{"priority": 2}, {"flex": True, "priority": 0}, {"priority": 1}, {"priority": 0, "right": True}],
        "items": items, "count": len(items), "empty": "No review requests. 🎉",
    }}


def reviews_invoke(action: str, item: str | None) -> dict:
    if action == "approve" and item:
        proc = subprocess.run(["gh", "pr", "review", item, "--approve"], capture_output=True, text=True,
                              timeout=60, check=False)
        if proc.returncode != 0:
            raise ActionError(proc.stderr.strip()[:200] or "gh pr review failed")
        return {"toast": "Approved ✓"}
    raise ActionError(f"unknown action {action}")


# ── jira-color ──────────────────────────────────────────────────────────────

PRIORITY = {  # name -> (glyph, token)
    "highest": ("⏶⏶", "bad"), "blocker": ("⏶⏶", "bad"), "critical": ("⏶⏶", "bad"),
    "high": ("⏶", "bad"), "medium": ("=", "warn"), "low": ("⏷", "dim"), "lowest": ("⏷⏷", "faint"),
}
TYPE_GLYPH = {"bug": ("●", "bad"), "story": ("■", "ok"), "task": ("✓", "info"), "sub-task": ("↳", "dim"),
              "subtask": ("↳", "dim"), "epic": ("⚡", "alt")}
DEFAULT_JQL = "assignee = currentUser() AND statusCategory != Done ORDER BY updated DESC"


class Jira:
    def __init__(self, settings: dict) -> None:
        site = str(settings.get("site", "")).strip().removeprefix("https://").rstrip("/")
        self.base = f"https://{site}"
        raw = f"{settings.get('email', '')}:{settings.get('token', '')}".encode()
        self.auth = "Basic " + base64.b64encode(raw).decode()

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        req = urllib.request.Request(self.base + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": self.auth, "Accept": "application/json",
                                              "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as res:
            data = res.read()
        return json.loads(data) if data else {}


def jira_update(settings: dict) -> dict:
    if not settings.get("token"):
        return {"status": {"state": "setup", "message": "Set your Jira API token", "action": "secret:token"}}
    if not settings.get("email"):
        return {"status": {"state": "setup", "message": "Set `email` in settings.local.json or config.toml"}}
    jira = Jira(settings)
    body = {"jql": settings.get("jql") or DEFAULT_JQL, "maxResults": 50,
            "fields": ["summary", "status", "priority", "issuetype", "updated", "duedate"]}
    try:
        issues = jira.call("POST", "/rest/api/3/search/jql", body).get("issues", [])
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            return {"status": {"state": "setup", "message": "Jira rejected the token or email",
                               "action": "secret:token"}}
        return error_update(f"HTTP {exc.code}", exc, "Check `jql` and `site` in config.toml")
    except Exception as exc:
        return error_update("fetch failed", exc, "Check `site` in config.toml and your network")

    order = {"indeterminate": 0, "new": 1, "done": 2}
    issues.sort(key=lambda i: order.get(i["fields"]["status"]["statusCategory"]["key"], 9))

    items, counts = [], {}
    today = datetime.now().date().isoformat()
    for issue in issues:
        f = issue["fields"]
        cat = f["status"]["statusCategory"]["key"]
        counts[cat] = counts.get(cat, 0) + 1
        tglyph, ttok = TYPE_GLYPH.get(str((f.get("issuetype") or {}).get("name", "")).lower(), ("◆", "dim"))
        pglyph, ptok = PRIORITY.get(str((f.get("priority") or {}).get("name", "")).lower(), ("", "faint"))
        summary = [span(f.get("summary", ""), "fg")]
        due = f.get("duedate")
        if due and due < today and cat != "done":
            summary.append(span(f"  overdue {due}", "bad", bold=True))
        elif due and cat != "done":
            summary.append(span(f"  due {due}", "dim"))
        url = f"{jira.base}/browse/{issue['key']}"
        items.append({
            "id": issue["key"],
            "group": f["status"]["name"],
            "fields": [
                [span(tglyph, ttok)],
                [span(issue["key"], "accent", bold=True)],
                summary,
                [span(pglyph, ptok)],
                [span(age(f.get("updated", "")), "faint")],
            ],
            "values": {"ticket": issue["key"], "url": url, "title": f.get("summary", "")},
            "actions": [
                {"id": "open", "label": "open in browser", "key": "o", "primary": True, "verb": "open", "target": url},
                {"id": "copy-key", "label": "copy key", "key": "y", "verb": "copy", "target": issue["key"]},
                {"id": "move", "label": "move to…", "key": "m", "input": "choice", "prompt": "Move to"},
            ],
        })

    parts = [(counts.get("indeterminate", 0), "in progress", "warn"), (counts.get("new", 0), "to do", "info"),
             (counts.get("done", 0), "done", "ok")]
    return {"status": {"state": "ok"}, "payload": {
        "lines": [summary_line(len(items), "issues", parts)],
        "columns": [{"priority": 1}, {"priority": 0}, {"flex": True, "priority": 0},
                    {"priority": 2, "right": True}, {"priority": 3, "right": True}],
        "items": items, "count": len(items), "empty": "No issues match. 🎉",
    }}


def jira_choices(settings: dict, item: str | None) -> dict:
    if not item:
        return {"choices": []}
    data = Jira(settings).call("GET", f"/rest/api/3/issue/{urllib.parse.quote(item)}/transitions")
    return {"choices": [{"id": t["id"], "label": f"{t['name']}  →  {t['to']['name']}"}
                        for t in data.get("transitions", [])]}


def jira_invoke(settings: dict, action: str, item: str | None, choice: str | None) -> dict:
    if action == "move" and item and choice:
        try:
            Jira(settings).call("POST", f"/rest/api/3/issue/{urllib.parse.quote(item)}/transitions",
                                {"transition": {"id": choice}})
        except urllib.error.HTTPError as exc:
            raise ActionError(f"Jira refused the move (HTTP {exc.code})") from exc
        return {"toast": f"{item} moved"}
    raise ActionError(f"unknown action {action}")


# ── protocol ────────────────────────────────────────────────────────────────

REFRESH = {"my-prs": my_prs_update, "reviews": reviews_update, "jira-color": jira_update}


def send(msg: dict) -> None:
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def reply(mid, result: dict | None = None, error: str | None = None) -> None:
    if error is not None:
        send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32000, "message": error}})
    else:
        send({"jsonrpc": "2.0", "id": mid, "result": result or {}})


def handle(msg: dict) -> None:
    method, params, mid = msg.get("method"), msg.get("params") or {}, msg.get("id")
    w = widgets.get(params.get("widget", ""), {"type": "", "settings": {}})

    if method == "initialize":
        reply(mid, {"protocol": PROTOCOL})
    elif method == "widget/open":
        wtype = params.get("type", "")
        given = {k: v for k, v in (params.get("settings") or {}).items() if v not in ("", None)}
        widgets[params["widget"]] = {"type": wtype, "settings": {**local_settings(wtype), **given}}
    elif method == "widget/close":
        widgets.pop(params.get("widget"), None)
    elif method == "widget/refresh":
        fn = REFRESH.get(w["type"])
        reply(mid, fn(w["settings"]) if fn else {"status": {"state": "error", "message": "unknown widget"}})
    elif method == "action/choices":
        try:
            reply(mid, jira_choices(w["settings"], params.get("item")) if w["type"] == "jira-color"
                  else {"choices": []})
        except Exception as exc:
            reply(mid, error=f"could not load choices: {str(exc)[:150]}")
    elif method == "action/invoke":
        try:
            if w["type"] == "reviews":
                reply(mid, reviews_invoke(params["action"], params.get("item")))
            elif w["type"] == "jira-color":
                reply(mid, jira_invoke(w["settings"], params["action"], params.get("item"), params.get("choice")))
            else:
                reply(mid, error=f"unknown action {params.get('action')}")
        except ActionError as exc:
            reply(mid, error=str(exc))
    elif mid is not None:
        reply(mid, error=f"unsupported: {method}")


def main() -> int:
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            handle(json.loads(raw))
        except Exception as exc:  # one bad message must not kill every Widget
            log.exception("bad message: %s", exc)
    return 0


if __name__ == "__main__":
    sys.exit(main())
