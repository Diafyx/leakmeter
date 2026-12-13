#!/usr/bin/env bash
# Download the engines the proof of concept needs into .tools/ in this repository.
# Linux x86-64 only. Nothing is installed on the system.
set -euo pipefail

TOOLS="${1:-$(cd "$(dirname "$0")/.." && pwd)/.tools}"
mkdir -p "$TOOLS"
DOWNLOADS="$(mktemp -d "$TOOLS/download.XXXXXX")"
trap 'rm -rf "$DOWNLOADS"' EXIT

fetch() { # name, url, sha256
  echo "Downloading $1"
  curl -fsSL --proto '=https' --retry 3 -o "$DOWNLOADS/$1" "$2"
  echo "$3  $DOWNLOADS/$1" | sha256sum --check --quiet
}

fetch cbmc.deb \
  https://github.com/diffblue/cbmc/releases/download/cbmc-6.11.0/ubuntu-24.04-cbmc-6.11.0-Linux.deb \
  b3721aa541038384d7801ea3aeabbcddc3e8845ac8f1cbff637cf8dec7481ac8
fetch ganak.tar.gz \
  https://github.com/meelgroup/ganak/releases/download/release/v2.10.1/ganak-v2.10.1-linux-amd64.tar.gz \
  9617bb3e9ddccb50169ee53f5565dcbb76c6fc31d420376d40e1a88861e1a63f
fetch approxmc.tar.gz \
  https://github.com/meelgroup/approxmc/releases/download/release/v4.4.2/approxmc-v4.4.2-linux-amd64.tar.gz \
  6fb745299a9d60abec1645b249dba145108d052f0f78b543e0505b5bf1d1365e

mkdir -p "$TOOLS/cbmc" "$TOOLS/ganak" "$TOOLS/approxmc"
dpkg -x "$DOWNLOADS/cbmc.deb" "$TOOLS/cbmc"
tar -xzf "$DOWNLOADS/ganak.tar.gz" -C "$TOOLS/ganak"
tar -xzf "$DOWNLOADS/approxmc.tar.gz" -C "$TOOLS/approxmc"

"$TOOLS/cbmc/usr/bin/cbmc" --version
echo "Engines are ready in $TOOLS"
