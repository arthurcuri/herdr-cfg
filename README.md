# herdr-cfg

My [herdr](https://herdr.dev) (terminal TUI) setup, plus the [visor](https://github.com/oronbz/visor) dashboard it opens.

## What's here

| Path | Linked to | What it does |
| --- | --- | --- |
| `herdr/config.toml` | `~/.config/herdr/config.toml` | Keys, sidebar rows, theme |
| `herdr/local-plugins/space-tabs/` | `~/.config/herdr/local-plugins/space-tabs` | Draws each space's tabs and panes as a tree in the Spaces sidebar, and gives every pane a `$tabno` token |
| `visor/config.toml` | `~/.config/visor/config.toml` | Which widgets visor shows |
| `visor/local-plugins/my-widgets/` | `~/.config/visor/local-plugins/my-widgets` | Coloured widgets: my open PRs, review requests without bots, Jira |

### Keys (prefix is `Ctrl+B`)

| Key | Action |
| --- | --- |
| `prefix+i` | Toggle visor |
| `prefix+t` | Open the ttt editor |
| `prefix+]` / `prefix+shift+]` | Next / previous space |

### Sidebars

- **Spaces:** workspace, branch, then its tabs as a tree. A tab with several panes lists them under it; the active tab (`●`) is bold.
- **Agents:** `workspace · tab` on the first row, `agent · session name` on the second. The tab number comes from `space-tabs`, because herdr hides its own `tab` token when a space has a single tab.

## Install

```sh
git clone https://github.com/arthurcuri/herdr-cfg.git
cd herdr-cfg
./install.sh
```

`install.sh` symlinks the four paths above into `~/.config` (backing up any real file it would replace), installs visor, ripgrep, gh and ttt with Homebrew, and installs the herdr plugins: `space-tabs` (linked from this repo), visor and ttt (pinned commits). Because the config files are symlinks, editing them in place changes this repo; commit and push as usual.

If herdr's Settings screen saves `config.toml`, it may replace the symlink with a plain file. Run `./install.sh` again to put the link back (the saved file is kept as a `.bak-*`).

## Personal values

Nothing personal is committed. Two things stay on your machine:

- **Jira email:** `visor/local-plugins/my-widgets/settings.local.json` (git-ignored), for example `{ "jira-color": { "email": "you@example.com" } }`. A value set in `visor/config.toml` wins over it.
- **Jira API token:** stored by visor in the system keyring. Set it with the Jira widget's "Set token" action.

## Requirements

- herdr ≥ 0.8, Python ≥ 3.10
- `gh` signed in, for the review requests widget
- The "My open PRs" widget uses the herdr desktop app's `prs-panel` helper (`~/.config/herdr-app/mods/prs-panel/forge-helper.py`). Without the app it shows an error; remove the `my-prs` widget from `visor/config.toml` if you don't use the app.
