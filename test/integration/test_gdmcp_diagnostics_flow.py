"""Exercise the three typed gdmcp diagnostics against a real isolated Godot editor."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]

HEADLESS = """@tool
extends EditorPlugin

func _run_scene(_path: String, args: PackedStringArray) -> PackedStringArray:
    if DisplayServer.get_name() == "headless":
        args.append("--headless")
    return args
"""

GAME = """extends Node3D

var tick: int = 0
var stable: int = 42

func _ready() -> void:
    _add_actor("Healthy", "../Rig")
    _add_actor("Broken", "../MissingRig")

func _physics_process(_delta: float) -> void:
    tick += 1

func _add_actor(actor_name: String, skin_path: String) -> void:
    var actor := Node3D.new()
    actor.name = actor_name
    add_child(actor)
    var rig := Skeleton3D.new()
    rig.name = "Rig"
    rig.add_bone("Bone")
    actor.add_child(rig)
    var mesh := MeshInstance3D.new()
    mesh.name = "Mesh"
    mesh.skin = Skin.new()
    mesh.skin.add_bind(0, Transform3D.IDENTITY)
    mesh.skeleton = NodePath(skin_path)
    actor.add_child(mesh)
    var player := AnimationPlayer.new()
    player.name = "Player"
    actor.add_child(player)
    var animation := Animation.new()
    animation.length = 2.0
    animation.loop_mode = Animation.LOOP_LINEAR
    var track: int = animation.add_track(Animation.TYPE_POSITION_3D)
    animation.track_set_path(track, NodePath("Rig:Bone"))
    animation.track_insert_key(track, 0.0, Vector3.ZERO)
    animation.track_insert_key(track, 1.0, Vector3.RIGHT)
    animation.track_insert_key(track, 2.0, Vector3.ZERO)
    var library := AnimationLibrary.new()
    library.add_animation("active", animation)
    player.add_animation_library("", library)
    player.play("active")
