# 01 - Godot 4 Architecture, Layer Cake, and Typed GDScript 2.0

## 1. Feature-Driven Folder Structure

Organize by feature or domain rather than dumping 80 scripts into one flat folder:

```text
res://
├── project.godot
├── autoloads/           # event_bus.gd, audio_manager.gd, save_manager.gd, scene_manager.gd
├── core/                # state_machine.gd, state.gd, hitbox.gd, hurtbox.gd, health_component.gd
├── entities/
│   ├── player/          # player.tscn, player.gd, player_stats.tres
│   └── enemies/         # charger/charger.tscn, charger.gd, charger_stats.tres
├── levels/              # arena_01.tscn, world.tscn
├── ui/                  # hud.tscn, pause_menu.tscn, main_theme.tres
├── assets/              # sprites/, models/, audio/, fonts/, shaders/
└── tests/               # run_tests.gd (headless CI / seeded regression)
```

## 2. Official GDScript 2.0 Member Ordering

Follow consistent top-to-bottom ordering inside every `.gd` file so Instinct and humans can scan scripts effortlessly:

1. `@tool` (if editor script)
2. `class_name`
3. `extends`
4. Docstring comment (`##`)
5. `signal` declarations
6. `enum` declarations
7. `const` constants
8. `@export` variables (grouped with `@export_group`)
9. Public `var` fields
10. Private `_var` fields
11. `@onready var` node references
12. Lifecycle overrides (`_init`, `_enter_tree`, `_ready`, `_process`, `_physics_process`, `_unhandled_input`)
13. Public methods
14. Private `_methods` and signal callbacks (`_on_*`)

## 3. Typed GDScript 2.0 Standards

Static typing unlocks faster bytecode execution, autocomplete, and parse-time bug catching:

```gdscript
class_name HealthComponent
extends Node

signal damaged(amount: int, current_hp: int, max_hp: int)
signal died

@export var max_hp: int = 100
@export var invuln_duration: float = 0.25

var current_hp: int = 0
var _invuln_timer: float = 0.0

func _ready() -> void:
	current_hp = max_hp

func _physics_process(delta: float) -> void:
	if _invuln_timer > 0.0:
		_invuln_timer = maxf(0.0, _invuln_timer - delta)

func apply_damage(amount: int) -> void:
	if amount <= 0 or current_hp <= 0 or _invuln_timer > 0.0:
		return
	current_hp = maxi(0, current_hp - amount)
	_invuln_timer = invuln_duration
	damaged.emit(amount, current_hp, max_hp)
	if current_hp == 0:
		died.emit()
```

- Always declare types on variables, parameters, return values (`-> void` or concrete type), and typed arrays (`var enemies: Array[Enemy] = []`).
- Use `StringName` (`&"jump"`, `&"idle"`) for hot-path input and animation lookups.
- Use `%UniqueNode` (Scene Unique Names) for internal scene lookups so reparenting inside a scene does not break `$Path/To/Node`.

## 4. Autoload Restraint vs Static Classes

- **Use Autoloads sparingly**: Only for genuine global singletons that need scene-tree lifecycle (`EventBus`, `AudioManager`, `SaveManager`, `SceneManager`).
- **Use `static func` utility classes** (`class_name CombatMath`, `class_name GridUtils`) whenever a helper needs no node lifecycle or state.
- **Use Custom `Resource` (`.tres`)** for data tables, stats, weapons, and enemy configs.

## 5. Signal Architecture (Call Down, Signal Up)

- **Local Signals**: A `HealthComponent` emits `died` -> parent `Enemy` handles death animation and `queue_free()`.
- **Scoped EventBus Autoload**: Cross-scene events (`enemy_killed(enemy_id: StringName, pos: Vector2)`, `score_changed(new_score: int)`, `camera_shake_requested(trauma: float)`). Keep `EventBus` strictly as signal declarations - never hide gameplay logic inside it.
- **Groups**: Use `add_to_group(&"enemies")` and `get_tree().get_nodes_in_group(&"enemies")` for loose queries without hard references.

## 6. Custom Resource Data Pattern (`.tres`)

Godot caches `.tres` resources in memory and shares the same instance across every node that loads it. Whenever a runtime script mutates a Resource (upgrades, durability, runtime buffs), duplicate it in `_ready()`:

```gdscript
# snippet: stubs EnemyStats
@export var base_stats: EnemyStats
var stats: EnemyStats

func _ready() -> void:
	stats = base_stats.duplicate(true) as EnemyStats # or duplicate_deep() in 4.5+
```

## 7. Node-Based Finite State Machine (FSM)

Keep player and enemy states modular by putting each state in its own child node under `StateMachine`:

- `State` base class defines `enter(prev_state: StringName, data: Dictionary)`, `exit()`, `update(delta: float)`, and `physics_update(delta: float)`.
- States never reach across to mutate sibling states directly; they emit `transition_requested.emit(self, &"next_state", {})`.
- `StateMachine` validates the target state exists before switching, preventing silent null-state crashes.
