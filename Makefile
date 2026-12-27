# SPDX-License-Identifier: GPL-3.0-or-later
# Thin POSIX wrapper around scripts/build.py.

PYTHON ?= uv run python
BUILD := $(PYTHON) scripts/build.py
CAMPAIGN ?= greptile
PORT ?= 8000
GAME_DIR ?=
STRICT_PLUGIN ?=

PLUGIN_FLAGS := $(if $(GAME_DIR),--game-dir "$(GAME_DIR)") $(if $(STRICT_PLUGIN),--strict-plugin)

.PHONY: check all tokens tokens-check slate-setup slate slate-check \
        lint typecheck test wheel mutations lua-lint \
        plugin plugin-install pages pages-check pages-serve \
        version-check version-check-strict clean help

check:
	$(BUILD) check

all:
	$(BUILD) all $(PLUGIN_FLAGS)

tokens:
	$(BUILD) tokens

tokens-check:
	$(BUILD) tokens --check

slate-setup:
	$(BUILD) slate-setup

slate:
	$(BUILD) slate

slate-check:
	$(BUILD) slate --check

lint:
	$(BUILD) lint

typecheck:
	$(BUILD) typecheck

test:
	$(BUILD) test

wheel:
	$(BUILD) wheel

mutations:
	$(BUILD) mutations --campaign $(CAMPAIGN)

lua-lint:
	$(BUILD) lua-lint

plugin:
	$(BUILD) plugin $(PLUGIN_FLAGS)

plugin-install:
	$(BUILD) plugin $(PLUGIN_FLAGS) --install

pages:
	$(BUILD) pages

pages-check:
	$(BUILD) pages --check

pages-serve:
	$(BUILD) pages-serve --port $(PORT)

version-check:
	$(BUILD) version-check

version-check-strict:
	$(BUILD) version-check --check

clean:
	$(BUILD) clean

help:
	$(BUILD) --help
