extends "res://art/landscape.gd"
## Clustered roofs and stepped shore of the station market. Distant facades are batched by pigment.
var washes := {}

func batch(ink:String) -> SurfaceTool:
	if not washes.has(ink):
		var surface:=SurfaceTool.new()
		surface.begin(Mesh.PRIMITIVE_TRIANGLES)
		washes[ink]=surface
	return washes[ink]

func flush(parent:Node3D, cast_distant_shadow:=true):
	for ink in washes:
		var strokes:SurfaceTool=washes[ink]
		strokes.index()
		var mesh:=display(parent,"Pigment",Vector3.ZERO,strokes.commit(),ink)
		if not cast_distant_shadow: mesh.cast_shadow=GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	washes.clear()

func block(center:Vector3, size:Vector3, ink:String):
	var h:=size*.5
	var a:=center-h
	var b:=center+h
	var s:=batch(ink)
	quad(s,Vector3(a.x,b.y,a.z),Vector3(b.x,b.y,a.z),b,Vector3(a.x,b.y,b.z),Vector3.UP)
	for sign_z in [-1,1]:
		var z:float=center.z+sign_z*h.z
		quad(s,Vector3(a.x,a.y,z),Vector3(a.x,b.y,z),Vector3(b.x,b.y,z),Vector3(b.x,a.y,z),Vector3(0,0,sign_z))
	for sign_x in [-1,1]:
		var x:float=center.x+sign_x*h.x
		quad(s,Vector3(x,a.y,a.z),Vector3(x,a.y,b.z),Vector3(x,b.y,b.z),Vector3(x,b.y,a.z),Vector3(sign_x,0,0))

func village_house(pos:Vector3,w:float,h:float,d:float,rng:RandomNumberGenerator):
	var wall:String=["#ead8b1","#f3e6cc","#ddc8ad","#e7d0b0"][rng.randi_range(0,3)]
	block(pos+Vector3.UP*h*.5,Vector3(w,h,d),wall)
	var x:=w*.56
	var z:=d*.58
	var e:=pos+Vector3.UP*h
	var ridge1:=e+Vector3(-x*.7,d*.36,0)
	var ridge2:=e+Vector3(x*.7,d*.37,0)
	var slate:String=["#535a62","#626a74","#74716f","#526a70"][rng.randi_range(0,3)]
	var s:=batch(slate)
	for sign_z in [-1,1]:
		quad(s,e+Vector3(-x,.03,z*sign_z),ridge1,ridge2,e+Vector3(x,.03,z*sign_z),Vector3(0,.87,.48*sign_z))
		block(e+Vector3(0,-.13,z*sign_z),Vector3(w*1.12,.22,.20),"#544a42")
	triangle(s,e+Vector3(x,0,-z),ridge2,e+Vector3(x,0,z),Vector3(.6,.8,0))
	triangle(s,e+Vector3(-x,0,z),ridge1,e+Vector3(-x,0,-z),Vector3(-.6,.8,0))
	for j in 3:
		var window_pos:=pos+Vector3((j-1)*w*.29,h*.65,d*.51)
		block(window_pos,Vector3(.64,h*.31,.15),"#736558")
		block(window_pos+Vector3(0,0,.09),Vector3(.075,h*.31,.05),"#d6c4a8")
	block(pos+Vector3(w*.51,h*.64,0),Vector3(.15,h*.29,.67),"#71665a")
	block(e+Vector3(-w*.26,d*.25,-d*.20),Vector3(.46,.94,.51),wall)

func lift(x:float,z:float)->float:
	return maxf(0,(-x-45.)*.36)*smoothstep(27.,5.,z)+maxf(0.,-z-71.)*.34+1.35*sin(x*.19+z*.12)

