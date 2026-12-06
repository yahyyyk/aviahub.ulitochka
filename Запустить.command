#!/bin/sh
set -eu
project=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
exec "$project/run.sh" serve --port 0 --open
