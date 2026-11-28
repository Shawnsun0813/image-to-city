extends "res://art/geometry.gd"

func window(p: Node3D, loc: Vector3, w: float, h: float, yaw:=0.0):
	var frame:=group(p,"RecessedWindow",loc)
	frame.rotation.y=yaw
	box(frame,"Reveal",Vector3(0,0,.025),Vector3(w+.19,h+.18,.15),"timber")
	box(frame,"Glazing",Vector3(0,0,.11),Vector3(w,h,.09),"glass")
	box(frame,"Mullion",Vector3(0,0,.19),Vector3(.07,h,.09),"trim")
	box(frame,"Transom",Vector3(0,h*.12,.19),Vector3(w,.07,.09),"trim")
	box(frame,"Sill",Vector3(0,-h*.5-.09,.09),Vector3(w+.28,.16,.35),"stone")
	box(frame,"Lintel",Vector3(0,h*.5+.07,.07),Vector3(w+.23,.11,.23),"trim")

func arch_frame(p: Node3D, spring: Vector3, radius: float, width: float, ink: String):
	for i in 13:
		var a:=PI*i/13.
		var b:=PI*(i+1)/13.
		post(p,"Voussoir",spring+Vector3(cos(a),sin(a),0)*radius,spring+Vector3(cos(b),sin(b),0)*radius,width,.27,ink)

func shell(p: Node3D, w: float, h: float, d: float, ink: String):
	box(p,"Masonry",Vector3(0,h*.5,0),Vector3(w,h,d),ink)
	box(p,"Foundation",Vector3(0,.31,0),Vector3(w+.17,.62,d+.17),"stone")
	box(p,"EaveShadow",Vector3(0,h-.11,0),Vector3(w+.32,.22,d+.32),"ink")
	solid(body(p,"Walls",Vector3.ZERO),Vector3(0,h*.5,0),Vector3(w,h,d))

func dwelling(p: Node3D, w:float,h:float,d:float, rng:RandomNumberGenerator):
	shell(p,w,h,d,"plaster")
	var tile:="tile" if rng.randf()>.27 else "terracotta"
	roof(p,Vector3(0,h+.15,0),w+.94,d+.82,d*.32,tile)
	for x in [-w*.32,w*.32]:
		window(p,Vector3(x,h*.68,d*.5),.88,1.22)
	for z in [-d*.27,d*.27]:
		window(p,Vector3(w*.5,h*.65,z),.72,1.08,PI*.5)
	box(p,"Door",Vector3(0,1.04,d*.5+.07),Vector3(1.14,2.08,.16),"timber")
	box(p,"DoorPanel",Vector3(0,1.46,d*.5+.17),Vector3(.72,.62,.06),"glass")
	for x in [-w*.46,w*.46]:
		box(p,"HalfTimber",Vector3(x,h*.5,d*.5+.055),Vector3(.15,h,.12),"timber")
	box(p,"BeltCourse",Vector3(0,h*.46,d*.5+.08),Vector3(w,.12,.16),"timber")
	box(p,"Chimney",Vector3(-w*.28,h+d*.19,0),Vector3(.63,1.45,.71),"brick")

func clock_face(p:Node3D,center:Vector3,yaw:float):
	var face:=group(p,"ClockFace",center)
	face.rotation.y=yaw
	for ring in [[.88,"ink",0.],[.79,"brass",.06],[.70,"plaster",.105]]:
		var disk:=cylinder(face,"Dial",Vector3(0,0,ring[2]),ring[0],ring[0],.09,24,ring[1])
		disk.rotation.x=PI*.5
	for i in 12:
		var angle:=TAU*i/12.
		var tick:=box(face,"Hour",Vector3(sin(angle)*.56,cos(angle)*.56,.18),Vector3(.048,.13,.04),"ink")
		tick.rotation.z=-angle
	post(face,"MinuteHand",Vector3(0,0,.22),Vector3(-.12,.48,.22),.052,.04,"ink")
	post(face,"HourHand",Vector3(0,0,.23),Vector3(.32,.11,.23),.075,.04,"ink")