func hillside(parent:Node3D,x0:float,x1:float,z0:float,z1:float,nx:int,nz:int,rng:RandomNumberGenerator):
	# Close the elevated terrain all the way to the seabed when seen from street height.
	for edge in [[Vector2(x0,z0),Vector2(x1,z0),Vector2(0,-4)],[Vector2(x1,z0),Vector2(x1,z1),Vector2(2,0)],[Vector2(x1,z1),Vector2(x0,z1),Vector2(0,5)],[Vector2(x0,z1),Vector2(x0,z0),Vector2(-4,0)]]:
		var start:Vector2=edge[0]
		var end:Vector2=edge[1]
		var offset:Vector2=edge[2]
		var count:=ceili(start.distance_to(end)/2.5)
		for k in count:
			var a:=start.lerp(end,k/float(count))
			var b:=start.lerp(end,(k+1)/float(count))
			var ta:=Vector3(a.x,lift(a.x,a.y)+.02,a.y)
			var tb:=Vector3(b.x,lift(b.x,b.y)+.02,b.y)
			var ba:=Vector3(a.x+offset.x,-4.1,a.y+offset.y)
			var bb:=Vector3(b.x+offset.x,-4.1,b.y+offset.y)
			quad(batch("#88916a"),ta,tb,bb,ba,(tb-ta).cross(ba-ta).normalized())
	var colors=["#819562","#889964","#a0a86a","#71885d","#a8ac73"]
	for ix in nx:
		for iz in nz:
			var x:=lerpf(x0,x1,float(ix)/nx)
			var z:=lerpf(z0,z1,float(iz)/nz)
			var rx:=lerpf(x0,x1,float(ix+1)/nx)
			var rz:=lerpf(z0,z1,float(iz+1)/nz)
			var a:=Vector3(x,lift(x,z),z)
			var b:=Vector3(rx,lift(rx,z),z)
			var c:=Vector3(rx,lift(rx,rz),rz)
			var d:=Vector3(x,lift(x,rz),rz)
			quad(batch(colors[rng.randi_range(0,4)]),a,b,c,d,Vector3.UP)
			var px:float=(x+rx)*.5+rng.randf_range(-2.1,2.1)
			var pz:float=(z+rz)*.5+rng.randf_range(-2.4,2.4)
			var place:=Vector3(px,lift(px,pz)-.4,pz)
			var clustered:=sin(px*.14+pz*.10)+.74*cos(pz*.22-px*.05)
			if clustered>-.35 and rng.randf()<.86:
				village_house(place,rng.randf_range(3.0,5.2),rng.randf_range(2.1,4.2),rng.randf_range(2.9,4.3),rng)
			else:
				for n in (6 if clustered<-.3 else 2):
					var off:=Vector3(rng.randf_range(-1.8,1.8),rng.randf_range(1.6,3),rng.randf_range(-1.3,1.3))
					var clump_seed:=rng.randi()
					if n%2==0:
						var tone:="#5f8059" if (ix+iz+n)%3==0 else "#7f975f"
						brush_clump(batch(tone),place+off,Vector3(3.05,2.65,2.38),clump_seed)
	flush(parent,false)

func market_neighborhood(parent:Node3D):
	var rng:=RandomNumberGenerator.new()
	rng.seed=4289
	var group_node:=group(parent,"QuaysideQuarter")
	hillside(group_node,-102,-49,-68,12,10,13,rng)
	hillside(group_node,-50,66,-143,-78,22,13,rng)
	# Back of the ticket office and two staggered rows along the diagonal quay.
	for j in 7:
		village_house(Vector3(-45+j*5.3,.2,-20.5),4.6,rng.randf_range(4.,7.),4.2,rng)
	for pt in [[-22.4,7.2],[-25,12],[-33,11],[-39,15],[-47,16],[-55,21],[-62.8,23.4],[-68,28],[-46,4],[-52,6]]:
		var pos:=Vector3(pt[0],0,pt[1])
		street_shop(group_node,pos,rng.randf_range(3.1,4.6))
	flush(group_node)
	var walk_figures:=[[ -47.,31.6],[-52.3,31.9],[-57.2,32.8],[-38.5,24.2],[-35.2,23.0],[-26.8,17.5],[-22.,13.1],[-15.,6.9],[-27.,-3.4],[-21.2,-3.9],[-44.,28.6],[-61.5,35.7]]
	for j in walk_figures.size():
		var at=walk_figures[j]
		market_figure(group_node,Vector3(at[0],0,at[1]),j,rng)
	for at in [[-65.,25.3],[-41.,19.],[-12.8,-12.3],[-57.,17.7],[-35.,-4.1]]:
		var place:=Vector3(at[0],0,at[1])
		var willow:bool=at[0]>-22.
		post(group_node,"ForkedTrunk",place,place+Vector3(.21,3.2,0),.25,.26,"timber")
		for j in 12:
			var az:=2.4*j
			var tip:=place+Vector3(cos(az)*rng.randf_range(1.0,2.8),rng.randf_range(3.45,5.95),sin(az)*2.2)
			post(group_node,"Bough",place+Vector3(.15,2.45,0),tip,.095,.10,"#796345")
			for k in 32:
				var off:=Vector3(rng.randf_range(-.88,.88),rng.randf_range(-.55,.62),rng.randf_range(-.77,.77))
				if willow: off.y-=float(k%9)*.23
				var color:String=["#b78288","#edb2ba","#f1c8c7","#d499a4"][k%4]
				if willow: color=["#829349","#b6b76a","#9ba357","#74864d"][k%4]
				brush_clump(batch(color),tip+off,Vector3(.37,.23 if not willow else .49,.29),rng.randi())
	flush(group_node)

