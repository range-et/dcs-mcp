# SPDX-License-Identifier: GPL-3.0-or-later
"""Cross-platform build, verification, plugin, and GitHub Pages CLI for Joker 2."""

from __future__ import annotations

import argparse
import dataclasses
import functools
import http.server
import importlib.util
import json
import os
import re
import shutil
import subprocess  # noqa: TID251 - build orchestrator runs repo toolchains, never sim commands
import sys
import tempfile
import tomllib
from collections.abc import Callable, Sequence
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_CSPROJ = REPO_ROOT / "plugins" / "nuclear-option-telemetry" / "JokerTelemetryPlugin.csproj"
PLUGIN_TESTS_CSPROJ = (
    REPO_ROOT / "plugins" / "nuclear-option-telemetry" / "tests" / "JokerTelemetry.Tests.csproj"
)
PLUGIN_DLL = (
    REPO_ROOT
    / "plugins"
    / "nuclear-option-telemetry"
    / "bin"
    / "Release"
    / "netstandard2.1"
    / "JokerTelemetryPlugin.dll"
)
DEFAULT_NUCLEAR_OPTION_DIR = Path(r"C:\Program Files (x86)\Steam\steamapps\common\Nuclear Option")
LUACHECK_IMAGE = (
    "ghcr.io/lunarmodules/luacheck@"
    "sha256:46601a794d24e86dda2a94d957cfba6a451db7c0f4f61f8abe04c4fcd5184e0f"
)
MUTATION_CAMPAIGNS = ("natural", "catalogue-dialogue", "mission", "greptile")
BANNED_ACCENT_BORDER_TOKENS = (
    "--strata-interactive",
    "--strata-info",
    "--strata-error",
    "--strata-warning",
    "--strata-success",
)
EXTERNAL_SCHEMES = ("http://", "https://", "mailto:", "tel:", "data:", "javascript:")

TARGETS = (
    "check",
    "all",
    "tokens",
    "slate-setup",
    "slate",
    "lint",
    "typecheck",
    "test",
    "wheel",
    "mutations",
    "lua-lint",
    "plugin",
    "pages",
    "pages-serve",
    "version-check",
    "clean",
)


class BuildError(RuntimeError):
    """Raised when a build step or verification gate fails."""


@dataclasses.dataclass(frozen=True)
class BuildOptions:
    """Normalized CLI options passed to build target handlers."""

    check: bool = False
    campaign: str = "greptile"
    game_dir: Path | None = None
    strict_plugin: bool = False
    install: bool = False
    port: int = 8000


class _HtmlLinkCollector(HTMLParser):
    """Collect relative asset references, element IDs, and class names from HTML."""

    def __init__(self) -> None:
        super().__init__()
        self.refs: list[tuple[str, str]] = []
        self.ids: set[str] = set()
        self.classes: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for name, value in attrs:
            if not value:
                continue
            if name in {"href", "src"}:
                self.refs.append((name, value))
            elif name == "id":
                self.ids.add(value)
            elif name == "class":
                self.classes.update(value.split())


def _run(
    cmd: Sequence[str],
    *,
    cwd: Path = REPO_ROOT,
    env: dict[str, str] | None = None,
) -> None:
    printable = " ".join(cmd)
    print(f"+ {printable}", flush=True)
    result = subprocess.run(  # noqa: S603 - explicit tool paths and fixed repo commands
        list(cmd),
        cwd=cwd,
        env=env,
        check=False,
    )
    if result.returncode != 0:
        raise BuildError(f"Command failed with exit code {result.returncode}: {printable}")


def _resolve_uv() -> str:
    uv_bin = shutil.which("uv")
    if uv_bin is None:
        raise BuildError("`uv` not found on PATH. Install uv from https://docs.astral.sh/uv/.")
    return uv_bin


def _uv_run(*args: str) -> list[str]:
    return [_resolve_uv(), "run", *args]


