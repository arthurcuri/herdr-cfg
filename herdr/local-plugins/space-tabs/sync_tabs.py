#!/usr/bin/env python3
"""herdr plugin: report each workspace's tabs and panes as Space metadata tokens tab1..tabN.

The Spaces sidebar renders one row per token ($tab1, $tab2, ...), drawn as a tree. A tab with
one pane is one row; a tab with several panes gets a header with its panes as siblings under it:
    ├ ● tab 1 (2 panes)      (● = the workspace's active tab)
    │ ├ revisor
    │ └ Claude Code
    └ trajetoria
Tokens beyond the current row count are cleared so closed tabs and panes disappear.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

HERDR = os.environ.get("HERDR_BIN_PATH", "herdr")
SOURCE = "plugin:local.space-tabs"
MAX_ROWS = 14  # must match the $tabN rows in [ui.sidebar.spaces] (16 rows max, 2 used by defaults)


def herdr(*args: str) -> dict:
    out = subprocess.run([HERDR, *args], capture_output=True, text=True, timeout=10, check=False)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip()[:200])
    return json.loads(out.stdout or "{}").get("result", {})


def pane_name(pane: dict, agent_titles: dict[str, str]) -> str:
    """The pane's agent session title (Claude's "✳ revisor" → "revisor"), else its folder."""
    if pane["pane_id"] in agent_titles:
        return agent_titles[pane["pane_id"]]
    cwd = (pane.get("foreground_cwd") or pane.get("cwd") or "").rstrip("/")
    return os.path.basename(cwd) or pane["pane_id"]


def tab_rows(tab: dict, panes: list[dict], agent_titles: dict[str, str], last: bool, active: bool) -> list[str]:
    """A one-pane tab is one row named after its pane (or the tab's own name).

    A tab with several panes gets a header row (the tab's name, else "tab N") and its panes
    listed under it as siblings, so no pane looks like the parent of another.
    """
    label = str(tab.get("label", "")).strip()
    named = bool(label) and not label.isdigit()
    names = [pane_name(p, agent_titles) for p in panes]
    mark = "● " if active else ""
    branch = "└" if last else "├"

    if len(names) <= 1:
        return [f"{branch} {mark}{label if named else (names[0] if names else f'tab {label}')}"]

    rows = [f"{branch} {mark}{label if named else f'tab {label}'} ({len(names)} panes)"]
    # herdr trims leading whitespace from token values, so the last tab's indent uses
    # U+2800 (braille blank): invisible, one cell wide, and not whitespace.
    stem = "⠀ " if last else "│ "
    for j, name in enumerate(names):
        rows.append(f"{stem}{'└' if j == len(names) - 1 else '├'} {name}")
    return rows


def main() -> int:
    try:
        workspaces = herdr("workspace", "list").get("workspaces", [])
        agents = herdr("agent", "list").get("agents", [])
        all_panes = herdr("pane", "list").get("panes", [])
    except Exception as exc:
        print(f"space-tabs: {exc}", file=sys.stderr)
        return 0

    agent_titles = {
        a["pane_id"]: str((a.get("terminal_title_stripped") or "").strip() or a.get("agent") or "")
        for a in agents if a.get("pane_id")
    }
    panes_by_tab: dict[str, list[dict]] = {}
    for p in all_panes:
        panes_by_tab.setdefault(p.get("tab_id", ""), []).append(p)

    for ws in workspaces:
        wid = ws["workspace_id"]
        try:
            tabs = herdr("tab", "list", "--workspace", wid).get("tabs", [])
        except Exception as exc:
            print(f"space-tabs: {wid}: {exc}", file=sys.stderr)
            continue

        rows: list[str] = []
        for i, tab in enumerate(tabs):
            is_active = tab["tab_id"] == ws.get("active_tab_id") and len(tabs) > 1
            rows += tab_rows(tab, panes_by_tab.get(tab["tab_id"], []), agent_titles,
                             last=i == len(tabs) - 1, active=is_active)
        if len(rows) > MAX_ROWS:
            rows = rows[:MAX_ROWS - 1] + [f"└ … +{len(rows) - MAX_ROWS + 1} more"]

        args = ["workspace", "report-metadata", wid, "--source", SOURCE]
        for i, row in enumerate(rows, start=1):
            args += ["--token", f"tab{i}={row}"]
        for i in range(len(rows) + 1, MAX_ROWS + 1):
            args += ["--clear-token", f"tab{i}"]
        try:
            herdr(*args)
        except Exception as exc:
            print(f"space-tabs: report {wid}: {exc}", file=sys.stderr)

        # Agents sidebar: herdr's built-in `tab` token is omitted when a workspace has a single
        # tab, so every pane also gets $tabno (its tab's name) to show "workspace · 1" always.
        for tab in tabs:
            tab_name = str(tab.get("label", "")).strip() or str(tab.get("number", ""))
            for pane in panes_by_tab.get(tab["tab_id"], []):
                try:
                    herdr("pane", "report-metadata", pane["pane_id"], "--source", SOURCE,
                          "--token", f"tabno={tab_name}")
                except Exception as exc:
                    print(f"space-tabs: report {pane['pane_id']}: {exc}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