func market_figure(parent:Node3D,at:Vector3,index:int,rng:RandomNumberGenerator):
	var ink:String=["#475f80","#d8c2a0","#a56b58","#5b7875","#7685a3"][index%5]
	var pose:=group(parent,"MarketVisitor",at)
	pose.rotation.y=rng.randf_range(-2.4,2.4)
	for side:float in [-1.,1.]:
		post(pose,"Boot",Vector3(side*.105,.05,side*.06),Vector3(side*.092,.69,0),.14,.14,"#504a48")
	brush_clump(batch(ink),Vector3(0,.97,0),Vector3(.25,.55,.17),rng.randi())
	brush_clump(batch("#c39c7b"),Vector3(.01,1.52,.018),Vector3(.132,.203,.14),rng.randi())
	brush_clump(batch("#49474a"),Vector3(.01,1.64,-.005),Vector3(.15,.12,.15),rng.randi())
	for side:float in [-1.,1.]:
		post(pose,"Sleeve",Vector3(side*.19,1.22,0),Vector3(side*.26,.90,.06),.11,.12,ink)
		post(pose,"Forearm",Vector3(side*.26,.90,.06),Vector3(side*.18,.96,.25),.085,.08,"#c39c7b")
	if index%3==0:
		cylinder(pose,"StrawHat",Vector3(.01,1.66,0),.245,.09,.14,14,"#c4a780")
	flush(pose)

func street_shop(parent:Node3D,position_:Vector3,height:float):
	var shop:=group(parent,"QuayShop",position_)
	shop.rotation.y=PI*.5
	shell(shop,3.5,height,4.25,"plaster")
	roof(shop,Vector3.UP*height,4.15,4.87,1.12,"tile")
	for x:float in [-1.6,1.6]:
		box(shop,"FramePost",Vector3(x,height*.5,2.18),Vector3(.14,height,.16),"timber")
	window(shop,Vector3(.82,height*.57,2.15),.94,1.04)
	window(shop,Vector3(1.78,height*.55,-.11),1.24,1.15,PI*.5)
	window(shop,Vector3(-1.78,height*.55,.61),.80,.94,-PI*.5)
	box(shop,"DoorFrame",Vector3(-.70,1.08,2.16),Vector3(1.05,2.15,.19),"timber")
	box(shop,"DoorPanel",Vector3(-.70,1.07,2.28),Vector3(.78,1.90,.09),"#65503e")
	for y:float in [.43,.62,.81]:
		box(shop,"PanelRail",Vector3(-.70,y,2.34),Vector3(.74,.055,.05),"#9e794e")
	for side:float in [-1,1]:
		box(shop,"Beam",Vector3(side*1.79,height*.78,0),Vector3(.13,.15,4.32),"timber")
		post(shop,"CantedBracket",Vector3(side*1.53,1.98,2.17),Vector3(side*1.53,2.64,2.88),.11,.11,"timber")
	canvas(shop,-1.61,1.61,2.85,2.15,2)
	var tray:=group(shop,"DisplayTray",Vector3(.63,0,2.62))
	box(tray,"Shelf",Vector3(0,.71,0),Vector3(1.32,.14,.61),"timber")
	for x:float in [-.52,.52]:
		box(tray,"Leg",Vector3(x,.35,0),Vector3(.11,.70,.42),"#84623e")
	for k in 4:
		cylinder(tray,"Jar",Vector3((k-1.5)*.28,.96,0),.103,.13,.39,10,"#648487" if k%2 else "#a97451")
	post(shop,"SignBracket",Vector3(1.70,2.64,1.32),Vector3(2.61,2.64,1.32),.09,.09,"timber")
	box(shop,"CarvedSign",Vector3(2.20,2.34,1.32),Vector3(.73,.42,.085),"#4c6763")
	var badge:=cylinder(shop,"GiltEmblem",Vector3(2.22,2.34,1.37),.128,.128,.036,14,"brass")
	badge.rotation.x=PI*.5

