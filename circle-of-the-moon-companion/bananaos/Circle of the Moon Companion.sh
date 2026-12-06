#!/bin/bash
# Ports entry (BananaOS): Castlevania - Circle of the Moon on the top panel, its touch companion on the bottom one.
# Run with bash, so it works even if the files lost their permissions on the way over SMB.
D="$(cd "$(dirname "$0")" && pwd)"
exec bash "$D/cotm-companion/launch.sh" "$@"
