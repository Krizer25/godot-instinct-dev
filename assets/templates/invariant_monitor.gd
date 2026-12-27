class_name InvariantMonitor
extends Node
## Runtime invariant checker and recent-action ring buffer for catching deep logic bugs during QA or fuzz tests.

signal invariant_violated(rule_name: String, details: String, recent_actions: PackedStringArray)

@export var enabled: bool = true
@export var max_history: int = 24
@export var assert_on_violation: bool = false

var _rules: Dictionary = {}
var _history: PackedStringArray = PackedStringArray()
var _violations: Array[Dictionary] = []


func register_invariant(rule_name: String, check_fn: Callable) -> void:
	## check_fn must return "" (empty string) when valid, or a non-empty failure reason string when violated.
	_rules[rule_name] = check_fn


func record_action(action_label: String) -> void:
	var stamp: String = "[t=%d] %s" % [Time.get_ticks_msec(), action_label]
	_history.append(stamp)
	if _history.size() > max_history:
		_history.remove_at(0)


func _physics_process(_delta: float) -> void:
	if not enabled or _rules.is_empty():
		return
	check_now()


func check_now() -> int:
	var new_violations: int = 0
	for rule_name: String in _rules.keys():
		var fn: Callable = _rules[rule_name]
		if not fn.is_valid():
			continue
		var reason: String = str(fn.call())
		if reason != "":
			new_violations += 1
			var entry: Dictionary = {
				"rule": rule_name,
				"reason": reason,
				"history": _history.duplicate(),
			}
			_violations.append(entry)
			push_error("[INVARIANT VIOLATED] %s: %s | Last actions: %s" % [rule_name, reason, ", ".join(_history)])
			invariant_violated.emit(rule_name, reason, _history.duplicate())
			if assert_on_violation:
				assert(false, "Invariant violated: %s - %s" % [rule_name, reason])
	return new_violations


func get_violations() -> Array[Dictionary]:
	return _violations.duplicate(true)


func clear_violations() -> void:
	_violations.clear()
	_history.clear()
