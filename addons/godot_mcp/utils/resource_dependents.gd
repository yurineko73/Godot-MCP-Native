@tool
extends RefCounted

const OWNER_EXTENSIONS: Array[String] = [
	"tscn", "scn", "tres", "res", "gd", "cs", "gdshader", "gdshaderinc", "material",
]
const RESOURCE_BUDGET: int = 5000
const DIRECTORY_ENTRY_BUDGET: int = 20000
const EDGE_BUDGET: int = 50000
const SCAN_MSEC: int = 1500

static func resolve_target(raw: String) -> String:
	var path: String = raw.strip_edges()
	if path.begins_with("uid://"):
		var uid: int = ResourceUID.text_to_id(path)
		if not ResourceUID.has_id(uid):
			return ""
		path = ResourceUID.get_id_path(uid)
	if not _is_project_path(path):
		return ""
	# Do not follow symlinked project files or parents. Dependency metadata
	# reads below only use paths enumerated from the same project.
	var base: String = "res://"
	for segment: String in path.substr(6).split("/"):
		var dir: DirAccess = DirAccess.open(base)
		if dir == null or dir.is_link(segment):
			return ""
		base = base.path_join(segment)
	return path if FileAccess.file_exists(path) else ""

static func _is_project_path(path: String) -> bool:
	if not path.begins_with("res://") or path.contains("\\") or path.substr(6).contains(":"):
		return false
	for segment: String in path.substr(6).split("/"):
		if segment.is_empty() or segment == "." or segment == "..":
			return false
		for index: int in range(segment.length()):
			if segment.unicode_at(index) < 32:
				return false
	return true

static func scan(
	target: String, max_depth: int, limit: int, root: String = "res://",
	resource_budget: int = RESOURCE_BUDGET
) -> Dictionary:
	var directories: Array[String] = [root]
	var reverse: Dictionary = {}
	var scan_limits: Array[String] = []
	var scanned_resources: int = 0
	var entries_seen: int = 0
	var edges_seen: int = 0
	var deadline: int = Time.get_ticks_msec() + SCAN_MSEC
	while not directories.is_empty():
		if Time.get_ticks_msec() >= deadline:
			scan_limits.append("time_budget")
			break
		var folder: String = directories.pop_back()
		var dir: DirAccess = DirAccess.open(folder)
		if dir == null or dir.list_dir_begin() != OK:
			if not scan_limits.has("unreadable_directory"):
				scan_limits.append("unreadable_directory")
			continue
		var name: String = dir.get_next()
		var budget_reached: bool = false
		while not name.is_empty():
			if entries_seen >= DIRECTORY_ENTRY_BUDGET or Time.get_ticks_msec() >= deadline:
				scan_limits.append("entry_budget" if entries_seen >= DIRECTORY_ENTRY_BUDGET else "time_budget")
				budget_reached = true
				break
			entries_seen += 1
			if not name.begins_with(".") and not dir.is_link(name):
				var item: String = folder.path_join(name)
				if dir.current_is_dir():
					if not FileAccess.file_exists(item.path_join(".gdignore")) and not FileAccess.file_exists(item.path_join("project.godot")):
						directories.append(item)
				elif name.get_extension().to_lower() in OWNER_EXTENSIONS:
					if scanned_resources >= resource_budget:
						scan_limits.append("resource_budget")
						budget_reached = true
						break
					scanned_resources += 1
					for raw: String in ResourceLoader.get_dependencies(item):
						if edges_seen >= EDGE_BUDGET or Time.get_ticks_msec() >= deadline:
							scan_limits.append("edge_budget" if edges_seen >= EDGE_BUDGET else "time_budget")
							budget_reached = true
							break
						edges_seen += 1
						var dependency: String = _dependency_path(raw)
						if not dependency.is_empty():
							if not reverse.has(dependency):
								reverse[dependency] = []
							reverse[dependency].append(item)
					if budget_reached:
						break
			name = dir.get_next()
		dir.list_dir_end()
		if budget_reached:
			break
	var result: Dictionary = walk_reverse(target, reverse, max_depth, limit)
	result["resource_path"] = target
	result["max_depth"] = max_depth
	result["limit"] = limit
	result["scanned_resources"] = scanned_resources
	result["scan_complete"] = scan_limits.is_empty()
	result["scan_limits"] = scan_limits
	result["truncated"] = not scan_limits.is_empty() or result["depth_limited"] or result["result_limited"]
	return result

static func _dependency_path(raw: String) -> String:
	var path: String = raw
	if raw.begins_with("uid://"):
		var uid: int = ResourceUID.text_to_id(raw.get_slice("::", 0))
		path = ResourceUID.get_id_path(uid) if ResourceUID.has_id(uid) else raw.get_slice("::", 2)
	# Godot does not mix a resolved UID with its potentially stale fallback.
	return path if _is_project_path(path) else ""

static func walk_reverse(target: String, reverse: Dictionary, max_depth: int, limit: int) -> Dictionary:
	var pending: Array[String] = [target]
	var parent: Dictionary = {target: ""}
	var depths: Dictionary = {target: 0}
	var results: Array[Dictionary] = []
	var frontier: Array[String] = []
	var cursor: int = 0
	while cursor < pending.size():
		var item: String = pending[cursor]
		cursor += 1
		var depth: int = depths[item]
		if depth == max_depth:
			frontier.append(item)
			continue
		var owners: Array = reverse.get(item, [])
		owners.sort()
		for owner: String in owners:
			if parent.has(owner):
				continue
			if results.size() == limit:
				return {"dependents": results, "returned_count": results.size(), "depth_limited": false, "result_limited": true}
			parent[owner] = item
			depths[owner] = depth + 1
			pending.append(owner)
			var chain: Array[String] = [owner]
			var next: String = item
			while not next.is_empty():
				chain.append(next)
				next = parent[next]
			results.append({"path": owner, "depth": depth + 1, "chain": chain})
	var depth_limited: bool = false
	for last: String in frontier:
		for owner: String in reverse.get(last, []):
			if not parent.has(owner):
				depth_limited = true
				break
		if depth_limited:
			break
	return {"dependents": results, "returned_count": results.size(), "depth_limited": depth_limited, "result_limited": false}
