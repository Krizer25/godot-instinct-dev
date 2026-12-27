class_name AudioPool3D
extends Node
## Pooled 3D one-shot SFX manager with random bank variation and pitch jitter.

@export var pool_size: int = 16
@export var bus_name: StringName = &"SFX"

var _players: Array[AudioStreamPlayer3D] = []
var _cursor: int = 0
var _rng: RandomNumberGenerator = RandomNumberGenerator.new()


func _ready() -> void:
	_rng.randomize()
	for _i in range(pool_size):
		var p := AudioStreamPlayer3D.new()
		p.bus = bus_name
		p.unit_size = 6.0
		p.max_distance = 36.0
		add_child(p)
		_players.append(p)


func play_one_shot(
	streams: Array[AudioStream],
	world_pos: Vector3,
	pitch_min: float = 0.93,
	pitch_max: float = 1.07,
	volume_db: float = 0.0
) -> void:
	if streams.is_empty() or _players.is_empty():
		return
	var p: AudioStreamPlayer3D = _players[_cursor]
	_cursor = (_cursor + 1) % _players.size()
	p.stop()
	p.global_position = world_pos
	p.stream = streams[_rng.randi_range(0, streams.size() - 1)]
	p.pitch_scale = _rng.randf_range(pitch_min, pitch_max)
	p.volume_db = volume_db
	p.play()
