#!/bin/bash
# Ports entry (BananaOS): Metroid Zero Mission on the top panel, its touch companion on the bottom one. See README.md.
# Run with bash, so it works even if the files lost their permissions on the way over SMB.
D="$(cd "$(dirname "$0")" && pwd)"
exec bash "$D/zm-companion/launch.sh" "$@"