func station(p:Node3D,w:float,h:float,d:float,window_count:int):
	shell(p,w,h,d,"brick")
	roof(p,Vector3(0,h,0),w+.9,d+1.,2.25,"tile")
	var front:=d*.5
	var facade:=SurfaceTool.new()
	facade.begin(Mesh.PRIMITIVE_TRIANGLES)
	triangle(facade,Vector3(-1.77,h-.06,front+.12),Vector3(4.37,h-.06,front+.12),Vector3(1.3,h+1.38,front+.12),Vector3.BACK)
	display(p,"StationGable",Vector3.ZERO,facade.commit(),"brick")
	for sign_x in [-1.,1.]:
		post(p,"RakedCoping",Vector3(1.3+3.13*sign_x,h-.07,front+.18),Vector3(1.3,h+1.43,front+.18),.19,.30,"trim")
	for sign_x in [-1.,1.]:
		for i in 8:
			box(p,"CornerStone",Vector3(sign_x*(w*.5-.18),.59+i*.68,front+.06),Vector3(.40+.12*(i%2),.29,.18),"trim")
	var center:=Vector3(1.3,3.63,front+.20)
	var glass_radius:=1.96
	var fan:=cylinder(p,"Fanlight",center,glass_radius,glass_radius,.18,40,"glass")
	fan.rotation.x=PI*.5
	box(p,"WaitingHallWindows",center+Vector3(0,-1.35,.025),Vector3(3.9,2.7,.18),"glass")
	arch_frame(p,center+Vector3(0,0,.14),2.,.25,"trim")
	for j in [-1.36,-.68,0.,.68,1.36]:
		var top:=sqrt(3.82-j*j)
		box(p,"FanlightMullion",center+Vector3(j,(top-2.6)*.5,.24),Vector3(.10,2.6+top,.15),"timber")
	box(p,"WindowRail",center+Vector3(0,0,.25),Vector3(4.1,.14,.18),"timber")
	for side in [-1,1]:
		var side_x:=-w*.39 if side<0 else w*.40
		window(p,Vector3(side_x,3.7,front),.95,1.62)
	var count:=clampi(window_count,1,8)
	for i in count:
		var z:=-d*.34 if count==1 else lerpf(-d*.34,d*.34,float(i)/(count-1))
		window(p,Vector3(w*.5,3.37,z),.85,1.42,PI*.5)
	box(p,"EntranceCanopy",Vector3(1.25,2.30,front+.80),Vector3(5.35,.24,1.6),"tile")
	var plaque:=Label3D.new()
	attach(p,plaque,"StationName",Vector3(1.3,2.55,front+1.65))
	plaque.text="H A R B O U R    S T A T I O N"
	plaque.font_size=40
	plaque.pixel_size=.0047
	plaque.modulate=Color("#f6e1b5")
	plaque.outline_size=3
	box(p,"StationSign",Vector3(1.3,2.55,front+1.60),Vector3(3.3,.37,.08),"green")
	for x in [-1.04,3.56]:
		box(p,"CanopyPost",Vector3(x,1.15,front+1.40),Vector3(.16,2.3,.16),"timber")
	var tower:=group(p,"ClockTower",Vector3(-w*.15,0,d*.22))
	var tw:=3.25
	shell(tower,tw,11.6,tw,"brick")
	for y in [3.6,8.65,11.38]:
		box(tower,"StringCourse",Vector3(0,y,0),Vector3(tw+.25,.22,tw+.25),"trim")
	for side in [-1,1]:
		box(tower,"Quoin",Vector3(side*1.50,5.75,1.66),Vector3(.17,11.45,.12),"trim")
	clock_face(tower,Vector3(0,10.02,1.68),0.)
	clock_face(tower,Vector3(1.68,10.02,0),PI*.5)
	window(tower,Vector3(0,6.3,1.65),.58,1.48)
	roof(tower,Vector3(0,11.7,0),4.17,4.17,1.95,"tile")
	cylinder(tower,"Finial",Vector3(0,13.98,0),.07,.015,.79,8,"brass")

