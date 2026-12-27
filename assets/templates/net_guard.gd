class_name NetGuard
extends Node
## A client may only act for its own body.
##
## The transport sender id decides, never the pid in the payload. A payload pid is
## data the client chose; `multiplayer.get_remote_sender_id()` is the only identity
## the transport guarantees. Register every body on the server when it spawns, then
## gate each `s_*` handler on `allows()` before touching shared state.
##
##	@rpc("any_peer", "reliable")
##	func s_drop_cart(body_id: int, cart_id: int) -> void:
##		if not multiplayer.is_server():
##			return
##		if not net_guard.allows(multiplayer.get_remote_sender_id(), body_id):
##			return
##		# body_id is now proven to be the sender's own body.
##
## Attach one instance to the world root on the server. Clients never register.

signal claim_rejected(reason: String, sender_id: int, claimed_body_id: int)

## peer id -> body instance id. The server fills this; nothing else may.
var _body_by_peer: Dictionary = {}
var _rejections: int = 0


func register_body(peer_id: int, body: Node3D) -> void:
	if not multiplayer.is_server():
		push_warning("[NetGuard] register_body is server-only; ignored on peer %d." % multiplayer.get_unique_id())
		return
	if body == null or not is_instance_valid(body):
		return
	_body_by_peer[peer_id] = body.get_instance_id()


func forget_body(peer_id: int) -> void:
	_body_by_peer.erase(peer_id)


func body_for(peer_id: int) -> Node3D:
	var instance_id: int = int(_body_by_peer.get(peer_id, 0))
	if instance_id == 0:
		return null
	var node: Object = instance_from_id(instance_id)
	if node == null or not is_instance_valid(node):
		return null
	return node as Node3D


## Resolve a transport id to the peer it belongs to. A local call reports sender 0
## and belongs to this peer, never to "nobody".
func owner_peer(sender_id: int) -> int:
	if sender_id != 0:
		return sender_id
	return multiplayer.get_unique_id()


## True only when claimed_body_id is the body registered for the sender.
func allows(sender_id: int, claimed_body_id: int) -> bool:
	var owner: int = owner_peer(sender_id)
	var registered: int = int(_body_by_peer.get(owner, 0))
	var ok: bool = registered != 0 and registered == claimed_body_id
	if not ok:
		_rejections += 1
		claim_rejected.emit("body claim does not match the transport sender", sender_id, claimed_body_id)
	return ok


func allows_body(sender_id: int, body: Node3D) -> bool:
	if body == null or not is_instance_valid(body):
		return false
	return allows(sender_id, body.get_instance_id())


## A second guard for actions that are one-per-round: the first claim wins, later
## claims from anyone else are dropped. Key it on the resource, not the peer.
func claim_once(claims: Dictionary, key: StringName, sender_id: int) -> bool:
	if claims.has(key):
		_rejections += 1
		claim_rejected.emit("claim already taken", sender_id, 0)
		return false
	claims[key] = owner_peer(sender_id)
	return true


func rejection_count() -> int:
	return _rejections


func reset_run() -> void:
	_body_by_peer.clear()
	_rejections = 0
