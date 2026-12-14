extends Node

class PickupHost:
	extends "res://scripts/main.gd"
	func _ready() -> void: pass
	func _process(_delta: float) -> void: pass
	func _physics_process(_delta: float) -> void: pass

var failures := 0
func check(ok: bool, why: String) -> void:
	if not ok:
		failures += 1
		push_error(why)

func _ready() -> void:
	var host := PickupHost.new()
	add_child(host)
	var state := {"alive":true,"calls":0,"at_cancel":-1}
	var fixed: Array = []
	for i in 100:
		fixed.append(["pistol",Vector3(10,0,10)])
	var reach := func(at:Vector3,_distance:float)->Vector3:
		state.calls += 1
		return at
	var point := func()->Vector3:
		state.calls += 1
		return Vector3(10,0,10)
	var alive := func()->bool:return state.alive
	get_tree().process_frame.connect(func():
		state.alive = false
		state.at_cancel = state.calls, CONNECT_ONE_SHOT)
	var result: Array = await host.pickups_for(RID(),"test",Rect2(-100,-100,200,200),0.0,fixed,[],{},point,reach,0.000000001,alive)
	check(not state.alive and state.at_cancel >= 0,"The test must cancel while placement yields")
	check(result.is_empty(),"Cancelled placement must discard partial pickup results")
	check(state.calls == state.at_cancel,"Freed-region callbacks must not run after cancellation")
	var calls_before: int = state.calls
	result = await host.pickups_for(RID(),"test",Rect2(),1.0,fixed,[],{},point,reach,0.0,alive)
	check(result.is_empty() and state.calls==calls_before,"Already-cancelled work must not query navigation")
	var world := preload("res://scripts/open_world.gd").new()
	var first := Node3D.new()
	var second := Node3D.new()
	add_child(first)
	add_child(second)
	world.tiles["test"]={"state":"in","node":first}
	check(world._tile_root_matches("test",first.get_instance_id()),"The live root owns its task")
	world.tiles["test"]["node"]=second
	check(not world._tile_root_matches("test",first.get_instance_id()),"Reloading the same tile id must cancel the old root's work")
	second.queue_free()
	check(not world._tile_root_matches("test",second.get_instance_id()),"Queued roots must not issue navigation queries")
	world.free()
	print("Pickup cancellation regression failures: ",failures)
	get_tree().quit(1 if failures else 0)