func bridge(p:Node3D, design:Dictionary, arches:int):
	if design.id!="bridge.stone":
		super.bridge(p,design,arches)
		return
	var node:=group(p,"StoneBridge",Vector3(design.at[0],0,design.at[1]))
	node.set_meta("object_id",design.id)
	node.set_meta("arch_crown",2.0)
	var surface:=SurfaceTool.new()
	surface.begin(Mesh.PRIMITIVE_TRIANGLES)
	var deck:=body(node,"RaisedDeck",Vector3.ZERO)
	var width:=float(design.width)
	for i in 24:
		var a:float=-8.08+16.16*i/24.
		var b:float=-8.08+16.16*(i+1)/24.
		var ha:=2.55*(1.-pow(a/8.08,2))
		var hb:=2.55*(1.-pow(b/8.08,2))
		var aa:=-3.60+5.60*sqrt(maxf(0,1.-pow(a/8.08,2)))
		var ab:=-3.60+5.60*sqrt(maxf(0,1.-pow(b/8.08,2)))
		var angle:=atan2(hb-ha,b-a)
		var mid:=Vector3((a+b)/2,(ha+hb)/2-.14,0)
		var dims:=Vector3(Vector2(b-a,hb-ha).length()+.018,.28,width)
		solid(deck,mid,dims).rotation.z=angle
		box(deck,"StoneDeck",mid,dims,"paving").rotation.z=angle
		for sign_z in [-1.,1.]:
			var z:float=sign_z*width*.5
			quad(surface,Vector3(a,ha,z),Vector3(b,hb,z),Vector3(b,ab,z),Vector3(a,aa,z),Vector3(0,0,sign_z))
			post(node,"ArchRing",Vector3(a,aa,z*1.02),Vector3(b,ab,z*1.02),.37,.24,"trim")
			var rim:=Vector3(mid.x,mid.y+.67,z*.96)
			solid(deck,rim,Vector3(dims.x,.90,.24)).rotation.z=angle
			box(node,"Parapet",rim,Vector3(dims.x,.86,.34),"stone").rotation.z=angle
			box(node,"Coping",rim+Vector3.UP*.45,Vector3(dims.x,.12,.46),"trim").rotation.z=angle
			if i%3==0: box(node,"Finial",rim+Vector3.UP*.46,Vector3(.38,.57,.40),"stone")
		quad(surface,Vector3(a,aa,-width*.5),Vector3(b,ab,-width*.5),Vector3(b,ab,width*.5),Vector3(a,aa,width*.5),Vector3.DOWN)
	display(node,"CarvedVault",Vector3.ZERO,surface.commit(),"stone")

func mountains(parent:Node3D,_rng:RandomNumberGenerator):
	var colors:=["#b1c6d6","#99b8cc","#829fb4","#78979c"]
	for layer in 4:
		var surface:=SurfaceTool.new()
		surface.begin(Mesh.PRIMITIVE_TRIANGLES)
		var distance:=162.-layer*17.
		for i in 150:
			var x:float=-198.+i*2.5
			var next:=x+2.5
			var points:=[]
			for xx:float in [x,next]:
				var base:=54.-layer*8.8
				var shape:=4.4*sin(xx*.036+layer*.8)+2.8*cos(xx*.068+layer)+2.25*sin(xx*.19+layer*.9)+.95*cos(xx*.59+layer)
				var tail:=1.-.66*smoothstep(93.,172.,xx)
				points.append(Vector3(xx,(base+shape)*tail-1.,-distance+4.3*sin(xx*.027+layer)))
			var a:Vector3=points[0]
			var b:Vector3=points[1]
			quad(surface,a,b,Vector3(b.x,-4,b.z),Vector3(a.x,-4,a.z),Vector3(0,.28,.96))
		display(parent,"DistantRange",Vector3.ZERO,surface.commit(),colors[layer])

