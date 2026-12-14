extends Node3D

## Physical regression at the join between two asphalt materials on Maua.
## Uses the imported map, not a synthetic replacement floor.
func _ready() -> void:
	var city: Node3D = (load("res://city/mercado.glb") as PackedScene).instantiate()
	add_child(city)
	for mi: MeshInstance3D in city.find_children("*", "MeshInstance3D", true, false):
		if mi.name.begins_with("asphalt"):
			mi.create_trimesh_collision()
	await get_tree().physics_frame
	await get_tree().physics_frame
	var space := get_world_3d().direct_space_state
	var misses := 0
	var count := 0
	for ix in range(-40,41):
		for iz in range(-40,41):
			var x: float = -25.86+ix*0.0005
			var z: float = -376.11+iz*0.0005
			var query := PhysicsRayQueryParameters3D.create(Vector3(x,15,z),Vector3(x,-10,z),1)
			if space.intersect_ray(query).is_empty():
				misses += 1
			count += 1
	print("Maua imported surface: ",count," rays, ",misses," misses")
	if misses:
		push_error("Imported asphalt must have no crack at its material seam")
	get_tree().quit(1 if misses else 0)
