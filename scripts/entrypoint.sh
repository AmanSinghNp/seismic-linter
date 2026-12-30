#!/bin/bash
set -e

# Turn the action inputs (environment variables) into options. Arrays keep the shell
# from expanding wildcards in them.
extra_args=()

if [ "$INPUT_FAIL_ON_ERROR" = "false" ]; then
    extra_args+=(--no-fail-on-error)
fi
if [ -n "$INPUT_IGNORE" ]; then
    read -ra rules <<< "$INPUT_IGNORE"
    extra_args+=(--ignore "${rules[@]}")
fi
if [ -n "$INPUT_FAIL_ON" ]; then
    read -ra rules <<< "$INPUT_FAIL_ON"
    extra_args+=(--fail-on "${rules[@]}")
fi

# The arguments from action.yml come first, so the path is not read as a rule ID
exec seismic-linter "$@" "${extra_args[@]}"