func canvas(parent:Node3D,left:float,right:float,h:float,z:float,index:int):
	var cloth:=SurfaceTool.new()
	cloth.begin(Mesh.PRIMITIVE_TRIANGLES)
	var cloth_width:=right-left
	for i in 10:
		var x1:=left+cloth_width*i/10.
		var x2:=left+cloth_width*(i+1)/10.
		var fold1:=.085*cos(i*2.47+index)
		var fold2:=.085*cos((i+1)*2.47+index)
		for j in 3:
			var t:=j/3.
			var u:=(j+1)/3.
			var a:=Vector3(x1,h-.50*t-.24*sin(t*PI)+fold1*t,z+t*1.80)
			var b:=Vector3(x2,h-.50*t-.24*sin(t*PI)+fold2*t,z+t*1.80)
			var c:=Vector3(x2,h-.50*u-.24*sin(u*PI)+fold2*u,z+u*1.80)
			var d:=Vector3(x1,h-.50*u-.24*sin(u*PI)+fold1*u,z+u*1.80)
			quad(cloth,a,b,c,d,(d-a).cross(b-a).normalized())
			if j==2: quad(cloth,d,c,c-Vector3.UP*.16,d-Vector3.UP*.14,Vector3.BACK)
	display(parent,"CanvasSail",Vector3.ZERO,cloth.commit(),"#e9d0a5" if index%2 else "#e9dabc")
	post(parent,"BambooSpar",Vector3(left,h-.55,z+1.8),Vector3(right,h-.55,z+1.8),.07,.08,"timber")
	for x:float in [left,right]:
		post(parent,"GuyLine",Vector3(x,h-.52,z+1.8),Vector3(x,h+.12,z-.12),.025,.025,"timber")

func pavilion(p:Node3D,w:float,h:float,d:float,bays:int,market:bool):
	super.pavilion(p,w,h,d,bays,market)
	if not market: return
	for child in p.get_children():
		if str(child.name).begins_with("StripedAwning") or str(child.name).begins_with("AwningHem") or str(child.name)=="Fascia":
			child.free()
	var front:=d*.43
	for sign_z:float in [-1.,1.]:
		box(p,"EaveBoard",Vector3(0,h-.09,sign_z*(d+.8)*.5),Vector3(w+.81,.24,.17),"#514438")
		for j in 3:
			var y:float=(j+.5)*d*.105
			var hip:=minf((w+.8)*.26,(d+.8)*.42)
			var safe_width:=w+.8-2.*hip*(y+.18)/(d*.34)-.25
			box(p,"RoofPurlin",Vector3(0,h+y-.34,sign_z*front*(1.-j*.32)),Vector3(safe_width,.15,.20),"timber")
	for j in ceili(w*2.1):
		var x:float=-w*.51+j*.48
		for sign_z:float in [-1.,1.]:
			post(p,"ExposedRafter",Vector3(x,h-.13,sign_z*(front+.60)),Vector3(x,h-.29+d*.285*clampf((w*.54-absf(x))/(w*.25),0.,1.),0),.095,.14,"#83583b")
	for j in bays:
		var x:=lerpf(-w*.46,w*.46,float(j)/(bays-1))
		post(p,"KingPost",Vector3(x,h-.31,0),Vector3(x,h-.29+d*.275*clampf((w*.54-absf(x))/(w*.25),0.,1.),0),.21,.21,"timber")
		for side:float in [-1.,1.]:
			post(p,"SlopingTruss",Vector3(x,h-.26,side*front),Vector3(x,h-.28+d*.265*clampf((w*.54-absf(x))/(w*.25),0.,1.),0),.19,.23,"timber")
			post(p,"DiagonalBrace",Vector3(x,h-1.04,side*front),Vector3(x,h-.30,side*(front-.94)),.17,.17,"timber")
	for j in bays-1:
		var step:=w*.92/(bays-1)
		var x:float=-w*.46+step*(j+.5)
		block(Vector3(x,h-.57,front),Vector3(step-.18,.71,.13),"#674c36")
		for i in 9:
			block(Vector3(x+step*(i-4)/9.8,h-.53,front+.09),Vector3(.047,.48,.055),"#bd955f")
		for y:float in [h-.70,h-.53,h-.34]:
			block(Vector3(x,y,front+.12),Vector3(step-.32,.045,.06),"#bc9162")
		if j%2==0: canvas(p,x-step*.46,x+step*.46,h-.91,front,j)
		var lantern:=group(p,"MarketLantern",Vector3(x,h-.61,front-.43))
		post(lantern,"Chain",Vector3.ZERO,Vector3.DOWN*.46,.026,.026,"ink")
		cylinder(lantern,"Lamp",Vector3(0,-.70,0),.22,.26,.44,8,"#e1ba78")
		for v:float in [-.47,-.71,-.94]:
			cylinder(lantern,"LampRing",Vector3(0,v,0),.24,.24,.048,8,"ink")
	# Rear wall and corner return enclose the storeroom while the working aisle stays open.
	var back_z:=-front-.02
	box(p,"LimewashedBack",Vector3(0,h*.46,back_z),Vector3(w*.92,h*.92,.20),"#645550")
	solid(body(p,"StoreroomWall",Vector3.ZERO),Vector3(0,h*.46,back_z),Vector3(w*.92,h*.92,.20))
	for i in bays:
		var x:=lerpf(-w*.46,w*.46,float(i)/(bays-1))
		block(Vector3(x,h*.46,back_z+.13),Vector3(.19,h*.92,.14),"timber")
		if i<bays-1:
			var mid:=x+w*.46/(bays-1)
			window(p,Vector3(mid,h*.55,back_z+.13),1.26,1.10)
			window(p,Vector3(mid,h*.55,back_z-.13),1.26,1.10,PI)
	for i in 5:
		block(Vector3(0,.26+i*.19,back_z+.13),Vector3(w*.91,.17,.08),"#805c43")
	var return_x:=-w*.455
	box(p,"GableReturn",Vector3(return_x,1.57,back_z+.72),Vector3(.20,3.14,1.48),"plaster")
	solid(body(p,"ReturnWall",Vector3.ZERO),Vector3(return_x,1.57,back_z+.72),Vector3(.20,3.14,1.48))
	# Counter boxes, catch, citrus, rim hoops and produce slats are actual volumes.
	var rng:=RandomNumberGenerator.new()
	rng.seed=429+roundi(w*10)
	for i in bays-1:
		var x:float=lerpf(-w*.32,w*.32,float(i)/maxi(1,bays-2))
		for k in 3:
			var bx:=x+(k-1)*.53
			cylinder(p,"ReedBowl",Vector3(bx,1.32,.30),.20,.27,.23,12,"#ac8150")
			cylinder(p,"ReedRim",Vector3(bx,1.44,.30),.27,.27,.044,12,"#d9b372")
			for a in 7:
				var spot:=Vector3(bx+rng.randf_range(-.17,.17),1.45+rng.randf_range(0.,.09),.3+rng.randf_range(-.12,.12))
				brush_clump(batch(["#d89b4c","#aaaeb2","#b97964"][k]),spot,Vector3(.083,.072,.14),rng.randi())
		var crate_x:=x+.24
		block(Vector3(crate_x,.44,-1.3),Vector3(1.14,.86,.71),"#8d6647")
		for k in 4: block(Vector3(crate_x,.24+.17*k,-.91),Vector3(1.18,.105,.075),"#c29461")
	flush(p)