"""


def install_fixture(project):
    shutil.copytree(ROOT / "addons/godot_mcp", project / "addons/godot_mcp")
    shim = project / "addons/test_headless"
    shim.mkdir()
    (shim / "plugin.cfg").write_text('[plugin]\nname="Headless shim"\nscript="shim.gd"\n', encoding="utf-8")
    (shim / "shim.gd").write_text(HEADLESS, encoding="utf-8")
    (project / "project.godot").write_text(
        'config_version=5\n[application]\nconfig/name="GDMCP Diagnostics Fixture"\n'
        'run/main_scene="res://Game.tscn"\n'
        '[autoload]\nMCPRuntimeProbe="*res://addons/godot_mcp/runtime/mcp_runtime_probe.gd"\n'
        '[editor_plugins]\nenabled=PackedStringArray("res://addons/godot_mcp/plugin.cfg",'
        '"res://addons/test_headless/plugin.cfg")\n'
        '[rendering]\nrenderer/rendering_method="gl_compatibility"\n',
        encoding="utf-8",
    )
    (project / "game.gd").write_text(GAME, encoding="utf-8")
    (project / "Game.tscn").write_text(
        '[gd_scene load_steps=2 format=3]\n'
        '[ext_resource type="Script" path="res://game.gd" id="1"]\n'
        '[node name="Game" type="Node3D"]\nscript = ExtResource("1")\n',
        encoding="utf-8",
    )
    (project / "Outer.tscn").write_text(
        '[gd_scene load_steps=2 format=3]\n'
        '[ext_resource type="PackedScene" path="res://Game.tscn" id="1"]\n'
        '[node name="Outer" type="Node3D"]\n[node name="Game" parent="." instance=ExtResource("1")]\n',
        encoding="utf-8",
    )


def main():
    godot = os.environ.get("GODOT_EXE") or shutil.which("godot")
    cli = os.environ.get("GDMCP_EXE") or shutil.which("gdmcp")
    if not godot or not cli:
        raise RuntimeError("Set GODOT_EXE and GDMCP_EXE to the binaries under test.")
    with tempfile.TemporaryDirectory(prefix="gdmcp-diagnostics-") as tmp:
        temp = Path(tmp)
        project = temp / "game"
        install_fixture(project)
        env = dict(os.environ)
        for key in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "APPDATA", "LOCALAPPDATA"):
            folder = temp / key
            folder.mkdir()
            env[key] = str(folder)
        editor_args = [godot, "--headless", "--editor", "--path", str(project)]
        imported = subprocess.run(editor_args + ["--import"], capture_output=True, text=True, env=env, timeout=55)
        assert imported.returncode == 0 and "Parse Error" not in imported.stderr, imported.stderr

        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        prefix = [cli, "--json", "--url", f"http://127.0.0.1:{port}", "--project-path", str(project)]

        def invoke(*args, succeeds=True, binary=None):
            cmd = prefix if binary is None else [binary, *prefix[1:]]
            result = subprocess.run([*cmd, *args], env=env, capture_output=True, text=True, timeout=15)
            data = json.loads(result.stdout)
            assert (result.returncode == 0) == succeeds, (args, result.returncode, data, result.stderr)
            assert bool(data.get("ok", True)) == succeeds, data
            return data.get("data", data) if succeeds else data.get("error")

        def raw(name, allow_open_world=True, succeeds=True, binary=None, **args):
            switches = ["--allow-open-world"] if allow_open_world else []
            return invoke("tool-call", name, "--args-json", json.dumps(args), *switches,
                          succeeds=succeeds, binary=binary)

        with (temp / "editor.log").open("w", encoding="utf-8") as logs:
            editor = subprocess.Popen([*editor_args, "--", "--mcp-server", "--mcp-transport=http",
                                       f"--mcp-port={port}"], env=env, stdout=logs, stderr=subprocess.STDOUT)
            try:
                for _ in range(100):
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                            break
                    except OSError:
                        assert editor.poll() is None
                        time.sleep(0.1)
                else:
                    raise RuntimeError("Godot CLI API did not start.")
                doctor = invoke("doctor")
                assert doctor["editor_connected"] and not doctor["runtime_running"], doctor
                assert Path(doctor["project_path"]).resolve() == project.resolve(), doctor
                used = invoke("resources", "where-used", "res://game.gd")
                assert used["scan_complete"], used
                by_path = {item["path"]: item for item in used["dependents"]}
                assert by_path["res://Game.tscn"]["depth"] == 1, by_path
                assert by_path["res://Outer.tscn"]["chain"] == [
                    "res://Outer.tscn", "res://Game.tscn", "res://game.gd"], by_path
                direct = invoke("resources", "where-used", "res://game.gd", "--max-depth", "1")
                assert direct["returned_count"] == 1 and direct["depth_limited"], direct
                invoke("resources", "where-used", "res://missing.gd", succeeds=False)
                invoke("runtime", "trace", "/root/Game", "--properties", "tick", succeeds=False)

                launched = raw("run_project", scene_path="res://Game.tscn", allow_window=True)
                assert launched["status"] == "success", launched
                try:
                    assert raw("await_scene_ready", scene_name="Game", timeout_sec=6)["status"] == "success"
                    raw("trace_runtime_properties", allow_open_world=False, succeeds=False,
                        node_path="/root/Game", properties=["tick"], frames=2)
                    trace = invoke("runtime", "trace", "/root/Game", "--properties", "tick,stable", "--frames", "5")
                    rows = trace["samples"]
                    assert trace["status"] == "success" and len(rows) == 5, trace
                    assert rows[0]["frame"] == 1 and rows[0]["changes"]["stable"] == 42, trace
                    assert all(set(row["changes"]) == {"tick"} for row in rows[1:]), trace
                    invoke("runtime", "trace", "/root/Game", "--properties", "missing", succeeds=False)
                    invoke("runtime", "trace", "/root/Game", "--properties", "tick", "--frames", "120",
                           "--timeout-ms", "100", succeeds=False)
                    later = invoke("runtime", "trace", "/root/Game", "--properties", "tick", "--frames", "2")
                    assert later["status"] == "success", later
                    good = invoke("runtime", "diagnose-animation", "/root/Game/Healthy/Player",
                                  "--skeleton-path", "/root/Game/Healthy/Rig")
                    assert good["diagnosis"] == "motion_observed" and good["moved_bone_count"] == 1, good
                    bad = invoke("runtime", "diagnose-animation", "/root/Game/Broken/Player",
                                 "--skeleton-path", "/root/Game/Broken/Rig")
                    assert bad["diagnosis"] == "skin_link_missing" and bad["mesh_links"]["broken_count"] == 1, bad
                    invoke("runtime", "diagnose-animation", "/root/Game/Absent", succeeds=False)
                    if older := os.environ.get("OLD_GDMCP_EXE"):
                        old_used = raw("find_resource_dependents", binary=older, path="res://game.gd")
                        assert old_used["returned_count"] == 2, old_used
                        old_trace = raw("trace_runtime_properties", binary=older, node_path="/root/Game",
                                        properties=["tick"], frames=2)
                        assert old_trace["status"] == "success", old_trace
                        old_animation = raw("diagnose_runtime_animation", binary=older,
                                            node_path="/root/Game/Healthy/Player",
                                            skeleton_path="/root/Game/Healthy/Rig")
                        assert old_animation["diagnosis"] == "motion_observed", old_animation
                finally:
                    assert raw("stop_project", allow_window=True)["status"] == "success"
                assert not invoke("doctor")["runtime_running"]
                print(json.dumps({"godot": doctor["godot_version"], "where_used": [used, direct],
                                  "trace": trace, "animation": {"healthy": good, "broken": bad},
                                  "old_cli_also_verified": bool(os.environ.get("OLD_GDMCP_EXE"))}, indent=2))
            except Exception:
                print((temp / "editor.log").read_text(encoding="utf-8", errors="replace"))
                raise
            finally:
                editor.terminate()
                try:
                    editor.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    editor.kill()
                    editor.wait(timeout=5)


if __name__ == "__main__":
    main()
