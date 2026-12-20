extends "res://addons/gut/test.gd"

const ToolScript = preload("res://addons/godot_mcp/tools/project_tools_native.gd")
const TestDir: String = "res://test/unit/tools/.tmp_resource_dependents"
const Target: String = TestDir + "/target.tres"
const Direct: String = TestDir + "/direct.tres"
const Indirect: String = TestDir + "/indirect.tres"
const FixtureContent: String = "[gd_resource type=\"Resource\" format=3]\n\n[resource]\n"

var _uid: int

func before_each() -> void:
	DirAccess.make_dir_recursive_absolute(TestDir)
	_write(Target, FixtureContent)
	_write(Direct, _external_resource(Target))
	_write(Indirect, _external_resource(Direct))
	_write(TestDir + "/comment_only.gd", "extends Node\n# " + Target + "\n")
	_uid = ResourceUID.create_id()

func after_each() -> void:
	if ResourceUID.has_id(_uid):
		ResourceUID.remove_id(_uid)
	for name: String in DirAccess.get_files_at(TestDir):
		DirAccess.remove_absolute(TestDir.path_join(name))
	DirAccess.remove_absolute(TestDir)

func _write(path: String, text: String) -> void:
	var file: FileAccess = FileAccess.open(path, FileAccess.WRITE)
	assert_not_null(file)
	file.store_string(text)

func _external_resource(path: String, uid: String = "") -> String:
	var annotation: String = "uid=\"%s\" " % uid if not uid.is_empty() else ""
	return "[gd_resource type=\"Resource\" format=3]\n\n[ext_resource type=\"Resource\" %spath=\"%s\" id=\"1\"]\n\n[resource]\nmetadata/link = ExtResource(\"1\")\n" % [annotation, path]

func test_tool_rejects_invalid_target_and_parameters() -> void:
	var tool: RefCounted = ToolScript.new()
	for args: Dictionary in [
		{}, {"path": 12}, {"path": "user://save.tres"}, {"path": "res://../x.tres"},
		{"path": "/tmp/x"}, {"path": "uid://no_such_id"}, {"path": "res://no_such.tres"},
		{"path": Target, "max_depth": 0}, {"path": Target, "max_depth": 13},
		{"path": Target, "limit": 501}, {"path": Target, "limit": 1.25},
		{"path": Target, "limit": true}, {"path": Target, "limit": "3"},
	]:
		assert_has(tool._tool_find_resource_dependents(args), "error", str(args))

func test_resource_metadata_returns_shortest_chain_and_ignores_plain_text() -> void:
	var helper: Script = load("res://addons/godot_mcp/utils/resource_dependents.gd")
	assert_not_null(helper)
	var report: Dictionary = helper.scan(Target, 4, 100, TestDir)
	assert_eq(report.duplicate()["dependents"], [
		{"path": Direct, "depth": 1, "chain": [Direct, Target]},
		{"path": Indirect, "depth": 2, "chain": [Indirect, Direct, Target]},
	])
	assert_true(report.get("scan_complete", false))
	assert_false(report.get("truncated", true))

func test_uid_resolves_stale_paths_without_double_counting() -> void:
	ResourceUID.add_id(_uid, Target)
	_write(Direct, _external_resource(TestDir + "/absent.tres", ResourceUID.id_to_text(_uid)))
	var resource: Resource = Resource.new()
	resource.set_meta("dependency", ResourceLoader.load(Target))
	assert_eq(ResourceSaver.save(resource, TestDir + "/binary.res", ResourceSaver.FLAG_COMPRESS), OK)
	var helper: Script = load("res://addons/godot_mcp/utils/resource_dependents.gd")
	var report: Dictionary = helper.scan(Target, 4, 100, TestDir)
	var owners: Array = report["dependents"]
	assert_eq(owners.size(), 3)
	assert_eq(owners[0]["path"], TestDir + "/binary.res")
	assert_eq(owners[1]["path"], Direct)
	assert_eq(owners[2]["path"], Indirect)

func test_depth_limit_and_output_limit_are_distinct() -> void:
	var helper: Script = load("res://addons/godot_mcp/utils/resource_dependents.gd")
	var at_depth: Dictionary = helper.scan(Target, 1, 10, TestDir)
	assert_eq(at_depth["returned_count"], 1)
	assert_true(at_depth["depth_limited"])
	assert_false(at_depth["result_limited"])
	var at_limit: Dictionary = helper.scan(Target, 4, 1, TestDir)
	assert_eq(at_limit["returned_count"], 1)
	assert_true(at_limit["result_limited"])
	assert_true(at_limit["truncated"])

func test_cyclic_graph_does_not_emit_target_or_duplicates() -> void:
	var helper: Script = load("res://addons/godot_mcp/utils/resource_dependents.gd")
	var report: Dictionary = helper.walk_reverse(Target, {
		Target: [Direct, Direct],
		Direct: [Indirect, Target],
		Indirect: [Direct],
	}, 12, 50)
	assert_eq(report["dependents"].size(), 2)
	assert_false(report["depth_limited"])

func test_reports_partial_scan_explicitly() -> void:
	var helper: Script = load("res://addons/godot_mcp/utils/resource_dependents.gd")
	var report: Dictionary = helper.scan(Target, 4, 100, TestDir, 1)
	assert_eq(report["scanned_resources"], 1)
	assert_false(report["scan_complete"])
	assert_true(report["truncated"])
	assert_has(report["scan_limits"], "resource_budget")
