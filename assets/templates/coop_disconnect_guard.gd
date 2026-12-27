class_name CoopDisconnectGuard
extends Node
## Safely tears down ENet multiplayer state when the host disconnects to prevent client segfaults.

signal returned_to_menu(reason: String)

var _is_tearing_down: bool = false


func _ready() -> void:
	multiplayer.server_disconnected.connect(_on_server_disconnected)
	multiplayer.connection_failed.connect(_on_connection_failed)


func safe_disconnect(reason: String) -> void:
	if _is_tearing_down:
		return
	_is_tearing_down = true
	Engine.time_scale = 1.0
	call_deferred("_finish_teardown", reason)


func _on_server_disconnected() -> void:
	safe_disconnect("Host closed the session.")


func _on_connection_failed() -> void:
	safe_disconnect("Could not connect to host.")


func _finish_teardown(reason: String) -> void:
	if multiplayer.multiplayer_peer != null:
		multiplayer.multiplayer_peer.close()
		multiplayer.multiplayer_peer = null
	_is_tearing_down = false
	print("[CoopDisconnectGuard] %s Back to the menu." % reason)
	returned_to_menu.emit(reason)
