#!/usr/bin/env bash
# Deploys the fixture bundle.
set -euo pipefail

source ./common.sh
. "$HOME/.config/fixture.sh"

TARGET_DIR=/srv/fixture
export BUNDLE_NAME="bundle"
readonly RETRIES=3
declare -r TIMEOUT=30
lowercase_value=1

# Copies one file.
# Takes the file name.
copy_one() {
  cp "$1" "$TARGET_DIR/"
}

function cleanup {
  rm -rf "$TARGET_DIR/tmp"
}

function check() (
  test -d "$TARGET_DIR"
)

if [ -n "${DEBUG:-}" ]; then
  VERBOSE=1
  trace() { echo "$*" >&2; }
fi

copy_one() {
  cp -v "$1" "$TARGET_DIR/"
}
