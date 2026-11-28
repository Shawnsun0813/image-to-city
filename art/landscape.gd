extends "res://art/architecture.gd"

func tree(p:Node3D, loc:Vector3, rng:RandomNumberGenerator, blossom:bool):
	var node:=group(p,"Cherry" if blossom else "QuaysideTree",loc)
	var height:=rng.randf_range(3.1,4.4)
	post(node,"Trunk",Vector3.ZERO,Vector3(.12,height,0),.31,.28,"timber")
	for layer in 3:
		var st:=SurfaceTool.new()
		st.begin(Mesh.PRIMITIVE_TRIANGLES)
		for i in 13:
			var angle:=TAU*(i+layer*.17)/13.
			var reach:=rng.randf_range(.48,1.65)
			var mid:=Vector3(cos(angle)*reach,height+layer*.40+rng.randf_range(-.45,.5),sin(angle)*reach)
			if layer==0 and i%3==0: post(node,"Branch",Vector3(0,height*.56,0),mid,.14,.13,"timber")
			var size:=rng.randf_range(.43,.95)
			brush_clump(st,mid,Vector3(1.1,.88,1.07)*size,rng.randi())
		var inks:=["#ad8280","petal","peach"] if blossom else ["#5d7760","green","leaf"]
		display(node,"LeafWash",Vector3.ZERO,st.commit(),inks[layer])

func street(p:Node3D,road:Dictionary,moved:bool):
	var path:Array=road.get("move_path",road.path) if moved else road.path
	var node:=group(p,str(road.id).replace(".","_"))
	node.set_meta("object_id",road.id)
	for i in range(path.size()-1):
		var a:=Vector3(path[i][0],.009,path[i][1])
		var b:=Vector3(path[i+1][0],.009,path[i+1][1])
		var strip:=box(node,"Paving", (a+b)*.5,Vector3(road.width,.018,a.distance_to(b)),"paving")
		strip.rotation.y=atan2(b.x-a.x,b.z-a.z)
		for sign_x in [-1,1]:
			var trim:=box(node,"Curb",(a+b)*.5+strip.basis.x*float(road.width)*sign_x*.49+Vector3.UP*.01,Vector3(.13,.03,a.distance_to(b)),"stone")
			trim.rotation.y=strip.rotation.y

func shore_details(p:Node3D,d:Dictionary):
	var rng:=RandomNumberGenerator.new()
	rng.seed=d.seed
	var rocks:=SurfaceTool.new()
	rocks.begin(Mesh.PRIMITIVE_TRIANGLES)
	var center:=Vector2.ZERO
	for raw in d.boundary: center+=Vector2(raw[0],raw[1])
	center/=d.boundary.size()
	for i in d.boundary.size():
		var av=d.boundary[i]
		var bv=d.boundary[(i+1)%d.boundary.size()]
		var a:=Vector2(av[0],av[1])
		var b:=Vector2(bv[0],bv[1])
		var count:=maxi(2,int(a.distance_to(b)/1.65))
		for j in count:
			var pos:=a.lerp(b,(j+rng.randf())/count)
			var dir:=(pos-center).normalized()
			pos+=dir*rng.randf_range(.5,1.8)
			var r:=rng.randf_range(.64,1.74)
			brush_clump(rocks,Vector3(pos.x,-3.03+rng.randf_range(-.20,.48),pos.y),Vector3(r*1.3,r*.92,r),rng.randi())
	display(p,"QuaysideRocks",Vector3.ZERO,rocks.commit(),"#a7a391")
	if d.id=="A":
		var dock:=group(p,"FishersLanding",Vector3(-7.34,-1.53,10.8))
		for j in 16:
			box(dock,"DockPlank",Vector3(.03,0,(j-7.5)*.39),Vector3(2.15,.17,.36),"timber")
		for z in [-2.9,0.,2.9]:
			for x in [-.79,.79]:
				cylinder(dock,"MooringPile",Vector3(x,-.42,z),.125,.13,2.86,7,"timber")
		for j in 7:
			box(dock,"LandingStep",Vector3(-1.07-j*.28,.07+j*.204,-1.63),Vector3(.37,.23,1.18),"stone")
		for z in [-6.5,-3.2,4.3,7.6,11.0,14.3]:
			cylinder(p,"QuayBollard",Vector3(-8.58,.31,z),.19,.16,.62,8,"stone")
			cylinder(p,"BollardCap",Vector3(-8.58,.66,z),.20,.18,.12,8,"iron" if pigments.has("iron") else "ink")

