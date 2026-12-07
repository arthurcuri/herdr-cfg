#!/usr/bin/env bash
# Link this repo's herdr and visor config into ~/.config, then install the plugins.
# Safe to run again: existing links are refreshed, real files are backed up first.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}"
STAMP="$(date +%Y%m%d-%H%M%S)"

link() {  # link <path in repo> <path in ~/.config>
  local src="$REPO/$1" dst="$CONFIG/$2"
  mkdir -p "$(dirname "$dst")"
  if [ -e "$dst" ] && [ ! -L "$dst" ]; then
    mv "$dst" "$dst.bak-$STAMP"
    echo "backed up $dst -> $dst.bak-$STAMP"
  fi
  ln -sfn "$src" "$dst"
  echo "linked $dst -> $src"
}

link herdr/config.toml                   herdr/config.toml
link herdr/local-plugins/space-tabs      herdr/local-plugins/space-tabs
link visor/config.toml                   visor/config.toml
link visor/local-plugins/my-widgets      visor/local-plugins/my-widgets

# Tools the plugins call.
if command -v brew >/dev/null; then
  brew list --cask visor >/dev/null 2>&1 || brew install --cask oronbz/tap/visor
  brew list ripgrep >/dev/null 2>&1 || brew install ripgrep
  brew list gh >/dev/null 2>&1 || brew install gh
  # ttt comes from a third-party tap, which Homebrew asks you to trust once:
  #   brew trust --formula eugenioenko/ttt/ttt
  brew list ttt >/dev/null 2>&1 || brew install eugenioenko/ttt/ttt \
    || echo "ttt: run 'brew trust --formula eugenioenko/ttt/ttt', then rerun"
fi

# herdr plugins (pinned to the commits this config was built with).
installed="$(herdr plugin list 2>/dev/null || true)"
grep -q "local.space-tabs" <<<"$installed" || herdr plugin link "$CONFIG/herdr/local-plugins/space-tabs"
grep -q "visor (visor)" <<<"$installed" \
  || herdr plugin install oronbz/visor/herdr --ref 73040e2b0d5d02d143888d010e5ee34c0b8d9e19 --yes
grep -q "ttt.editor" <<<"$installed" \
  || herdr plugin install eugenioenko/ttt/herdr-plugin --ref bff73dd59959a3a9a7b5a71fb344f80570c90238 --yes

local_settings="$REPO/visor/local-plugins/my-widgets/settings.local.json"
if [ ! -f "$local_settings" ]; then
  echo '{ "jira-color": { "email": "you@example.com" } }' > "$local_settings"
  chmod 600 "$local_settings"
  echo "created $local_settings: put your Jira email in it"
fi

herdr server reload-config >/dev/null 2>&1 && echo "herdr config reloaded" || true
