#!/bin/sh
set -eu

case "$(uname -s)" in
    Darwin) bin="$HOME/bin" ;;
    Linux|*BSD|DragonFly|SunOS|AIX) bin="$HOME/.local/bin" ;;
    *) echo "Unsupported platform: $(uname -s)" >&2; exit 1 ;;
esac

repo="${XDG_DATA_HOME:-$HOME/.local/share}/loko/cli"
if [ -e "$bin/loko" ] || [ -L "$bin/loko" ]; then
    echo "$bin/loko already exists. For an existing installation, run loko self-update." >&2
    exit 1
fi

python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else "Loko requires Python 3.9 or newer")'
mkdir -p "$bin"
git clone https://github.com/vrielsa/loko.git "$repo"
ln -s "$repo/loko" "$bin/loko"
echo "Installed Loko at $bin/loko"
case ":$PATH:" in
    *:"$bin":*) ;;
    *) echo "Add this to your shell configuration: export PATH=\"$bin:\$PATH\"" ;;
esac
exec "$bin/loko" self-update
