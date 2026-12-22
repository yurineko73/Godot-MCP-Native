"""Verify that a fresh full plugin supports native clients on both loopback listeners."""
import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]


UI_PROBE = """@tool
extends EditorPlugin

func _enter_tree() -> void:
	get_tree().create_timer(1.0).timeout.connect(_exercise)

func _mark(name: String) -> void:
	var marker := FileAccess.open("res://" + name, FileAccess.WRITE)
	marker.store_string("ok")

func _wait_for(name: String) -> void:
	while not FileAccess.file_exists("res://" + name):
		await get_tree().create_timer(0.1).timeout

func _exercise() -> void:
	var plugin: EditorPlugin = Engine.get_meta("GodotMCPPlugin")
	var panel: Control = plugin.get("_main_panel")
	if not panel.get("_allow_remote_check").disabled or not panel.get("_auth_enabled_check").disabled:
		get_tree().quit(11)
		return
	if panel.get("_cors_origin_edit").editable or panel.get("_cors_origin_edit").text != "":
		get_tree().quit(12)
		return
	plugin.allow_remote = true
	if plugin.allow_remote:
		get_tree().quit(13)
		return
	_mark("locked.ok")

	await _wait_for("enable_origin")
	plugin.stop_server()
	panel.refresh()
	if panel.get("_allow_remote_check").disabled or not panel.get("_cors_origin_edit").editable:
		get_tree().quit(14)
		return
	plugin.cors_origin = "https://editor.example.test"
	if not plugin.start_server():
		get_tree().quit(15)
		return
	_mark("origin.ok")

	await _wait_for("check_auth")
	plugin.stop_server()
	plugin.allow_remote = true
	if plugin.start_server() or not plugin.start_requires_auth():
		get_tree().quit(16)
		return
	panel.refresh()
	var status: String = panel.get("_status_label").text
	if not status.contains("Bearer"):
		get_tree().quit(17)
		return
	_mark("auth.ok")
"""


class HttpLoopbackSmokeTest(unittest.TestCase):
    def test_native_mcp_and_cli_across_loopback_addresses(self):
        godot = os.environ.get("GODOT_EXE") or shutil.which("godot")
        if not godot:
            self.skipTest("Set GODOT_EXE to the editor executable.")
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        with tempfile.TemporaryDirectory(prefix="gdmcp-loopback-") as tmp:
            root = Path(tmp)
            shutil.copytree(ROOT / "addons" / "godot_mcp", root / "addons" / "godot_mcp")
            addon = root / "addons" / "ui_probe"
            addon.mkdir()
            (addon / "plugin.cfg").write_text(
                '[plugin]\nname="HTTP UI Probe"\nscript="probe.gd"\n', encoding="utf-8"
            )
            (addon / "probe.gd").write_text(UI_PROBE, encoding="utf-8")
            (root / "project.godot").write_text(
                'config_version=5\n[application]\nconfig/name="GDMCP Loopback Smoke"\n'
                '[editor_plugins]\nenabled=PackedStringArray("res://addons/godot_mcp/plugin.cfg",'
                '"res://addons/ui_probe/plugin.cfg")\n'
                '[rendering]\nrenderer/rendering_method="gl_compatibility"\n',
                encoding="utf-8",
            )
            env = dict(os.environ)
            for key in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "APPDATA", "LOCALAPPDATA"):
                folder = root / key
                folder.mkdir()
                (folder / ".gdignore").touch()
                env[key] = str(folder)
            with (root / "godot.log").open("w+", encoding="utf-8") as log:
                process = subprocess.Popen(
                    [godot, "--headless", "--editor", "--path", str(root), "--",
                     "--mcp-server", "--mcp-transport=http", f"--mcp-port={port}"],
                    env=env, stdout=log, stderr=subprocess.STDOUT,
                )
                def wait_for_marker(name: str, seconds: float = 15) -> None:
                    deadline = time.monotonic() + seconds
                    while not (root / name).exists():
                        if process.poll() is not None or time.monotonic() > deadline:
                            log.seek(0)
                            self.fail(f"Godot did not reach {name} (exit={process.poll()}):\n{log.read()}")
                        time.sleep(0.1)

                try:
                    wait_for_marker("locked.ok", 90)
                    for addr in ("127.0.0.1", "::1"):
                        conn = http.client.HTTPConnection(addr, port, timeout=5)
                        try:
                            conn.request("POST", "/mcp", json.dumps({
                                "jsonrpc": "2.0", "id": 1, "method": "initialize",
                                "params": {
                                    "protocolVersion": "2025-03-26", "capabilities": {},
                                    "clientInfo": {"name": "smoke-test", "version": "1"},
                                },
                            }), {"Content-Type": "application/json"})
                            response = conn.getresponse()
                            self.assertEqual(response.status, 200)
                            self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
                            self.assertIn("result", json.loads(response.read()))
                        finally:
                            conn.close()
                        conn = http.client.HTTPConnection(addr, port, timeout=5)
                        try:
                            conn.request("GET", "/cli/v1/doctor", headers={"X-GDMCP-API-Version": "1"})
                            response = conn.getresponse()
                            self.assertEqual(response.status, 200)
                            self.assertEqual(json.loads(response.read())["api_version"], 1)
                        finally:
                            conn.close()
                    # Only exercise harmless protocol and project metadata requests.
                    for path, body in (
                        ("/mcp", {"jsonrpc": "2.0", "id": 2, "method": "ping"}),
                        ("/cli/v1/tools/get_project_info/execute", {"arguments": {}}),
                    ):
                        for media_type, expected in (
                            ("application/json", 200),
                            ("Application/JSON; charset=utf-8", 200),
                            ("text/plain", 415),
                            ("application/jsonp", 415),
                            (None, 415),
                        ):
                            with self.subTest(path=path, media_type=media_type):
                                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                                try:
                                    headers = {} if media_type is None else {"Content-Type": media_type}
                                    conn.request("POST", path, json.dumps(body), headers)
                                    response = conn.getresponse()
                                    payload = response.read()
                                    self.assertEqual(response.status, expected)
                                    if expected == 415 and path.startswith("/cli/"):
                                        self.assertEqual(json.loads(payload)["error"]["code"], "UNSUPPORTED_MEDIA_TYPE")
                                finally:
                                    conn.close()
                    (root / "enable_origin").touch()
                    wait_for_marker("origin.ok")
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    try:
                        conn.request("OPTIONS", "/mcp", headers={
                            "Origin": "https://editor.example.test",
                            "Access-Control-Request-Method": "POST",
                            "Access-Control-Request-Headers": "MCP-Protocol-Version, MCP-Session-Id",
                        })
                        response = conn.getresponse()
                        self.assertEqual(response.status, 204)
                        self.assertEqual(response.getheader("Access-Control-Allow-Origin"), "https://editor.example.test")
                        self.assertIn("mcp-protocol-version", response.getheader("Access-Control-Allow-Headers").lower())
                        self.assertIn("mcp-session-id", response.getheader("Access-Control-Allow-Headers").lower())
                        self.assertIn("mcp-session-id", response.getheader("Access-Control-Expose-Headers").lower())
                        response.read()
                    finally:
                        conn.close()
                    (root / "check_auth").touch()
                    wait_for_marker("auth.ok")
                finally:
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
