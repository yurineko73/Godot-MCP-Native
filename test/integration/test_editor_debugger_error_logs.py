"""Read warnings and errors from a real Godot debugger session in the localized-tab layout.

Set GODOT_EXE to a standard Godot editor binary. The isolated project runs a
scene that emits two harmless log markers. The probe sets the real debugger tab
to the localized title with an anonymous control name seen in the report. No
MCP server is started.
"""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROBE = """@tool
extends EditorPlugin

const LOGS := preload("res://addons/godot_mcp/tools/debug_tools_native.gd")
const WARNING := "gdmcp_debugger_test_warning"
const ERROR := "gdmcp_debugger_test_error"

func _enter_tree() -> void:
	get_tree().create_timer(1.0).timeout.connect(_exercise)

func _run_scene(_scene: String, args: PackedStringArray) -> PackedStringArray:
	args.append("--headless")
	return args

func _exercise() -> void:
	var tool := LOGS.new()
	tool.initialize(get_editor_interface())
	EditorInterface.play_main_scene()
	for _attempt: int in range(64):
		await get_tree().create_timer(0.25).timeout
		if not _localize_debugger_tab():
			continue
		var warnings: Dictionary = tool._tool_get_editor_logs({"source": "editor_panel", "type": ["Warning"]})
		var errors: Dictionary = tool._tool_get_editor_logs({"source": "editor_panel", "type": ["Error"]})
		if _has_marker(warnings, WARNING, "Warning") and _has_marker(errors, ERROR, "Error"):
			EditorInterface.stop_playing_scene()
			await get_tree().process_frame
			warnings = tool._tool_get_editor_logs({"source": "editor_panel", "type": ["Warning"]})
			errors = tool._tool_get_editor_logs({"source": "editor_panel", "type": ["Error"]})
			if not (_has_marker(warnings, WARNING, "Warning") and _has_marker(errors, ERROR, "Error")):
				printerr("Missing debugger rows after stopping the run")
				get_tree().quit(3)
				return
			print("GDMCP_DEBUGGER_LOGS_PASS")
			get_tree().quit()
			return
	EditorInterface.stop_playing_scene()
	printerr("Did not find both markers in the debugger's Errors tab")
	get_tree().quit(2)

func _localize_debugger_tab() -> bool:
	var pending: Array[Node] = [EditorInterface.get_base_control()]
	var label: String = String.chr(0x9519) + String.chr(0x8BEF) + " (2)"
	while not pending.is_empty():
		var node: Node = pending.pop_back()
		if node.get_class() == "ScriptEditorDebugger":
			for child: Node in node.get_children():
				if child is TabContainer:
					for index: int in child.get_tab_count():
						var title: String = child.get_tab_title(index)
						if title != "Errors (2)" and title != label:
							continue
						child.get_tab_control(index).name = "AnonymousControl"
						child.set_tab_title(index, label)
						return true
		for child: Node in node.get_children():
			pending.append(child)
	return false

func _has_marker(result: Dictionary, marker: String, severity: String) -> bool:
	for row: Dictionary in result.get("logs", []):
		if row.get("panel") == "script_errors" and row.get("type") == severity and marker in row.get("message", ""):
			return true
	return false
"""
PLAY_SCENE = """extends Node

func _ready() -> void:
	await get_tree().create_timer(1.5).timeout
	push_warning("gdmcp_debugger_test_warning")
	push_error("gdmcp_debugger_test_error")
"""


def main() -> None:
    godot = os.environ.get("GODOT_EXE") or shutil.which("godot")
    if not godot:
        raise RuntimeError("Set GODOT_EXE to a standard Godot editor executable.")
    version = subprocess.check_output([godot, "--version"], text=True).split(".")
    with tempfile.TemporaryDirectory(prefix="gdmcp-editor-debugger-") as tmp:
        root = Path(tmp)
        shutil.copytree(ROOT / "addons" / "godot_mcp", root / "addons" / "godot_mcp")
        probe = root / "addons" / "debugger_probe"
        probe.mkdir()
        (probe / "plugin.cfg").write_text(
            '[plugin]\nname="Debugger Probe"\nscript="probe.gd"\n', encoding="utf-8"
        )
        (probe / "probe.gd").write_text(PROBE, encoding="utf-8")
        (root / "play.gd").write_text(PLAY_SCENE, encoding="utf-8")
        (root / "play.tscn").write_text(
            '[gd_scene load_steps=2 format=3]\n[ext_resource type="Script" path="res://play.gd" id="1"]\n'
            '[node name="Probe" type="Node"]\nscript=ExtResource("1")\n', encoding="utf-8"
        )
        (root / "project.godot").write_text(
            'config_version=5\n[application]\nconfig/name="GDMCP Debugger Probe"\n'
            'run/main_scene="res://play.tscn"\n[editor_plugins]\n'
            'enabled=PackedStringArray("res://addons/debugger_probe/plugin.cfg")\n'
            '[rendering]\nrenderer/rendering_method="gl_compatibility"\n',
            encoding="utf-8",
        )
        env = dict(os.environ)
        for key, folder in (
            ("XDG_CONFIG_HOME", "config"),
            ("XDG_DATA_HOME", "data"),
            ("XDG_CACHE_HOME", "cache"),
            ("APPDATA", "appdata"),
            ("LOCALAPPDATA", "localappdata"),
        ):
            target = root / folder
            target.mkdir()
            (target / ".gdignore").touch()
            env[key] = str(target)
        for target in (root / "config" / "godot", root / "appdata" / "Godot"):
            target.mkdir()
            (target / f"editor_settings-{'.'.join(version[:2])}.tres").write_text(
                '[gd_resource type="EditorSettings" format=3]\n\n[resource]\n'
                'network/debug/remote_host = "127.0.0.1"\n', encoding="utf-8"
            )
        result = subprocess.run(
            [godot, "--headless", "--editor", "--path", str(root)],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=45,
        )
        if result.returncode != 0 or "GDMCP_DEBUGGER_LOGS_PASS" not in result.stdout:
            raise AssertionError(f"Debugger log smoke failed (exit {result.returncode}):\n{result.stdout}{result.stderr}")
        print("Localized Godot debugger returned both error and warning markers with correct severity.")


if __name__ == "__main__":
    main()
