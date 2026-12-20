# gdmcp Command Workflows

## Diagnose editor state

```bash
gdmcp --json doctor
gdmcp --json editor state
gdmcp --json scenes current
gdmcp --json debug logs --level Error --limit 50
```

## Resolve names to paths

```bash
gdmcp --json nodes resolve Player
gdmcp --json scenes resolve Main
gdmcp --json scripts resolve player
gdmcp --json resources resolve icon
```

## Inspect a scene

```bash
gdmcp --json scenes tree --depth 4
gdmcp --json nodes get /root/Main/Player --fields position,visible
```

## Inspect a script

```bash
gdmcp --json scripts list --limit 50
gdmcp --json scripts read res://scripts/player.gd --lines 1:200
```

## Create a script

```bash
gdmcp --json scripts create res://scripts/enemy.gd --script-type GDScript
```

## Inspect a resource

```bash
gdmcp --json resources get res://player.tres
gdmcp --json resources get res://player.tres --fields resource_path,resource_name
```

## Modify a node property

```bash
gdmcp --json nodes properties set /root/Main/Player --property speed --value 300
```

## Move or rename a node

```bash
gdmcp --json nodes move /root/Main/Enemy --new-parent /root/World
gdmcp --json nodes rename /root/Main/Enemy --new-name Boss
```

## Replace a script explicitly

```bash
gdmcp --json scripts replace res://scripts/player.gd \
  --content-file ./player.gd \
  --apply
```

## Inspect a running game

```bash
gdmcp --json runtime info
gdmcp --json runtime tree --depth 4
gdmcp --json runtime nodes get /root/Main/Player
```

## Inspect logs progressively

```bash
gdmcp --json debug logs --limit 50
gdmcp --json debug logs --limit 50 --cursor 50
gdmcp --json debug logs --limit 100 --out ./logs.json
```

## Discover an advanced runtime tool

```bash
gdmcp --json tools search "runtime shader parameter" --limit 5
gdmcp --json tools schema set_runtime_shader_parameter
gdmcp --json tool-call set_runtime_shader_parameter \
  --args-file ./shader-request.json \
  --allow-open-world
```

## Preview and apply a batch

```bash
gdmcp --json batch preview ./operations.json
gdmcp --json batch apply ./operations.json --apply
```

Batch operations use registered tool names with JSON object arguments. They are
validated before the first request, then executed sequentially and are not
atomic; a later failure does not roll back earlier operations.

## Check the impact of a resource change

```bash
gdmcp --json resources where-used res://scenes/platform.tscn --max-depth 4 --limit 40
```

Read the reference chains, and check the scan and truncation flags. A missing
result does not rule out a dynamically loaded path.

## Capture a transient runtime change

Start this on the already running game, then reproduce the problem in the game
window before the frame window closes. The first sample contains the starting values;
subsequent samples include only changes. Use a snapshot instead for stable values.

```bash
gdmcp --json runtime trace /root/Main/Player --properties position,score --frames 120
```

## Diagnose a playing 3D animation with no visible motion

```bash
gdmcp --json runtime diagnose-animation /root/Main/Character/AnimationPlayer
```

Check track targets, observed bone motion, and mesh bindings separately. Do not
treat a moving playback position as proof of deformation. Do not auto-rebind.
