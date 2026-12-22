# gdmcp CLI Reference

## Purpose

`gdmcp` is the shell-oriented companion to Godot MCP Native. MCP clients normally receive every enabled tool description and JSON Schema in their model context. `gdmcp` instead keeps the catalog inside a local process and exposes detailed schemas only when the agent asks for one specific tool.

The CLI and MCP adapters execute the same registered Godot callables through `ToolRegistry` and `ToolExecutor`.

## Server routes

| Method | Route | Purpose |
|---|---|---|
| GET | `/cli/v1/doctor` | Connection, version, project, runtime and catalog status |
| GET | `/cli/v1/catalog` | Compact tool summaries without input schemas |
| GET | `/cli/v1/tools/search` | Ranked tool discovery using `q` and `limit` |
| GET | `/cli/v1/tools/<name>` | One complete tool schema and policy |
| POST | `/cli/v1/tools/<name>/execute` | Execute one registered tool |

Requests use `X-GDMCP-API-Version: 1`. HTTP POST requests require `Content-Type: application/json` (optionally with parameters such as `charset=utf-8`). The bundled CLI sets this header automatically; unsupported media types return HTTP 415. The CLI API shares the MCP HTTP port and bearer-token authentication. It accepts loopback requests by default; remote access follows the plugin's existing remote-access setting.

## Discovery

```powershell
gdmcp --json doctor
gdmcp --json tools search "runtime scene tree" --limit 5
gdmcp --json tools schema get_runtime_scene_tree
```

The compact catalog deliberately excludes complete input and output schemas.

The `plugin_version` field returned by `doctor` is read from the installed
`addons/godot_mcp/plugin.cfg`, so it stays synchronized with the plugin
metadata instead of relying on a separate hard-coded value.

## Raw execution

```powershell
gdmcp --json tool-call get_project_info --args-json "{}"
```

Complex arguments should be stored in a file:

```powershell
gdmcp --json tool-call update_node_property `
  --args-file .gdmcp\update-node.json