func pavilion(p:Node3D,w:float,h:float,d:float,bays:int,market:bool):
	bays=clampi(bays,2,9)
	roof(p,Vector3(0,h,0),w+.8,d+.8,d*.34,"tile")
	for j in bays:
		var x:=lerpf(-w*.46,w*.46,float(j)/(bays-1))
		for sign_z in [-1.,1.]:
			var z:float=d*.42*sign_z
			box(p,"TimberColumn",Vector3(x,h*.5,z),Vector3(.23,h,.23),"timber")
			solid(body(p,"Post",Vector3(x,0,z)),Vector3(0,h*.5,0),Vector3(.23,h,.23))
			box(p,"StoneFoot",Vector3(x,.2,z),Vector3(.38,.4,.38),"stone")
			post(p,"KneeBrace",Vector3(x,h-.9,z),Vector3(x+.64,h-.23,z),.11,.13,"timber")
			post(p,"KneeBrace",Vector3(x,h-.9,z),Vector3(x-.64,h-.23,z),.11,.13,"timber")
		box(p,"TieBeam",Vector3(x,h-.28,0),Vector3(.17,.30,d),"timber")
	for sign_z in [-1.,1.]:
		box(p,"ArcadeBeam",Vector3(0,h-.18,d*.42*sign_z),Vector3(w,.29,.24),"timber")
	if market:
		# The canvas valances follow the outer bays without closing the passage.
		for i in bays-1:
			var step:=w*.92/(bays-1)
			var left:float=-w*.46+step*i
			for k in 6:
				var cloth:=box(p,"StripedAwning",Vector3(left+step*(k+.5)/6.,h-.54,d*.51),Vector3(step/6.+.011,.07,.84),"plaster" if k%2 else "terracotta")
				cloth.rotation.x=.21
				box(p,"AwningHem",Vector3(cloth.position.x,h-.68,d*.51+.41),Vector3(step/6.+.008,.17,.065),"plaster" if k%2 else "terracotta")
		var fish:=SurfaceTool.new()
		fish.begin(Mesh.PRIMITIVE_TRIANGLES)
		for j in 3:
			var x:float=(j-1)*w*.28
			box(p,"FishCounter",Vector3(x,.55,0),Vector3(2.1,1.1,1.45),"timber")
			solid(body(p,"Counter",Vector3(x,0,0)),Vector3(0,.55,0),Vector3(2.1,1.1,1.45))
			for k in 3:
				var cx:=x+(k-1)*.6
				cylinder(p,"MarketBasket",Vector3(cx,1.21,.17),.18,.26,.25,8,"sand")
				for m in 3:
					brush_clump(fish,Vector3(cx+(m-1)*.115,1.37,.17),Vector3(.075,.08,.19),750+j*23+k*3+m)
			box(p,"FulfilmentCrate",Vector3(x+.68,.31,1.06),Vector3(.77,.62,.56),"timber")
			for y in [.14,.43]: box(p,"CrateBand",Vector3(x+.68,y,1.35),Vector3(.82,.07,.07),"sand")
		display(p,"FreshCatch",Vector3.ZERO,fish.commit(),"#a4b7ac")
	else:
		box(p,"PlatformBench",Vector3(0,.48,0),Vector3(w*.68,.14,.45),"timber")

func interactable(parent:Node3D,record:Dictionary):
	var loc=record.at
	var p:=body(parent,record.name,Vector3(loc[0],0,loc[1]))
	p.set_meta("object_id",record.id)
	p.set_meta("action",record.action)
	if record.has("item"): p.set_meta("item_id",record.item)
	if record.action=="gate":
		var width:=2.25
		solid(p,Vector3(width*.5,1,0),Vector3(width,2,.18))
		for i in 9:
			box(p,"CedarSlat",Vector3(.12+i*.25,1,0),Vector3(.21,1.91,.12),"timber")
		for y in [.32,1.62]:
			box(p,"LatchRail",Vector3(width*.5,y,.07),Vector3(width,.16,.13),"ink")
		post(p,"Diagonal",Vector3(.12,.33,-.10),Vector3(width-.14,1.65,-.10),.13,.11,"timber")
		marker(p,"Operate",Vector3(1,0,-1.3))
		marker(p,"Aim",Vector3(1,1,0))
		for flank in [[-2.,4.],[4.25,4.]]:
			var wall:=body(parent,"CourtWall",p.position+Vector3(flank[0],0,0))
			solid(wall,Vector3(0,.85,0),Vector3(flank[1],1.7,.4))
			box(wall,"Plaster",Vector3(0,.85,0),Vector3(flank[1],1.7,.4),"plaster")
			box(wall,"TileCoping",Vector3(0,1.77,0),Vector3(flank[1]+.12,.16,.55),"tile")
	else:
		var ticket:bool=record.item=="ticket"
		var dims:=Vector3(1.12,1.86,.78) if ticket else Vector3(2.54,1.2,1.22)
		solid(p,Vector3(0,dims.y*.5,0),dims)
		box(p,"Cabinet",Vector3(0,dims.y*.5,0),dims,"green" if ticket else "timber")
		if ticket:
			box(p,"BrassFascia",Vector3(0,1.31,.40),Vector3(.89,.68,.045),"brass")
			box(p,"TicketDisplay",Vector3(0,1.40,.44),Vector3(.58,.23,.045),"plaster")
			box(p,"TicketSlot",Vector3(0,1.08,.445),Vector3(.45,.075,.035),"ink")
			roof(p,Vector3(0,1.9,0),1.35,1.,.33,"tile")
		else:
			pavilion(p,2.64,2.38,1.56,2,false)
			for i in 4:
				cylinder(p,"WickerTray",Vector3(-.78+i*.5,1.26,.38),.16,.22,.13,10,"sand")
				cylinder(p,"Fruit",Vector3(-.78+i*.5,1.40,.38),.14,.08,.17,8,"terracotta")
		marker(p,"Operate",Vector3(0,0,1.5))
		marker(p,"Aim",Vector3(0,1.25 if ticket else .98,dims.z*.5-.02))
