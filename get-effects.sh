#!/bin/sh
# Downloads the transitions of https://gl-transitions.com into the folder effects, always
# the version that was measured for photoframe/effects.tsv. Each file names its author
# and license (MIT, or BSD for a few).
version=938f483816ad85bfb93d5ea20201e9be211f3d07
cd "$(dirname "$(readlink -f "$0")")" || exit 1
[ -e effects ] && { echo "The folder effects is already there. Remove it to download again."; exit 0; }
new=$(mktemp -d ./effects.XXXXXX) || exit 1
trap 'rm -rf "$new"' EXIT
address=https://github.com/gl-transitions/gl-transitions/archive/$version.tar.gz
{ if command -v curl >/dev/null; then curl -fsSL "$address"; else wget -qO- "$address"; fi; } | tar -xzf - -C "$new" &&
	from=$new/gl-transitions-$version && [ -e "$from/LICENSE" ] && cp "$from/LICENSE" "$from/transitions/" &&
	chmod 755 "$from/transitions" && mv "$from/transitions" effects || { echo "The download failed." >&2; exit 1; }
echo "$(ls effects | grep -c 'glsl$') transitions are in $(pwd)/effects"