```

Supported output controls are `--fields`, `--limit`, `--cursor`, `--depth`, `--max-bytes`, and `--out`.

## Domain commands

The CLI includes ~36 domain commands for editor state, scenes, nodes, scripts,
resources, project operations, logs, runtime inspection, and batch preview/apply.
Other registered tools are reachable through progressive
discovery: `tools search`, `tools schema`, `tool-call`.

### Scene operations

```powershell
gdmcp --json scenes current
gdmcp --json scenes list --limit 20
gdmcp --json scenes tree --depth 4 --fields path,type
gdmcp --json scenes resolve Player
```

### Node operations

```powershell
gdmcp --json nodes list --limit 20
gdmcp --json nodes get /root/Main/Player --fields position,visible
gdmcp --json nodes resolve Camera
gdmcp --json nodes create --parent /root --type Node2D --name Enemy
gdmcp --json nodes move /root/Main/Enemy --new-parent /root/World
gdmcp --json nodes rename /root/Main/Enemy --new-name Boss
gdmcp --json nodes properties set /root/Main/Player --property speed --value 300
```

### Script operations

```powershell
gdmcp --json scripts list --limit 20
gdmcp --json scripts list --limit 20 --cursor 20
gdmcp --json scripts read res://player.gd --lines 1:200
gdmcp --json scripts resolve player
gdmcp --json scripts create res://enemy.gd --script-type GDScript
gdmcp --json scripts validate res://player.gd
```

### Resource operations

```powershell
gdmcp --json resources list --limit 20 --cursor 20
gdmcp --json resources get res://player.tres
gdmcp --json resources get res://player.tres --fields resource_path,resource_name
gdmcp --json resources resolve icon
gdmcp --json resources where-used res://scenes/platform.tscn --max-depth 4 --limit 40
```

### Project and runtime

```powershell
gdmcp --json project info
gdmcp --json project settings --filter display/
gdmcp --json runtime tree --depth 3
gdmcp --json runtime nodes get /root/Main/Player
gdmcp --json runtime trace /root/Main/Player --properties position,score --frames 60
gdmcp --json runtime diagnose-animation /root/Main/Character/AnimationPlayer
```

The three diagnostics are read-only, so they do not need `--apply`.
`resources where-used` reads the saved project resource graph; review truncation flags
before treating its result as exhaustive. `runtime trace` records selected properties
on physics ticks. Start it before reproducing a transient bug; it does not send
input or launch the game. `runtime diagnose-animation` samples a running 3D
`AnimationPlayer`; pass `--skeleton-path` to pick one specific `Skeleton3D` in a
multi-rig scene. Both runtime commands target an active editor-launched game
with the runtime probe; `--session-id` selects a particular session.
For larger trace or where-used reports, first narrow the property list, frame window or scan bounds. If needed, use
`--max-bytes 262144`; oversize replies return an explicit error rather than truncated frame data.
These commands require the new addon; an older gdmcp can use the same server tools
through `tools schema` and `tool-call` (`--allow-open-world` for runtime).

Generic lists and logs default to 50 items. `--limit` must be a positive
integer; use `--cursor` (or the log-specific offset cursor) to continue.
`--fields` reduces output for node and resource property inspection.
`--lines <start>:<end>` bounds script reads. Resolve commands convert
human-readable names to stable paths.

Do not request the complete settings set without a filter. Use `tools schema get_project_settings` and a raw call only when a different filter is required.

Batch files use registered tool names and object arguments:

```json
{
  "operations": [
    {
      "tool": "get_project_info",
      "arguments": {}
    }
  ]
}
```

Run `batch preview` before `batch apply`; `batch apply` still requires `--apply`.
The CLI validates the complete batch before sending requests, then executes it
sequentially and non-atomically. A later failure does not roll back earlier
operations.

## Safety

The server derives policy from MCP annotations and category metadata:

- supplementary tools are hidden from MCP by default but remain discoverable through CLI when allowed;
- `destructiveHint=true` requires `apply_confirmed=true`;
- `openWorldHint=true` requires `allow_open_world=true`;
- dry-run returns a preview for write and destructive tools without invoking the callable;
- administrator availability and MCP visibility remain separate from CLI permission.

High-level destructive commands require `--apply` locally before any network request. Raw calls remain available as an escape hatch but are still checked by the server.

## Configuration

Precedence is explicit command-line options, environment variables, the CLI's OS-specific config file, the Godot project's persisted MCP settings, then defaults. Supported environment variables are `GODOT_MCP_URL`, `GODOT_MCP_TOKEN`, `GODOT_MCP_TIMEOUT`, `GODOT_MCP_PROJECT_PATH`, and `GODOT_USER_DATA_DIR`. `--token-env` selects a different token variable.

When the CLI runs from a Godot project directory (or when `--project-path` is
provided), it reads the project's `mcp_settings.cfg` and uses its `http_port`
when `transport_mode` is `http`. This removes the need to repeat a custom MCP
port in every CLI invocation. `--godot-user-data-dir` is available when Godot
was started with a custom user-data directory. An explicit `--url`,
`GODOT_MCP_URL`, or CLI `config.toml` URL still takes precedence over the
auto-discovered project setting. Stdio projects are not treated as HTTP
endpoints and fall back to the normal URL resolution chain.

## Development and release distribution

The repository separates contributor tooling from end-user distribution:

- `cli/gdmcp/scripts/install-dev.ps1` and `install-dev.sh` bootstrap or reuse a project-local Rust toolchain under `.gdmcp/`, run the locked checks, and install a development binary under `.gdmcp/bin/`.
- `cli/gdmcp/scripts/package.ps1` and `package.sh` build a versioned archive under `dist/`. The archive contains `gdmcp`, `install.ps1`, `install.sh`, `README.md`, `LICENSE`, `SHA256SUMS`, and `release-manifest.json`.
- Release users run the installer from the archive. A release archive contains a prebuilt binary and does not require Rust. The installer verifies SHA-256 before copying the executable and leaves persistent PATH unchanged unless the user adds it manually.

PowerShell packaging example:

```powershell
./cli/gdmcp/scripts/package.ps1 -Version 0.1.0 -Target x86_64-pc-windows-msvc
```

The checked-in `cli/gdmcp/Cargo.lock` and `cli/gdmcp/rust-toolchain.toml` make the development and packaging inputs explicit.

Windows PowerShell development, packaging, and release installation flows have been validated. Linux and macOS POSIX shell flows are included but remain unverified end-to-end.

## Exit codes

| Code | Meaning |
|---:|---|
| 0 | Success, including an empty result |
| 2 | Invalid CLI arguments or JSON shape |
| 3 | Configuration error |
| 4 | Godot service unreachable |
| 5 | API, HTTP, I/O or execution failure |
| 6 | Explicit permission or apply confirmation required |
| 8 | CLI API version mismatch |

## Verification

```powershell
cargo fmt --manifest-path cli/gdmcp/Cargo.toml --check
cargo clippy --manifest-path cli/gdmcp/Cargo.toml --all-targets -- -D warnings
cargo test --manifest-path cli/gdmcp/Cargo.toml
python test/integration/test_cli_api_flow.py
```
