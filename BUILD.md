# Building and Verifying Joker 2

Joker 2 ships a single cross-platform build orchestrator at `scripts/build.py` and a thin POSIX
`Makefile` wrapper that delegates every target to it.

## Prerequisites

- **Python 3.12+** and **[uv](https://docs.astral.sh/uv/)** (`uv sync --locked`)
- **Git submodules** for Monad tokens and Slate v3 (`git submodule update --init`)
- **Node.js 22+** for `slate-setup` and `slate` targets (`scripts/build.py` auto-discovers
  `node`/`npm`/`npx` from `PATH`, `NODE_DIR` in `.env`, `%NVM_SYMLINK%`, `%NVM_HOME%`,
  and `%ProgramFiles%\nodejs`)
- **Optional — .NET SDK 8+** and **Nuclear Option + BepInEx 5** for the optional C# telemetry plugin
- **Optional — `luacheck` or Docker** for `lua-lint`

## Common Commands

Use `uv run python scripts/build.py <target>` directly on Windows PowerShell, or `make <target>`
where GNU Make is installed:

| Target | Command | Description |
| --- | --- | --- |
| `check` *(default)* | `uv run python scripts/build.py` | Runs `tokens --check`, `slate --check`, `lint`, `typecheck`, `test`, and `pages --check`. |
| `all` | `uv run python scripts/build.py all` | Runs `check`, `lua-lint` (when `luacheck` or Docker daemon is available), `wheel`, `mutations --campaign all`, and `plugin` (skips plugin gracefully if prerequisites are absent unless `--strict-plugin` is passed). |
| `tokens` | `uv run python scripts/build.py tokens [--check]` | Regenerates or verifies `ui_tokens.py` and `dcsctl-chat-hook.lua` from `design-tokens/build/monad.css`. |
| `slate-setup` | `uv run python scripts/build.py slate-setup` | Installs `slate-tool` npm packages and compiles `slate-tool/vscode-extension`. |
| `slate` | `uv run python scripts/build.py slate [--check]` | Compiles `slate/` to `src/` (or checks zero drift in a temp directory with `--check`) and runs `slate_verify_ci.js`. |
| `lint` | `uv run python scripts/build.py lint` | Runs `ruff check .` and `ruff format --check .`. |
| `typecheck` | `uv run python scripts/build.py typecheck` | Runs strict `mypy` across `src/` and `tests/`. |
| `test` | `uv run python scripts/build.py test` | Runs `pytest --cov --cov-report=term-missing` (100% statement and branch coverage gate). |
| `wheel` | `uv run python scripts/build.py wheel` | Builds `dist/*.whl` via `uv build` and smoke-installs it into an isolated `.smoke` venv. |
| `mutations` | `uv run python scripts/build.py mutations --campaign <name>` | Runs focused guard mutations (`greptile`, `natural`, `catalogue-dialogue`, `mission`, or `all`). |
| `lua-lint` | `uv run python scripts/build.py lua-lint` | Lints `src/dcsctl/lua` with local `luacheck` or the pinned `ghcr.io/lunarmodules/luacheck` Docker image. |
| `plugin` | `uv run python scripts/build.py plugin [--game-dir PATH] [--strict-plugin] [--install]` | Compiles `plugins/nuclear-option-telemetry/JokerTelemetryPlugin.csproj` in Release mode (`-warnaserror`) and optionally installs the DLL into `<GameDir>\BepInEx\plugins\`. |
| `pages` | `uv run python scripts/build.py pages [--check]` | Assembles `build/site/` from `site/`, pinned Monad assets, evidence plots, `version.json`, and `.nojekyll`. `--check` validates Monad byte parity, 3-way `version.json` / `assets/version.json` / `pyproject.toml` parity, relative HTML links/anchors, and strict Monad CSS rules. |
| `pages-serve` | `uv run python scripts/build.py pages-serve [--port 8000]` | Runs `pages --check` and serves `build/site/` locally at `http://127.0.0.1:<port>/`. |
| `version-check` | `uv run python scripts/build.py version-check [--check]` | Checks both Joker 2 (`joker2 version-check`) and Monad System (`design-tokens/src/version_check.py`) against their published GitHub Pages manifests (`--check` enables `--strict` mode). |
| `clean` | `uv run python scripts/build.py clean` | Removes `build/`, `dist/`, `.smoke/`, coverage artifacts, and C# `bin/`/`obj/` outputs. |

## Nuclear Option BepInEx Plugin

`plugins/nuclear-option-telemetry/JokerTelemetryPlugin.csproj` targets `netstandard2.1` and resolves
`GameDir` in order:

1. CLI flag `--game-dir PATH` (or MSBuild `-p:GameDir=...`)
2. Environment variable `NUCLEAR_OPTION_DIR` (or `.env`)
3. Steam `libraryfolders.vdf` auto-discovery / default `C:\Program Files (x86)\Steam\steamapps\common\Nuclear Option`

Build directly with .NET:

```powershell
dotnet build plugins/nuclear-option-telemetry/JokerTelemetryPlugin.csproj -c Release
```

Or build and install via the build CLI:

```powershell
uv run python scripts/build.py plugin --strict-plugin --install
```

## GitHub Pages Workflow

`.github/workflows/pages.yml` checks out submodules, runs
`uv run python scripts/build.py pages --check`, and deploys `build/site/` via GitHub Actions Pages.
Every CSS rule in `site/style.css` is gated for zero hardcoded hex colors, zero non-zero
`border-radius`, and zero colored accent edge borders.
