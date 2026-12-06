#!/bin/bash
exec bash "$(cd "$(dirname "$0")" && pwd)/companion-selftest/selftest.sh"
