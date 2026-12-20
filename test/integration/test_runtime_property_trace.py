"""Exercise the opt-in property trace over the actual Godot editor debugger."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]

PROBE = """@tool
extends EditorPlugin

const BRIDGE := preload("res://addons/godot_mcp/native_mcp/mcp_debugger_bridge.gd")
const TOOLS := preload("res://addons/godot_mcp/tools/debug_tools_native.gd")
var bridge: EditorDebuggerPlugin

func _enter_tree() -> void:
	if "--import" in OS.get_cmdline_args():
		return
	bridge = BRIDGE.new()
	add_debugger_plugin(bridge)
	Engine.set_meta("GodotMCPPlugin", self)
	get_tree().create_timer(1.0).timeout.connect(_exercise)

func _exit_tree() -> void:
	if not bridge:
		return
	Engine.remove_meta("GodotMCPPlugin")
	remove_debugger_plugin(bridge)

func get_debugger_bridge() -> EditorDebuggerPlugin:
	return bridge

func _run_scene(_scene: String, args: PackedStringArray) -> PackedStringArray:
	args.append("--headless")
	return args

func _exercise() -> void:
	EditorInterface.play_main_scene()
	for _attempt: int in range(48):
		await get_tree().create_timer(0.25).timeout
		if bridge.is_probe_ready():
			break
	var tools := TOOLS.new()
	var base := {"node_path": "/root/Fixture", "properties": ["tick", "fixed_score"], "frames": 5}
	var timeout: Dictionary = await tools._tool_trace_runtime_properties(base.merged({"frames": 120, "timeout_ms": 100}, true))
	await get_tree().create_timer(0.1).timeout
	var valid: Dictionary = await tools._tool_trace_runtime_properties(base)
	var bad_property: Dictionary = await tools._tool_trace_runtime_properties(base.merged({"properties": ["missing"]}, true))
	var bad_path: Dictionary = await tools._tool_trace_runtime_properties(base.merged({"node_path": "/root/Fixture/Missing"}, true))
	var loss: Dictionary = await tools._tool_trace_runtime_properties(base.merged({"node_path": "/root/Fixture/Ephemeral", "properties": ["visible"], "frames": 120}, true))
	EditorInterface.stop_playing_scene()
	if timeout.get("status") != "timeout" or timeout.has("samples"):
		_fail("Expected an atomic timeout without partial data: " + str(timeout))
		return
	var rows: Array = valid.get("samples", [])
	if valid.get("status") != "success" or valid.get("frames") != 5 or rows.size() != 5:
		_fail("Invalid trace: " + str(valid))
		return
	if rows[0].frame != 1 or rows[0].changes.get("fixed_score") != 10:
		_fail("Missing first frame baseline: " + str(rows))
		return
	for i: int in range(1, rows.size()):
		if rows[i].frame != i + 1 or rows[i].changes.size() != 1 or rows[i].changes.get("tick", 0) != rows[i - 1].changes.get("tick", 0) + 1:
			_fail("Incorrect frame deltas: " + str(rows))
			return
	if bad_property.get("error_code") != "property_not_found" or bad_path.get("error_code") != "target_not_found":
		_fail("Expected bounded error results: " + str([bad_property, bad_path]))
		return
	if loss.get("error_code") != "target_lost":
		_fail("Expected target loss: " + str(loss))
		return
	print("GDMCP_PROPERTY_TRACE_PASS")
	get_tree().quit()

func _fail(message: String) -> void:
	printerr(message)
	get_tree().quit(1)
"""

FIXTURE = """extends Node2D

var tick: int = 0
var fixed_score: int = 10

func _physics_process(_delta: float) -> void:
	tick += 1
	if tick == 85:
		$Ephemeral.queue_free()
"""


def main() -> None:
    godot = os.environ.get("GODOT_EXE") or shutil.which("godot")
    if not godot:
        raise RuntimeError("Set GODOT_EXE to the Godot editor binary.")
    with tempfile.TemporaryDirectory(prefix="gdmcp-runtime-property-trace-") as tmp:
        root = Path(tmp)
        shutil.copytree(ROOT / "addons" / "godot_mcp", root / "addons" / "godot_mcp")
        probe = root / "addons" / "trace_probe"
        probe.mkdir()
        (probe / "plugin.cfg").write_text('[plugin]\nname="Trace Probe"\nscript="probe.gd"\n', encoding="utf-8")
        (probe / "probe.gd").write_text(PROBE, encoding="utf-8")
        (root / "fixture.gd").write_text(FIXTURE, encoding="utf-8")
        (root / "fixture.tscn").write_text(
            '[gd_scene load_steps=2 format=3]\n[ext_resource type="Script" path="res://fixture.gd" id="1"]\n'
            '[node name="Fixture" type="Node2D"]\nscript=ExtResource("1")\n'
            '[node name="Ephemeral" type="Node2D" parent="."]\n', encoding="utf-8"
        )
        (root / "project.godot").write_text(
            'config_version=5\n[application]\nconfig/name="Trace Probe"\nrun/main_scene="res://fixture.tscn"\n'
            '[autoload]\nMCPRuntimeProbe="*res://addons/godot_mcp/runtime/mcp_runtime_probe.gd"\n'
            '[editor_plugins]\nenabled=PackedStringArray("res://addons/trace_probe/plugin.cfg")\n'
            '[rendering]\nrenderer/rendering_method="gl_compatibility"\n', encoding="utf-8"
        )
        env = dict(os.environ)
        for key in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "APPDATA", "LOCALAPPDATA"):
            path = root / key
            path.mkdir()
            (path / ".gdignore").touch()
            env[key] = str(path)
        args = [godot, "--headless", "--editor", "--path", str(root)]
        subprocess.run(args + ["--import"], env=env, check=True, capture_output=True, timeout=40)
        execution = subprocess.run(args, env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=30)
        if execution.returncode or "GDMCP_PROPERTY_TRACE_PASS" not in execution.stdout:
            raise AssertionError(execution.stdout + execution.stderr)
    print("Trace baseline, frame deltas, missing values, timeout, and target loss passed.")


if __name__ == "__main__":
    main()