def _load_env_config() -> Any:
    script = REPO_ROOT / "src" / "dcsctl" / "core" / "env_config.py"
    spec = importlib.util.spec_from_file_location("dcsctl_env_config", script)
    if spec is None or spec.loader is None:
        raise BuildError(f"Unable to load {script}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_local_env() -> None:
    _load_env_config().load_dotenv(REPO_ROOT / ".env")


def _windows_node_dirs() -> list[Path]:
    dirs: list[Path] = []
    if nvm_symlink := os.environ.get("NVM_SYMLINK"):
        dirs.append(Path(nvm_symlink))
    dirs.append(Path(r"C:\nvm4w\nodejs"))
    if program_files := os.environ.get("PROGRAMFILES"):
        dirs.append(Path(program_files) / "nodejs")
    if nvm_home := os.environ.get("NVM_HOME"):
        home_path = Path(nvm_home)
        if home_path.is_dir():
            dirs.extend(sorted((p for p in home_path.iterdir() if p.is_dir()), reverse=True))
    return dirs


def _find_node_tool(tool: str) -> tuple[str, dict[str, str]]:
    found = shutil.which(tool)
    if found is not None:
        resolved = str(Path(found).resolve()) if not Path(found).is_absolute() else found
        return resolved, os.environ.copy()
    if sys.platform == "win32":
        suffixes: tuple[str, ...] = (".exe", ".cmd") if tool == "node" else (".cmd", ".exe")
    else:
        suffixes = ("",)
    dirs: list[Path] = []
    if node_dir := os.environ.get("NODE_DIR"):
        dirs.append(Path(node_dir))
    if sys.platform == "win32":
        dirs.extend(_windows_node_dirs())
    for directory in dirs:
        resolved_dir = directory.resolve()
        for suffix in suffixes:
            candidate = resolved_dir / f"{tool}{suffix}"
            if candidate.is_file():
                env = os.environ.copy()
                env["PATH"] = f"{resolved_dir}{os.pathsep}{env.get('PATH', '')}"
                return str(candidate), env
    raise BuildError(
        f"`{tool}` not found on PATH, NODE_DIR, or standard NVM paths. "
        "Install Node.js 22+ or set NODE_DIR / NVM_SYMLINK."
    )


def _load_token_renderer() -> Callable[[str], tuple[str, str]]:
    script_path = REPO_ROOT / "scripts" / "generate_ui_tokens.py"
    spec = importlib.util.spec_from_file_location("joker_generate_ui_tokens", script_path)
    if spec is None or spec.loader is None:
        raise BuildError(f"Could not load token generator: {script_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    render_fn = getattr(module, "render", None)
    if not callable(render_fn):
        raise BuildError(f"{script_path} does not expose a callable render()")
    return render_fn  # type: ignore[no-any-return]


def cmd_tokens(opts: BuildOptions) -> None:
    css_path = REPO_ROOT / "design-tokens" / "build" / "monad.css"
    if not css_path.is_file():
        raise BuildError(
            f"Missing {css_path}. Run `git submodule update --init design-tokens` first."
        )
    if not opts.check:
        _run(_uv_run("python", str(REPO_ROOT / "scripts" / "generate_ui_tokens.py")))
        return

    render_fn = _load_token_renderer()
    expected_py, expected_lua = render_fn(css_path.read_text(encoding="utf-8"))
    ui_tokens_path = REPO_ROOT / "src" / "dcsctl" / "adapters" / "ui_tokens.py"
    lua_hook_path = REPO_ROOT / "src" / "dcsctl" / "lua" / "dcsctl-chat-hook.lua"

    actual_py = ui_tokens_path.read_text(encoding="utf-8")
    if actual_py != expected_py:
        raise BuildError(
            f"{ui_tokens_path.relative_to(REPO_ROOT)} is out of sync with monad.css. "
            "Run `uv run python scripts/build.py tokens`."
        )
    lua_text = lua_hook_path.read_text(encoding="utf-8")
    match = re.search(r"-- BEGIN GENERATED MONAD.*?-- END GENERATED MONAD", lua_text, flags=re.S)
    if match is None or match.group(0) != expected_lua:
        raise BuildError(
            f"{lua_hook_path.relative_to(REPO_ROOT)} Monad block is out of sync with monad.css. "
            "Run `uv run python scripts/build.py tokens`."
        )
    print("OK: generated UI tokens match pinned design-tokens/build/monad.css.")


def cmd_slate_setup(_opts: BuildOptions) -> None:
    slate_root = REPO_ROOT / "slate-tool"
    if not (slate_root / "package.json").is_file():
        raise BuildError("Missing slate-tool submodule. Run `git submodule update --init`.")
    npm_bin, npm_env = _find_node_tool("npm")
    npx_bin, npx_env = _find_node_tool("npx")
    _run([npm_bin, "ci", "--prefix", str(slate_root), "--ignore-scripts"], env=npm_env)
    _run([npm_bin, "ci", "--prefix", str(slate_root / "vscode-extension")], env=npm_env)
    _run(
        [
            npx_bin,
            "--prefix",
            str(slate_root / "vscode-extension"),
            "tsc",
            "-p",
            str(slate_root / "vscode-extension"),
        ],
        env=npx_env,
    )


def _verify_slate_no_drift(node_bin: str, node_env: dict[str, str], compile_script: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="joker2-slate-check-") as tmp:
        tmp_src = Path(tmp) / "src"
        _run([node_bin, str(compile_script), str(REPO_ROOT), str(tmp_src)], env=node_env)
        drifted: list[str] = []
        for generated in sorted(tmp_src.rglob("*")):
            if not generated.is_file():
                continue
            rel = generated.relative_to(tmp_src)
            existing = REPO_ROOT / "src" / rel
            if not existing.is_file():
                drifted.append(f"missing src/{rel.as_posix()}")
                continue
            gen_text = generated.read_text(encoding="utf-8").replace("\r\n", "\n")
            cur_text = existing.read_text(encoding="utf-8").replace("\r\n", "\n")
            if gen_text != cur_text:
                drifted.append(f"drifted src/{rel.as_posix()}")
        if drifted:
            summary = "\n  - ".join(drifted)
            raise BuildError(
                "Slate compiled output differs from checked-in src/:\n"
                f"  - {summary}\n"
                "Run `uv run python scripts/build.py slate`."
            )


def cmd_slate(opts: BuildOptions) -> None:
    compile_script = REPO_ROOT / "slate-tool" / "scripts" / "compile-slate.js"
    verify_script = (
        REPO_ROOT / "slate-tool" / "vscode-extension" / "out" / "cli" / "slate_verify_ci.js"
    )
    if not verify_script.is_file():
        raise BuildError(
            "Slate extension is not compiled yet. "
            "Run `uv run python scripts/build.py slate-setup` first."
        )
    node_bin, node_env = _find_node_tool("node")
    if opts.check:
        _verify_slate_no_drift(node_bin, node_env, compile_script)
    else:
        _run([node_bin, str(compile_script), str(REPO_ROOT), str(REPO_ROOT / "src")], env=node_env)
    _run([node_bin, str(verify_script), "--workspace", str(REPO_ROOT)], env=node_env)


def cmd_lint(_opts: BuildOptions) -> None:
    _run(_uv_run("ruff", "check", "."))
    _run(_uv_run("ruff", "format", "--check", "."))


def cmd_typecheck(_opts: BuildOptions) -> None:
    _run(_uv_run("mypy"))


def cmd_test(_opts: BuildOptions) -> None:
    _run(_uv_run("pytest", "--cov", "--cov-report=term-missing", "-p", "no:cacheprovider"))


def cmd_wheel(_opts: BuildOptions) -> None:
    uv_bin = _resolve_uv()
    dist_dir = REPO_ROOT / "dist"
    smoke_dir = REPO_ROOT / ".smoke"
    if dist_dir.exists():
        shutil.rmtree(dist_dir)
    if smoke_dir.exists():
        shutil.rmtree(smoke_dir)
    _run([uv_bin, "build"])
    wheels = sorted(dist_dir.glob("*.whl"))
    if not wheels:
        raise BuildError("`uv build` produced no wheel in dist/.")
    try:
        _run([uv_bin, "venv", str(smoke_dir)])
        smoke_bin = smoke_dir / ("Scripts" if sys.platform == "win32" else "bin")
        smoke_py = smoke_bin / ("python.exe" if sys.platform == "win32" else "python")
        smoke_joker2 = smoke_bin / ("joker2.exe" if sys.platform == "win32" else "joker2")
        smoke_mcp = smoke_bin / ("joker2-mcp.exe" if sys.platform == "win32" else "joker2-mcp")
        _run([uv_bin, "pip", "install", "--python", str(smoke_py), str(wheels[-1])])
        _run([str(smoke_py), "-m", "dcsctl", "capabilities", "--json"])
        _run([str(smoke_joker2), "--help"])
        _run([str(smoke_joker2), "version-check", "--skip-remote"])
        _run([str(smoke_mcp), "--help"])
        pkg_check = (
            "from importlib.resources import files; root = files('dcsctl'); "
            "assert 'protocol 1' in root.joinpath('lua', 'dcsctl-hook.lua').read_text(); "
            "assert root.joinpath('lua', 'dcsctl-chat-hook.lua').is_file(); "
            "assert root.joinpath('assets', 'version.json').is_file()"
        )
        _run([str(smoke_py), "-c", pkg_check])
    finally:
        if smoke_dir.exists():
            shutil.rmtree(smoke_dir)


def cmd_mutations(opts: BuildOptions) -> None:
    campaigns = MUTATION_CAMPAIGNS if opts.campaign == "all" else (opts.campaign,)
    out_dir = REPO_ROOT / "build" / "mutations"
    out_dir.mkdir(parents=True, exist_ok=True)
    script = str(REPO_ROOT / "scripts" / "check_natural_mutations.py")
    for campaign in campaigns:
        output_file = out_dir / f"{campaign}-mutations.json"
        _run(_uv_run("python", script, "--campaign", campaign, "--output", str(output_file)))


def cmd_lua_lint(_opts: BuildOptions) -> None:
    lua_dir = REPO_ROOT / "src" / "dcsctl" / "lua"
    luacheck_args = [
        "--std",
        "lua51",
        "--globals",
        "Sim",
        "DCS",
        "Export",
        "lfs",
        "net",
        "--max-line-length",
        "120",
    ]
    if luacheck_bin := shutil.which("luacheck"):
        _run([luacheck_bin, str(lua_dir), *luacheck_args])
        return
    if docker_bin := shutil.which("docker"):
        _run(
            [
                docker_bin,
                "run",
                "--rm",
                "-v",
                f"{REPO_ROOT}:/repo:ro",
                LUACHECK_IMAGE,
                "/repo/src/dcsctl/lua",
                *luacheck_args,
            ]
        )
        return
    raise BuildError("Neither `luacheck` nor `docker` was found on PATH.")


def _resolve_game_dir(override: Path | None) -> Path:
    if override is not None:
        return override
    if env_dir := os.environ.get("NUCLEAR_OPTION_DIR"):
        return Path(env_dir)
    env_cfg = _load_env_config()
    for vdf in (
        Path(r"C:\Program Files (x86)\Steam\steamapps\libraryfolders.vdf"),
        Path(r"C:\Program Files\Steam\steamapps\libraryfolders.vdf"),
    ):
        if vdf.is_file():
            text = vdf.read_text(encoding="utf-8", errors="replace")
            for lib in env_cfg.parse_steam_library_paths(text):
                cand = lib / "steamapps" / "common" / "Nuclear Option"
                if (cand / "NuclearOption.exe").is_file():
                    return cand
    return DEFAULT_NUCLEAR_OPTION_DIR


def _plugin_prerequisites_missing(game_dir: Path) -> list[str]:
    missing: list[str] = []
    if shutil.which("dotnet") is None:
        missing.append("dotnet SDK on PATH")
    required_dlls = (
        game_dir / "BepInEx" / "core" / "BepInEx.dll",
        game_dir / "NuclearOption_Data" / "Managed" / "UnityEngine.dll",
        game_dir / "NuclearOption_Data" / "Managed" / "UnityEngine.CoreModule.dll",
    )
    missing.extend(str(dll) for dll in required_dlls if not dll.is_file())
    return missing


def _dotnet_test_tfm(dotnet_bin: str) -> str:
    try:
        probe = subprocess.run(  # noqa: S603 - fixed local SDK version probe
            [dotnet_bin, "--version"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return "net8.0"
    major = (probe.stdout.strip().split(".", 1)[0] or "8").strip()
    return f"net{major}.0" if major.isdigit() else "net8.0"


def cmd_plugin(opts: BuildOptions) -> None:
    dotnet_bin = shutil.which("dotnet")
    if dotnet_bin is not None and PLUGIN_TESTS_CSPROJ.is_file():
        tfm = _dotnet_test_tfm(dotnet_bin)
        _run(
            [
                dotnet_bin,
                "run",
                "--project",
                str(PLUGIN_TESTS_CSPROJ),
                "-c",
                "Release",
                "--nologo",
                "-p:TreatWarningsAsErrors=true",
                f"-p:TestTargetFramework={tfm}",
            ]
        )
    game_dir = _resolve_game_dir(opts.game_dir).resolve()
    missing = _plugin_prerequisites_missing(game_dir)
    if missing:
        detail = ", ".join(missing)
        if opts.strict_plugin or opts.install:
            raise BuildError(f"Nuclear Option plugin build prerequisites missing: {detail}")
        print(f"SKIP: Nuclear Option plugin build ({detail}).", flush=True)
        return

    if dotnet_bin is None:
        raise BuildError("`dotnet` not found on PATH.")
    _run(
        [
            dotnet_bin,
            "build",
            str(PLUGIN_CSPROJ),
            "-c",
            "Release",
            "--nologo",
            "-warnaserror",
            f"-p:GameDir={game_dir}",
        ]
    )
    if opts.install:
        dest_dir = game_dir / "BepInEx" / "plugins"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_dll = dest_dir / PLUGIN_DLL.name
        shutil.copy2(PLUGIN_DLL, dest_dll)
        print(f"Installed {PLUGIN_DLL.name} -> {dest_dll}")


def _assemble_pages(out_dir: Path) -> None:
    site_src = REPO_ROOT / "site"
    if not site_src.is_dir():
        raise BuildError(f"Missing site source directory: {site_src}")

    required_files = {
        "monad.css": REPO_ROOT / "design-tokens" / "build" / "monad.css",
        "monad.js": REPO_ROOT / "design-tokens" / "build" / "monad.js",
        "monad-LICENSE.txt": REPO_ROOT / "src" / "dcsctl" / "assets" / "monad-LICENSE.txt",
        "waypoints-08.png": REPO_ROOT / "docs" / "evidence" / "waypoints-08.png",
        "joker2-icon.png": REPO_ROOT / "src" / "dcsctl" / "assets" / "joker2-icon.png",
        "version.json": REPO_ROOT / "version.json",
    }
    for label, path in required_files.items():
        if not path.is_file():
            raise BuildError(f"Missing required Pages asset ({label}): {path}")

    if out_dir.exists():
        shutil.rmtree(out_dir)
    shutil.copytree(site_src, out_dir)

    monad_dir = out_dir / "assets" / "monad"
    monad_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(required_files["monad.css"], monad_dir / "monad.css")
    shutil.copy2(required_files["monad.js"], monad_dir / "monad.js")
    shutil.copy2(required_files["monad-LICENSE.txt"], monad_dir / "monad-LICENSE.txt")

    evidence_dir = out_dir / "assets" / "evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(required_files["waypoints-08.png"], evidence_dir / "waypoints-08.png")

    shutil.copy2(required_files["joker2-icon.png"], out_dir / "assets" / "joker2-icon.png")
    shutil.copy2(required_files["version.json"], out_dir / "version.json")
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")


def _check_monad_parity(out_dir: Path) -> list[str]:
    errors: list[str] = []
    for name in ("monad.css", "monad.js"):
        src = REPO_ROOT / "design-tokens" / "build" / name
        dst = out_dir / "assets" / "monad" / name
        if not dst.is_file() or dst.read_bytes() != src.read_bytes():
            errors.append(
                f"{dst.relative_to(REPO_ROOT)} does not match {src.relative_to(REPO_ROOT)}"
            )
    return errors


_ASCII_SEMVER_RE = re.compile(
    r"\Av?(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-(?:0|[1-9][0-9]*|[0-9]*[a-zA-Z-][0-9a-zA-Z-]*)"
    r"(?:\.(?:0|[1-9][0-9]*|[0-9]*[a-zA-Z-][0-9a-zA-Z-]*))*)?"
    r"(?:\+[0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*)?\Z",
    re.ASCII,
)


def _is_https_url(value: object) -> bool:
    if not isinstance(value, str):
        return False
    cand = value.strip()
    if not cand or any(ord(c) <= 0x20 or ord(c) >= 0x7F for c in cand):
        return False
    try:
        parsed = urlsplit(cand)
        port = parsed.port
    except ValueError:
        return False
    return bool(
        parsed.scheme == "https" and parsed.hostname and "@" not in parsed.netloc and port != 0
    )


def _check_version_parity(out_dir: Path) -> list[str]:
    errors: list[str] = []
    root_manifest = REPO_ROOT / "version.json"
    packaged_manifest = REPO_ROOT / "src" / "dcsctl" / "assets" / "version.json"
    site_manifest = out_dir / "version.json"
    root_bytes = root_manifest.read_bytes()
    for candidate in (packaged_manifest, site_manifest):
        if not candidate.is_file() or candidate.read_bytes() != root_bytes:
            errors.append(f"{candidate.relative_to(REPO_ROOT)} does not match version.json")
    try:
        data = json.loads(root_bytes.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        errors.append(f"version.json is not valid UTF-8 JSON: {exc}")
        return errors
    if not isinstance(data, dict):
        errors.append("version.json must contain a JSON object")
        return errors
    raw_ver = data.get("jokerVersion")
    if not isinstance(raw_ver, str) or not _ASCII_SEMVER_RE.match(raw_ver.strip()):
        errors.append(f"version.json jokerVersion must be valid SemVer 2.0.0: {raw_ver!r}")
        manifest_ver = ""
    else:
        manifest_ver = raw_ver.strip()
    raw_schema = data.get("schemaVersion")
    if raw_schema is not None and (
        not isinstance(raw_schema, int) or isinstance(raw_schema, bool) or raw_schema <= 0
    ):
        errors.append(f"version.json schemaVersion must be a positive integer: {raw_schema!r}")
    raw_min = data.get("minCompatibleVersion")
    if raw_min is not None and (
        not isinstance(raw_min, str) or not _ASCII_SEMVER_RE.match(raw_min.strip())
    ):
        errors.append(f"version.json minCompatibleVersion must be valid SemVer 2.0.0: {raw_min!r}")
    for field in ("manifestUrl", "releaseUrl"):
        if field in data and not _is_https_url(data[field]):
            errors.append(f"version.json {field} must be a clean HTTPS URL: {data[field]!r}")
    pyproject_data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project_ver = str(pyproject_data.get("project", {}).get("version", "")).strip()
    if manifest_ver and manifest_ver != project_ver:
        errors.append(
            f"version.json jokerVersion ({manifest_ver!r}) != "
            f"pyproject.toml version ({project_ver!r})"
        )
    return errors


def _check_html_links(out_dir: Path) -> list[str]:
    errors: list[str] = []
    out_resolved = out_dir.resolve()
    parsed: dict[Path, _HtmlLinkCollector] = {}
    html_files = sorted(out_dir.glob("*.html"))
    if not html_files:
        return ["No HTML files found in build/site/."]

    for html_file in html_files:
        collector = _HtmlLinkCollector()
        collector.feed(html_file.read_text(encoding="utf-8"))
        parsed[html_file.resolve()] = collector

    for html_file in html_files:
        collector = parsed[html_file.resolve()]
        if "atomos-stat" in collector.classes:
            errors.append(
                f"{html_file.name}: uses `.atomos-stat` (adds a top accent border); use `.specs`."
            )
        if "atomos-notice" in collector.classes:
            errors.append(
                f"{html_file.name}: uses `.atomos-notice` (adds a colored left accent border); "
                "use `.note`."
            )
        for attr, ref in collector.refs:
            if ref.startswith(EXTERNAL_SCHEMES):
                continue
            parts = urlsplit(ref)
            if not parts.path:
                if parts.fragment and parts.fragment not in collector.ids:
                    errors.append(f"{html_file.name}: missing local anchor #{parts.fragment}")
                continue
            target = (html_file.parent / parts.path).resolve()
            if not target.is_relative_to(out_resolved) or not target.is_file():
                errors.append(f"{html_file.name}: broken {attr}='{ref}'")
                continue
            if parts.fragment and target in parsed and parts.fragment not in parsed[target].ids:
                errors.append(
                    f"{html_file.name}: missing anchor #{parts.fragment} in {target.name}"
                )
    return errors


def _check_site_css(css_path: Path) -> list[str]:
    if not css_path.is_file():
        return [f"Missing stylesheet: {css_path}"]
    raw = css_path.read_text(encoding="utf-8")
    stripped = re.sub(r"/\*.*?\*/", "", raw, flags=re.S)
    errors: list[str] = []

    hex_matches = re.findall(r"#[0-9a-fA-F]{3,8}\b", stripped)
    if hex_matches:
        errors.append(f"{css_path.name}: hardcoded hex color(s) found: {', '.join(hex_matches)}")

    radius_pattern = re.compile(
        r"border(?:-(?:top|bottom)-(?:left|right))?-radius\s*:\s*([^;{}]+)",
        flags=re.I,
    )
    for match in radius_pattern.finditer(stripped):
        val = match.group(1).replace("!important", "").strip().lower()
        if val not in {"0", "0px"}:
            errors.append(f"{css_path.name}: forbidden non-zero border-radius: {match.group(0)}")

    edge_border_pattern = re.compile(
        r"(?:border-(?:top|bottom|left|right|block-start|block-end|inline-start|inline-end)"
        r"(?:-(?:color|width|style))?)"
        r"\s*:\s*([^;{}]+)",
        flags=re.I,
    )
    for match in edge_border_pattern.finditer(stripped):
        decl = match.group(0)
        for token in BANNED_ACCENT_BORDER_TOKENS:
            if token in decl:
                errors.append(f"{css_path.name}: forbidden colored accent edge border: {decl}")
    return errors


def cmd_pages(opts: BuildOptions) -> None:
    out_dir = REPO_ROOT / "build" / "site"
    _assemble_pages(out_dir)
    if not opts.check:
        print(f"Assembled GitHub Pages bundle at {out_dir}")
        return

    errors = [
        *_check_monad_parity(out_dir),
        *_check_version_parity(out_dir),
        *_check_html_links(out_dir),
        *_check_site_css(REPO_ROOT / "site" / "style.css"),
    ]
    if errors:
        joined = "\n  - ".join(errors)
        raise BuildError(f"GitHub Pages validation failed:\n  - {joined}")
    print(f"OK: GitHub Pages bundle verified at {out_dir}")


def cmd_pages_serve(opts: BuildOptions) -> None:
    out_dir = REPO_ROOT / "build" / "site"
    cmd_pages(dataclasses.replace(opts, check=True))
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(out_dir))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", opts.port), handler)
    print(f"Serving {out_dir} at http://127.0.0.1:{opts.port}/ (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped local Pages server.")
    finally:
        server.server_close()


def cmd_check(opts: BuildOptions) -> None:
    checked = dataclasses.replace(opts, check=True)
    cmd_tokens(checked)
    cmd_slate(checked)
    cmd_lint(checked)
    cmd_typecheck(checked)
    cmd_test(checked)
    cmd_pages(checked)


def _docker_daemon_ready() -> bool:
    docker_bin = shutil.which("docker")
    if not docker_bin:
        return False
    try:
        probe = subprocess.run(  # noqa: S603 - fixed docker daemon health probe
            [docker_bin, "info"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        return False
    return probe.returncode == 0


def cmd_all(opts: BuildOptions) -> None:
    cmd_check(opts)
    if shutil.which("luacheck") or _docker_daemon_ready():
        cmd_lua_lint(opts)
    else:
        print(
            "\n==> lua-lint (skipped: luacheck not installed and Docker daemon unavailable)",
            flush=True,
        )
    cmd_wheel(opts)
    cmd_mutations(opts)
    cmd_plugin(opts)


def cmd_version_check(opts: BuildOptions) -> None:
    strict_args = ("--strict",) if opts.check else ()
    commands: list[tuple[str, list[str]]] = [
        ("joker2", _uv_run("joker2", "version-check", *strict_args)),
    ]
    failures: list[str] = []
    monad_vc = REPO_ROOT / "design-tokens" / "src" / "version_check.py"
    if monad_vc.is_file():
        commands.append(
            (
                "monad",
                _uv_run("python", str(monad_vc), "--project-dir", str(REPO_ROOT), *strict_args),
            )
        )
    elif opts.check:
        failures.append(
            "monad: missing design-tokens/src/version_check.py "
            "(run `git submodule update --init design-tokens`)"
        )
    else:
        print(
            "SKIP: Monad version check (design-tokens/src/version_check.py not found).",
            flush=True,
        )
    for label, cmd in commands:
        try:
            _run(cmd)
        except BuildError as exc:
            failures.append(f"{label}: {exc}")
    if failures:
        raise BuildError(
            "Version check reported updates or errors:\n  - " + "\n  - ".join(failures)
        )


def cmd_clean(_opts: BuildOptions) -> None:
    targets = (
        REPO_ROOT / "build",
        REPO_ROOT / "dist",
        REPO_ROOT / ".smoke",
        REPO_ROOT / "greptile-mutations.json",
        REPO_ROOT / "plugins" / "nuclear-option-telemetry" / "bin",
        REPO_ROOT / "plugins" / "nuclear-option-telemetry" / "obj",
        REPO_ROOT / "plugins" / "nuclear-option-telemetry" / "tests" / "bin",
        REPO_ROOT / "plugins" / "nuclear-option-telemetry" / "tests" / "obj",
        REPO_ROOT / ".coverage",
        REPO_ROOT / "coverage.xml",
        REPO_ROOT / "htmlcov",
    )
    for path in targets:
        if path.is_dir():
            shutil.rmtree(path)
            print(f"Removed {path.relative_to(REPO_ROOT)}/")
        elif path.is_file():
            path.unlink()
            print(f"Removed {path.relative_to(REPO_ROOT)}")


DISPATCH: dict[str, Callable[[BuildOptions], None]] = {
    "check": cmd_check,
    "all": cmd_all,
    "tokens": cmd_tokens,
    "slate-setup": cmd_slate_setup,
    "slate": cmd_slate,
    "lint": cmd_lint,
    "typecheck": cmd_typecheck,
    "test": cmd_test,
    "wheel": cmd_wheel,
    "mutations": cmd_mutations,
    "lua-lint": cmd_lua_lint,
    "plugin": cmd_plugin,
    "pages": cmd_pages,
    "pages-serve": cmd_pages_serve,
    "version-check": cmd_version_check,
    "clean": cmd_clean,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build, verify, package, and assemble GitHub Pages for Joker 2."
    )
    parser.add_argument(
        "target",
        nargs="?",
        default="check",
        choices=TARGETS,
        help="Target to run (default: check).",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help=(
            "Verify without rewriting outputs (tokens, slate), validate output (pages), "
            "or enforce strict mode (version-check)."
        ),
    )
    parser.add_argument(
        "--campaign",
        default=None,
        choices=(*MUTATION_CAMPAIGNS, "all"),
        help="Mutation campaign (default: greptile for mutations, all for all).",
    )
    parser.add_argument(
        "--game-dir",
        type=Path,
        default=None,
        help="Nuclear Option install directory override for `plugin` target.",
    )
    parser.add_argument(
        "--strict-plugin",
        action="store_true",
        help="Fail instead of skipping when Nuclear Option DLLs or dotnet SDK are unavailable.",
    )
    parser.add_argument(
        "--install",
        action="store_true",
        help="Copy built JokerTelemetryPlugin.dll into <GameDir>/BepInEx/plugins/.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="Local HTTP port for `pages-serve` (default: 8000).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    _load_local_env()
    args = build_parser().parse_args(argv)
    campaign = (
        args.campaign
        if args.campaign is not None
        else ("all" if args.target == "all" else "greptile")
    )
    opts = BuildOptions(
        check=args.check,
        campaign=campaign,
        game_dir=args.game_dir,
        strict_plugin=args.strict_plugin,
        install=args.install,
        port=args.port,
    )
    try:
        DISPATCH[args.target](opts)
    except BuildError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