func station(p:Node3D,w:float,h:float,d:float,count:int):
	super.station(p,w,h,d,count)
	var front:=d*.5
	for x:float in [-w*.42,-w*.32,-w*.235,w*.19,w*.28,w*.39]:
		window(p,Vector3(x,3.8,front+.035),1.17,2.02)
		arch_frame(p,Vector3(x,4.84,front+.12),.66,.13,"trim")
		box(p,"LowerShopDoor",Vector3(x,1.17,front+.11),Vector3(1.26,2.30,.20),"#584e43")
	for y:float in [2.51,5.49,6.12]:
		box(p,"LimestoneCornice",Vector3(0,y,front+.14),Vector3(w+.25,.13,.32),"trim")
	for x:float in [-w*.48,-w*.25,w*.16,w*.46]:
		box(p,"Pier",Vector3(x,3.,front+.08),Vector3(.36,5.92,.27),"trim")
		for y:float in [.55,2.55,5.65]:
			box(p,"PierCapital",Vector3(x,y,front+.18),Vector3(.58,.25,.36),"stone")

func shore_details(p:Node3D,d:Dictionary):
	if d.id!="A":
		super.shore_details(p,d)
		return
	var rng:=RandomNumberGenerator.new()
	rng.seed=93202
	# Working quay at eye level. The boom and furled canvas lead from the bridge to the hall.
	var crane:=group(p,"FishHoist",Vector3(-17.9,0,15.2))
	cylinder(crane,"WindlassPost",Vector3(0,1.65,0),.17,.13,3.30,12,"timber")
	post(crane,"SwingArm",Vector3(0,2.85,0),Vector3(1.49,3.41,.38),.15,.15,"timber")
	post(crane,"HoistBrace",Vector3(0,2.01,0),Vector3(1.22,3.26,.32),.11,.11,"timber")
	post(crane,"Fall",Vector3(1.43,3.39,.38),Vector3(1.43,1.21,.38),.034,.034,"#8d7958")
	for i in 3:
		var box_pos:=Vector3(-1.08+i*.38,.37,-.37)
		box(crane,"FishBox",box_pos,Vector3(.47,.61,.81),"timber")
		for y:float in [.19,.43]: box(crane,"BoxSlat",Vector3(box_pos.x,y,.055),Vector3(.49,.09,.08),"#c4a174")
	var posts:=[Vector3(-11.55,0,7.2),Vector3(-13.65,0,10.8),Vector3(-16.75,0,14.5)]
	for i in posts.size():
		cylinder(p,"QuayPost",posts[i]+Vector3.UP*.56,.115,.10,1.12,9,"#8a7252")
		if i>0:
			var mid:Vector3=posts[i].lerp(posts[i-1],.5)+Vector3.UP*.66
			post(p,"MooringLine",posts[i]+Vector3.UP*.96,mid,.052,.052,"#b39870")
			post(p,"MooringLine",mid,posts[i-1]+Vector3.UP*.96,.052,.052,"#b39870")
	var stone_colors:=["#bdad96","#b2a18b","#c6b69c","#b8aa92","#a6a799","#c4b7a6"]
	for i in range(3, d.boundary.size()-2):
		var va=d.boundary[i]
		var vb=d.boundary[i+1]
		var a:=Vector3(va[0],0,va[1])
		var b:=Vector3(vb[0],0,vb[1])
		var along:=(b-a).normalized()
		var normal:=Vector3(along.z,0,-along.x)
		var length:=a.distance_to(b)
		for course in 7:
			var until:float=0.
			while until<length-.01:
				var span:=minf(length-until,rng.randf_range(.71,1.62))
				var y:float=-.48*course
				var off:=normal*rng.randf_range(.15,.29)
				var left:=a+along*until+off+Vector3.UP*y
				var right:=left+along*(span-.02)
				var bot:=Vector3.DOWN*rng.randf_range(.44,.48)
				var ink:String=stone_colors[rng.randi_range(0,5)]
				paint(ink).set_shader_parameter("surface_kind",8)
				var chip:=rng.randf_range(.035,.14)
				left+=Vector3.DOWN*rng.randf_range(.01,.035)
				right+=Vector3.DOWN*rng.randf_range(.01,.065)
				quad(batch(ink),left+along*chip,right,right+bot,left+bot,normal)
				triangle(batch(ink),left+along*chip,left+bot,left+Vector3.DOWN*chip,normal)
				triangle(batch("#847b67"),left-normal*.09,left+along*chip,left+Vector3.DOWN*chip,normal)
				quad(batch(ink),left-normal*.29,right-normal*.29,right,left,Vector3.UP)
				quad(batch("#887d6a"),left,left+bot,left+bot-normal*.24,left-normal*.24,-along)
				until+=span
		for j in maxi(1,int(length/1.2)):
			var pos:=a.lerp(b,rng.randf())+normal*rng.randf_range(.15,1.35)
			var r:=rng.randf_range(.20,.84)
			brush_clump(batch("#7e8c80"),pos+Vector3.DOWN*3.33,Vector3(r,r*.58,r*.81),rng.randi())
	flush(p)
	var dock:=group(p,"MarketLanding",Vector3(-41.9,0,33.3))
	dock.rotation.y=deg_to_rad(30)
	for k in 12:
		var step:=Vector3(-1.8+k*.33,-.12-k*.215,0)
		box(dock,"WornStep",step,Vector3(.36,.30,2.18),"stone")
		solid(body(dock,"WalkableStep",step),Vector3.ZERO,Vector3(.35,.26,2.18))
	for k in 24:
		box(dock,"LandingPlank",Vector3(3.10,-2.56,(k-11.5)*.25),Vector3(2.35,.14,.23),"timber")
	solid(body(dock,"Deck",Vector3(3.1,-2.56,0)),Vector3.ZERO,Vector3(2.35,.14,6.0))
	for z:float in [-2.8,-.95,1.0,2.85]:
		for x:float in [2.12,4.1]:
			cylinder(dock,"TarredPile",Vector3(x,-3.70,z),.14,.16,4.26,9,"#776954")
			for j in 3:
				cylinder(dock,"RopeTurns",Vector3(x,-1.92+j*.059,z),.168,.17,.047,9,"#bb9e71")
	for z:float in [-1.9,1.65]:
		post(dock,"DiagonalAnchor",Vector3(2.1,-3.35,z-.78),Vector3(4.1,-2.59,z+.59),.11,.13,"timber")

