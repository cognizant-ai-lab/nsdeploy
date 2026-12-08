#!/usr/bin/env bash

#
# This script builds the browser runtime and then runs the basic pytest suite. The runtime is build output
# (runtime-build/runtime/*.ts compiles into nsdeploy/runtime/), and the launcher, generator and bundler tests
# read it, so CI passes this script to the shared quality gate as its test command.
# Extra arguments are passed to pytest.

# See https://www.gnu.org/software/bash/manual/html_node/The-Set-Builtin.html for what these do
set -o errexit
set -o errtrace
set -o nounset
set -o pipefail

# Build only the TypeScript runtime: the Python tests need its files, not the neuro-san bundle.
# `corepack yarn` runs the Yarn that package.json's packageManager names, even where a different
# global yarn is first on the PATH.
(cd runtime-build && corepack yarn install --immutable && corepack yarn build:runtime)

pytest --verbose -m "not integration and not smoke" -n auto "$@"
