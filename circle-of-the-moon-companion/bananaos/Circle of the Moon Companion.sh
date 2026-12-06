#!/bin/bash
# Ports entry (BananaOS): Circle of the Moon on the top panel, its touch companion on the bottom one. See README.md.
# Run with bash, so it works even if the files lost their permissions on the way over SMB.
D="$(cd "$(dirname "$0")" && pwd)"
exec bash "$D/cotm-companion/launch.sh" "$@"