func fishing_boat(p:Node3D,pos:Vector3,angle:float):
	var boat:=group(p,"MooredFishingBoat",pos)
	boat.rotation.y=angle
	var hull:=SurfaceTool.new()
	hull.begin(Mesh.PRIMITIVE_TRIANGLES)
	for i in 14:
		var t:=float(i)/14.
		var u:=float(i+1)/14.
		for sign_x:float in [-1.,1.]:
			var a:=Vector3(sign_x*(.10+sin(t*PI)*1.12),.47+.32*pow(absf(2*t-1),2),lerpf(-3.9,3.9,t))
			var b:=Vector3(sign_x*(.10+sin(u*PI)*1.12),.47+.32*pow(absf(2*u-1),2),lerpf(-3.9,3.9,u))
			quad(hull,a,b,Vector3(b.x*.57,-.12,b.z*.92),Vector3(a.x*.57,-.12,a.z*.92),Vector3(sign_x,.1,0))
			post(boat,"Gunwale",a,b,.095,.11,"#d7ae73")
			post(boat,"PaintStripe",a-Vector3.UP*.15,b-Vector3.UP*.15,.063,.078,"#ad6045")
	display(boat,"ClinkerHull",Vector3.ZERO,hull.commit(),"#635448")
	for i in 9:
		var z:float=-3.0+i*.72
		box(boat,"HullBoard",Vector3(0,.27,z),Vector3(1.9*(1.-pow(absf(z)/4.,2)),.10,.69),"timber")
	for z:float in [-2.3,-.4,1.7]: box(boat,"Thwart",Vector3(0,.49,z),Vector3(1.75,.09,.30),"#b8915e")
	post(boat,"Mast",Vector3(0,.28,.4),Vector3(.13,5.32,.45),.105,.12,"timber")
	for tip:Vector3 in [Vector3(0,.7,-3.65),Vector3(.01,.72,3.7),Vector3(1.1,.52,-.3)]:
		post(boat,"Stay",tip,Vector3(.12,5.08,.45),.029,.029,"#978362")
	for x:float in [-.81,.81]:
		for z:float in [-1.4,1.22]: post(boat,"AwningPost",Vector3(x,.40,z),Vector3(x,1.91,z),.066,.066,"timber")
	quad(batch("#dac49c"),Vector3(-1.,1.91,-1.65),Vector3(1.,1.91,-1.65),Vector3(1.,2.03,1.36),Vector3(-1.,2.03,1.36),Vector3.UP)
	flush(boat)

