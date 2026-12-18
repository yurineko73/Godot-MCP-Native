"""Exercise the full plugin's editor panel across disable/re-enable and exit.

Run with GODOT_EXE set to the standard Godot editor binary. The test uses an
isolated project and never starts the MCP listener.
"""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROBE = """@tool
extends EditorPlugin

const TARGET := "godot_mcp"

func _enter_tree() -> void:
	get_tree().create_timer(1.0).timeout.connect(_exercise)

func _exercise() -> void:
	for cycle in range(2):
		var plugin := Engine.get_meta("GodotMCPPlugin") as EditorPlugin
		if not is_instance_valid(plugin):
			get_tree().quit(1)
			return
		var panel := plugin.get("_main_panel") as Control
		if not is_instance_valid(panel) or not panel.is_inside_tree():
			get_tree().quit(2)
			return
		plugin._make_visible(true)
		if not panel.visible:
			get_tree().quit(3)
			return
		plugin._make_visible(false)
		EditorInterface.set_plugin_enabled(TARGET, false)
		await get_tree().process_frame
		await get_tree().process_frame
		if EditorInterface.is_plugin_enabled(TARGET) or is_instance_valid(panel):
			get_tree().quit(4)
			return
		EditorInterface.set_plugin_enabled(TARGET, true)
		await get_tree().process_frame
		await get_tree().process_frame
		if not EditorInterface.is_plugin_enabled(TARGET):
			get_tree().quit(5)
			return
		print("GDMCP_LIFECYCLE_CYCLE ", cycle + 1)
	var active := Engine.get_meta("GodotMCPPlugin") as EditorPlugin
	var active_panel := active.get("_main_panel") as Control
	if not is_instance_valid(active_panel) or not active_panel.is_inside_tree():
		get_tree().quit(6)
		return
	print("GDMCP_LIFECYCLE_PASS")
	get_tree().quit()
"""


def main() -> None:
    godot = os.environ.get("GODOT_EXE") or shutil.which("godot")
    if not godot:
        raise RuntimeError("Set GODOT_EXE to a standard Godot editor executable.")
    with tempfile.TemporaryDirectory(prefix="gdmcp-editor-lifecycle-") as tmp:
        root = Path(tmp)
        shutil.copytree(ROOT / "addons" / "godot_mcp", root / "addons" / "godot_mcp")
        probe = root / "addons" / "lifecycle_probe"
        probe.mkdir()
        (probe / "plugin.cfg").write_text(
            '[plugin]\nname="Lifecycle Probe"\nscript="probe.gd"\n', encoding="utf-8"
        )
        (probe / "probe.gd").write_text(PROBE, encoding="utf-8")
        (root / "project.godot").write_text(
            'config_version=5\n[application]\nconfig/name="GDMCP Lifecycle Probe"\n'
            '[editor_plugins]\nenabled=PackedStringArray("res://addons/godot_mcp/plugin.cfg",'
            '"res://addons/lifecycle_probe/plugin.cfg")\n'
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
        result = subprocess.run(
            [godot, "--headless", "--editor", "--path", str(root)],
            env=env,
            capture_output=True,
            text=True,
            timeout=35,
        )
        log = result.stdout + result.stderr
        if (
            result.returncode != 0
            or log.count("GDMCP_LIFECYCLE_CYCLE") != 2
            or "GDMCP_LIFECYCLE_PASS" not in log
            or "child->data.parent != this" in log
            or "SCRIPT ERROR" in log
            or "Parse Error" in log
            or "at: remove_child" in log
        ):
            raise AssertionError(f"Editor lifecycle failed (exit {result.returncode}):\n{log}")
        print("Two disable/re-enable cycles and editor exit passed.")


if __name__ == "__main__":
    main()