func bridge(p:Node3D,design:Dictionary,arches:int):
	var at=design.at
	var node:=group(p,"StoneBridge",Vector3(at[0],0,at[1]))
	node.set_meta("object_id",design.id)
	var length:=float(design.span)+.16
	var width:=float(design.width)
	var road:=body(node,"Deck",Vector3.ZERO)
	solid(road,Vector3(0,-.16,0),Vector3(length,.32,width))
	box(road,"Footway",Vector3(0,-.16,0),Vector3(length,.32,width),"paving")
	var count:=clampi(arches,1,5)
	var span:=length/count
	for j in count:
		var x0:=-length*.5+j*span
		var st:=SurfaceTool.new()
		st.begin(Mesh.PRIMITIVE_TRIANGLES)
		for i in 22:
			var a:=PI*i/22.
			var b:=PI*(i+1)/22.
			var x1:=x0+(1.-cos(a))*span*.5
			var x2:=x0+(1.-cos(b))*span*.5
			var y1:=-3.96+sin(a)*3.36
			var y2:=-3.96+sin(b)*3.36
			var half:=width*.50
			for s in [-1.,1.]:
				var z:float=half*s
				quad(st,Vector3(x1,-.22,z),Vector3(x2,-.22,z),Vector3(x2,y2,z),Vector3(x1,y1,z),Vector3(0,0,s))
				var v1:=Vector3(x1,y1,z+s*.055)
				var v2:=Vector3(x2,y2,z+s*.055)
				post(node,"ArchStone",v1,v2,.29,.18,"trim" if i%3 else "stone")
			quad(st,Vector3(x1,y1,-half),Vector3(x1,y1,half),Vector3(x2,y2,half),Vector3(x2,y2,-half),Vector3.DOWN)
		display(node,"Vault",Vector3.ZERO,st.commit(),"stone")
	for sign_z in [-1,1]:
		var z:float=(width*.5-.18)*sign_z
		var rail:=body(node,"StoneParapet",Vector3(0,0,z))
		solid(rail,Vector3(0,.51,0),Vector3(length,1.02,.35))
		box(rail,"Plinth",Vector3(0,.12,0),Vector3(length,.24,.36),"stone")
		box(rail,"Handrail",Vector3(0,.91,0),Vector3(length,.20,.40),"trim")
		for j in 13:
			var x:=lerpf(-length*.49,length*.49,j/12.)
			box(rail,"Pier",Vector3(x,.53,0),Vector3(.33,1.06,.36),"stone")
			var crown:=cylinder(rail,"PierCap",Vector3(x,1.12,0),.25,.10,.17,4,"trim")
			crown.rotation.y=PI*.25

func mountains(p:Node3D,rng:RandomNumberGenerator):
	for layer in 4:
		var st:=SurfaceTool.new()
		st.begin(Mesh.PRIMITIVE_TRIANGLES)
		var distance:=154.-layer*21.
		var vertical:=94.-layer*14.
		var peaks:=PackedFloat32Array()
		for i in 32:
			peaks.append(vertical*(.6+.24*sin(i*.83+layer)+.19*sin(i*1.78-layer)+rng.randf_range(-.08,.08)))
		var colors:=["#c6d2ce","#adc0bc","#92aaa2","#839a89"]
		for i in 31:
			var x:=-200.+i*13.
			var jitter:=sin(i*.64+layer)*5.
			var next:=sin((i+1)*.64+layer)*5.
			var a:=Vector3(x,peaks[i],-distance+jitter)
			var b:=Vector3(x+13.,peaks[i+1],-distance+next)
			var c:=Vector3(x+13.,-6,-distance+16.+next)
			var d:=Vector3(x,-6,-distance+16.+jitter)
			triangle(st,a,b,d,Vector3(-.45,.68,.45))
			triangle(st,b,c,d,Vector3(.25,.61,.73))
		display(p,"DistantRange",Vector3.ZERO,st.commit(),colors[layer])

func uplands(p:Node3D, rng:RandomNumberGenerator):
	var st:=SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	for side in [-1.,1.]:
		for ring in 14:
			for x in 25:
				var az:=-24.-ring*5.
				var bz:=az-5.
				var ax:float=channel_center(az)+side*(channel_width(az)+x*6.)
				var bx:float=ax+side*6.
				var cx:float=channel_center(bz)+side*(channel_width(bz)+(x+1)*6.)
				var dx:float=cx-side*6.
				var a:=Vector3(ax,terrain_height(ax,az),az)
				var b:=Vector3(bx,terrain_height(bx,az),az)
				var c:=Vector3(cx,terrain_height(cx,bz),bz)
				var d:=Vector3(dx,terrain_height(dx,bz),bz)
				triangle(st,a,b,c,Vector3(.1,.9,.27))
				triangle(st,a,c,d,Vector3(-.11,.82,.35))
	display(p,"GreenTerraces",Vector3.ZERO,st.commit(),"#879978")
	var foliage:=SurfaceTool.new()
	foliage.begin(Mesh.PRIMITIVE_TRIANGLES)
	for i in 150:
		var x:=rng.randf_range(8.,110.)*(-1. if i%2 else 1.)
		var z:=rng.randf_range(-84.,-30.)
		if terrain_height(x,z)<-.5: continue
		brush_clump(foliage,Vector3(x,terrain_height(x,z)+1.,z),Vector3(2.4,2.2,2.1),rng.randi())
	display(p,"Woodland",Vector3.ZERO,foliage.commit(),"#809373")

func channel_center(z:float)->float:
	return 8.*sin((-z-24.)*.065)+3.*sin((-z-24.)*.14)

func channel_width(z:float)->float:
	return 3.5+2.7*(.5+.5*cos(z*.11))

