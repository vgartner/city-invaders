extends Node
const Audit := preload("res://scripts/road_audit.gd")
var failures := 0
func check(ok: bool, why: String) -> void:
	if not ok:
		failures += 1
		push_error(why)
func _ready() -> void:
	var sparse := [[0,0,0],[5,0,1]]
	var dense := [[0,0,0],[0.1,0,0.02],[0.3,0,0.06],[2.5,0,0.5],[5,0,1]]
	var a: Array = Audit.samples(sparse,2)
	var b: Array = Audit.samples(dense,2)
	check(a.size()==4 and b.size()==4,"Sampling must not depend on graph segmentation")
	for i in a.size():
		check(a[i].at.is_equal_approx(b[i].at),"Dense and sparse curves must yield the same samples")
		b[i]["height"] = b[i].at.y
	check(is_equal_approx(b[-1].distance,5),"Route length includes the actual short end interval")
	var f: Array = Audit.profile(b,0.2,0.1,0.14)
	check(f.size()==3 and f.all(func(q:Dictionary)->bool:return q.kind=="steep"),"A natural grade has no artificial steps or dents")
	var uneven: Array = [{"at":Vector3(0,0,0),"distance":0.0,"height":0.0},{"at":Vector3(1,0.1,0),"distance":1.0,"height":0.1},{"at":Vector3(1.1,0.11,0),"distance":1.1,"height":0.11}]
	check(Audit.profile(uneven,0.2,0.1,0.14).is_empty(),"Actual distances and weighted interpolation must preserve a linear slope")
	uneven[1].height += 0.4
	f = Audit.profile(uneven,0.2,0.1,0.14)
	check(f.any(func(q:Dictionary)->bool:return q.kind=="step" and absf(q.value)>0.39),"A real height discontinuity must be reported with its residual")
	check(f.any(func(q:Dictionary)->bool:return q.kind=="dent"),"A real local bump must be detected")
	uneven[1].erase("height")
	check(Audit.profile(uneven,0.2,0.1,0.14).is_empty(),"A hole breaks continuity rather than manufacturing a long step")
	check(Audit.samples(dense,0).is_empty(),"Invalid step must not loop forever")
	var duplicates: Array = Audit.samples([[0,0,0],[0,0,0],[2,0,0],[2,0,0]],2)
	check(duplicates.size()==2 and is_equal_approx(duplicates[-1].distance,2),"Trailing duplicate graph points must retain the endpoint")
	check(Audit.supported_edge([{"y":2.0},{"y":2.001},{"y":2.002},{"y":2.0}]),"An isolated edge miss can have continuous support around it")
	check(not Audit.supported_edge([{"y":2.0},{},{"y":2.0},{"y":2.0}]),"A missing neighbouring patch stays a hole")
	check(not Audit.supported_edge([{"y":2.0},{"y":2.0,"blocked":"wall"},{"y":2.0},{"y":2.0}]),"Obstacles must not confirm a precision edge")
	check(not Audit.supported_edge([{"y":2.0},{"y":2.1},{"y":2.0},{"y":2.0}]),"A real height discontinuity stays actionable")
	var found: Array = []
	var totals: Dictionary = {}
	DevAgent._finding(found,totals,"tilt",Vector3(0.000123,2,0),0.0849,"first",1,"")
	DevAgent._finding(found,totals,"tilt",Vector3(1,2,0),0.0801,"weaker",2,"")
	check(is_equal_approx(found[0].size,0.0849) and is_equal_approx(found[0].signed,0.0849),"Rounding must not replace the strongest grouped sample")
	check(is_equal_approx(found[0].pos_exact[0],0.000123),"Exact coordinates must survive display rounding")
	DevAgent._finding(found,totals,"tilt",Vector3(2,2,0),-0.09,"stronger",3,"")
	check(is_equal_approx(found[0].signed,-0.09) and found[0].edge==3 and totals.tilt==3,"Grouped sign and location must match the true strongest sample")
	print("Street audit regression failures: ",failures)
	get_tree().quit(1 if failures else 0)
