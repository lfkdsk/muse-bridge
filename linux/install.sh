#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
app="$HOME/.local/share/muse-bridge"
state="$HOME/.local/state/muse-bridge"
bin="$HOME/.local/bin"
for path in "$bin/muse-cc" "$app" "$bin/muse-bridge" "$HOME/.agents/skills/muse-decision" "$HOME/.claude/skills/muse-decision"; do
  if [[ -e "$path" || -L "$path" ]]; then
    echo "已有安装，停止以避免覆盖 $path" >&2
    exit 1
  fi
done
mkdir -p "$state" "$bin"
stage="$(mktemp -d "$state/install.XXXXXXXX")"
trap 'rm -rf -- "$stage"' EXIT
uv venv --python 3.12 --relocatable "$stage/.venv"
uv pip install --python "$stage/.venv/bin/python" 'cryptography==51.0.1' 'websockets==17.4' 'python-socks==3.2.2' 'certifi==2026.11.20'
rev=1ac9c405169f719d8cea52755c2105275df2a38e
git init -q "$stage/source"
git -C "$stage/source" fetch -q --depth=1 https://github.com/facebookincubator/muse-gadget-sdk.git "$rev"
git -C "$stage/source" archive "$rev" linux/src/musegadget | tar -x -C "$stage" --strip-components=2
mkdir "$stage/empty-certs"
cp cc_mcp.py cc_router.py bidirectional.py test_router.py muse-cc muse-cc.service bridge.py link_socket.py test_bridge.py test_link.py muse-remote muse-bridge SKILL.md SDK-LICENSE "$stage/"
chmod 700 "$stage/muse-cc" "$stage/muse-bridge" "$stage/muse-remote"
"$stage/.venv/bin/python" -B "$stage/test_bridge.py"
"$stage/.venv/bin/python" -B "$stage/test_link.py"
"$stage/.venv/bin/python" -B "$stage/test_router.py"
mkdir -p "$app"
mv "$stage"/{cc_mcp.py,cc_router.py,bidirectional.py,test_router.py,muse-cc,muse-cc.service,.venv,empty-certs,musegadget,bridge.py,link_socket.py,test_bridge.py,test_link.py,muse-remote,muse-bridge,SKILL.md,SDK-LICENSE} "$app/"
ln -s "$app/muse-cc" "$bin/muse-cc"
ln -s "$app/muse-bridge" "$bin/muse-bridge"
for root in "$HOME/.agents/skills" "$HOME/.claude/skills"; do
  mkdir -p "$root/muse-decision"
  cp SKILL.md "$root/muse-decision/"
done
"$bin/muse-bridge" --help