func terrain_height(x:float,z:float)->float:
	var lift:=maxf(0.,-z-24.)*.25+(sin(x*.14+z*.08)*1.5+cos(x*.15))*clampf((-z-24.)/10.,0.,1.)
	var dist:=absf(x-channel_center(z))-channel_width(z)
	return lerpf(-4.1,-.8+lift,smoothstep(0.,18.,dist))

func horizons(p:Node3D,expanded:bool):
	var rng:=RandomNumberGenerator.new()
	rng.seed=733249
	var hills:=group(p,"UpRiver",Vector3(0,0,-49 if expanded else 0))
	mountains(hills,rng)
	uplands(hills,rng)
	var water:=box(p,"Estuary",Vector3(0,-3.48,-5),Vector3(385,.12,365),"water")
	water.set_meta("surface","海湾")
	var lighthouse:=group(p,"LightOnTheHeadland",Vector3(-3.,-.25,28.4))
	lighthouse.scale=Vector3.ONE*.86
	lighthouse.set_meta("object_id","skyline.lighthouse")
	for i in 8:
		var stone:=cylinder(lighthouse,"BreakwaterRock",Vector3(cos(i)*3.25,-2.35,sin(i)*2.7),4.,2.3,rng.randf_range(2.7,4.),7,"stone")
		stone.rotation.y=i*.7
	for part in [[0.,2.6,1.38,1.14,"plaster"],[2.6,2.,1.14,.99,"terracotta"],[4.6,1.95,.99,.85,"plaster"],[6.55,.44,1.15,1.13,"terracotta"],[6.99,1.,.64,.64,"glass"],[7.99,.9,1.09,.05,"terracotta"]]:
		cylinder(lighthouse,"LanternTower",Vector3(0,part[0]+part[1]*.5,0),part[2],part[3],part[1],14,part[4])
	for i in 44:
		var x:=rng.randf_range(9.,69.)*(-1. if i%2 else 1.)
		var z:=rng.randf_range(-77.,-61.)
		var h:=rng.randf_range(1.8,3.2)
		var w:=rng.randf_range(2.4,4.8)
		var ground:=terrain_height(x,z)-.3
		if ground<.2: continue
		box(hills,"HillsideHouse",Vector3(x,ground+h*.5,z),Vector3(w,h,2.6),"#cfbf9e")
		var cap:=cylinder(hills,"HillsideRoof",Vector3(x,ground+h+.42,z),1.,.21,1.03,4,"#8e9289")
		cap.scale=Vector3(w*.75,1,1.94)
		cap.rotation.y=PI*.25
	var shrine:=group(hills,"HilltopPavilion",Vector3(-44,terrain_height(-44,-71),-71))
	shrine.set_meta("object_id","skyline.pavilion")
	box(shrine,"Hall",Vector3(0,2.,0),Vector3(9.,4.,6.),"#b49d80")
	roof(shrine,Vector3(0,4.25,0),11.,8.,2.2,"#777f7a")
	roof(shrine,Vector3(0,6.,0),7.,5.,1.8,"#89918a")
	var dome:=group(hills,"DistantDome",Vector3(32,terrain_height(32,-52),-52))
	dome.set_meta("object_id","skyline.dome")
	dome.scale=Vector3.ONE*1.42
	box(dome,"Podium",Vector3(0,1.3,0),Vector3(7.2,4.6,5.3),"#c7bca3")
	cylinder(dome,"Drum",Vector3(0,4.7,0),2.7,2.7,2.6,12,"#d6c9aa")
	for i in 8:
		var angle:=TAU*i/8.
		var window_:=box(dome,"ArcadeWindow",Vector3(sin(angle)*2.65,4.67,cos(angle)*2.65),Vector3(.47,1.21,.12),"#728982")
		window_.rotation.y=angle
	cylinder(dome,"DomeSkirt",Vector3(0,6.48,0),3.1,2.62,1.1,16,"#719b92")
	cylinder(dome,"CopperCrown",Vector3(0,7.78,0),2.62,.38,1.5,16,"#88aaa2")
	cylinder(dome,"Lantern",Vector3(0,9.11,0),.39,.26,1.16,8,"#c1b99b")
	for i in 4:
		var boat:=group(p,"HarborSkiff",Vector3(-5.5+i*.6,-3.18,7.+6.4*i))
		boat.rotation.y=.15+i*.42
		var hull:=cylinder(boat,"PaintedHull",Vector3.ZERO,.61,1.02,.48,8,"timber")
		hull.scale.x=.76
		hull.scale.z=2.4
		box(boat,"Thwart",Vector3(0,.26,-.22),Vector3(1.38,.09,.38),"trim")
		post(boat,"Mast",Vector3(0,.22,-.5),Vector3(0,3.5,-.5),.07,.07,"timber")
		if i%2==0:
			var canvas:=SurfaceTool.new()
			canvas.begin(Mesh.PRIMITIVE_TRIANGLES)
			triangle(canvas,Vector3(.04,3.37,-.46),Vector3(.22,.71,-.40),Vector3(.31,.77,1.31),Vector3.RIGHT)
			display(boat,"LugSail",Vector3.ZERO,canvas.commit(),"#dacab0")