func horizons(p:Node3D,expanded:bool):
	super.horizons(p,expanded)
	var lamp=p.get_node("LightOnTheHeadland")
	for old in lamp.get_children():
		if str(old.name).begins_with("BreakwaterRock"): old.free()
	var rng:=RandomNumberGenerator.new()
	rng.seed=144
	for i in 130:
		var t:=rng.randf()
		var x:float=lerpf(-23.,15.,t)+rng.randf_range(-2.9,2.9)
		var z:float=lerpf(42.,19.,t)+2.0*sin(t*10.)+rng.randf_range(-2.3,2.3)
		var r:=rng.randf_range(.35,1.72)
		var y:float=-3.62+1.35*smoothstep(.23,.81,t)+.45*sin(t*18.)
		brush_clump(batch(["#536e79","#677d84","#988d86","#b2a296"][i%4]),Vector3(x,y,z),Vector3(r*1.45,r*.94,r),rng.randi())
	for i in 28:
		var off:=Vector3(rng.randf_range(-3.2,3.2),rng.randf_range(-2.4,-1.7),rng.randf_range(-2.7,2.7))
		brush_clump(batch("#aaa18c"),lamp.position+off,Vector3(2.4,2.3,2.0),rng.randi())
	flush(p)
	fishing_boat(p,Vector3(-42.,-3.36,39.1),1.38)
	fishing_boat(p,Vector3(-27.5,-3.38,28.2),1.10)
	fishing_boat(p,Vector3(-17.2,-3.39,20.7),.99)

