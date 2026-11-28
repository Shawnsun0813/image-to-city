extends "res://art/waterfront.gd"

const View=preload("res://art/market_view.gd")
const Grain=preload("res://art/market_grain.png")
const BayWash=preload("res://art/market_pigment.gdshader")
var bay_materials:Dictionary={}

func pigment(mesh:MeshInstance3D, tint:String, kind:int=0, axis:int=1):
	var key=tint+"/"+str(kind)+"/"+str(axis)
	if not bay_materials.has(key):
		var m:=ShaderMaterial.new()
		m.shader=BayWash
		m.set_shader_parameter("fibre",Grain)
		m.set_shader_parameter("base",Color(tint))
		m.set_shader_parameter("kind",kind)
		m.set_shader_parameter("axis",axis)
		bay_materials[key]=m
	mesh.material_override=bay_materials[key]
	return mesh

func plank(p:Node3D,title:String,at:Vector3,size:Vector3,col:String):
	return pigment(box(p,title,at,size,"timber"),col,1,size.max_axis_index())

func spar(p:Node3D,title:String,a:Vector3,b:Vector3,w:float,h:float,col:String):
	return pigment(post(p,title,a,b,w,h,"timber"),col,1,1)

# All wicker, rigging and catch meshes are batched per pigment in the local asset.
func cord(points:Array,rad:float,col:String,sides:int=6):
	var surface:=batch(col)
	var rings:Array=[]
	for i in points.size():
		var tangent:Vector3=(points[mini(i+1,points.size()-1)]-points[maxi(i-1,0)]).normalized()
		var ref:=Vector3.UP if absf(tangent.y)<.94 else Vector3.FORWARD
		var u:=tangent.cross(ref).normalized()
		var v:=tangent.cross(u).normalized()
		var ring:Array=[]
		for j in sides: ring.append(points[i]+rad*(u*cos(TAU*j/sides)+v*sin(TAU*j/sides)))
		rings.append(ring)
	for i in points.size()-1:
		for j in sides:
			var a:Vector3=rings[i][j]
			var b:Vector3=rings[i][(j+1)%sides]
			quad(surface,a,b,rings[i+1][(j+1)%sides],rings[i+1][j],(a-points[i]+b-points[i]).normalized())

func basket(p:Node3D,at:Vector3,rx:float,rz:float,ht:float):
	var node:=group(p,"SplitReedBasket",at)
	var st:=batch("#77573d")
	for i in 32:
		var a:=TAU*i/32
		var b:=TAU*(i+1)/32
		var u:=Vector3(cos(a)*rx,0,sin(a)*rz)
		var v:=Vector3(cos(b)*rx,0,sin(b)*rz)
		quad(st,u*.74,v*.74,v+Vector3.UP*ht,u+Vector3.UP*ht,(u+v).normalized())
		triangle(st,Vector3.UP*.035,u*.79+Vector3.UP*.035,v*.79+Vector3.UP*.035,Vector3.UP)
		cord([u*.735,u*1.025+Vector3.UP*ht],.010,"#bd935e",5)
	for j in 7:
		var t:=j/6.
		var path:Array=[]
		for i in 65:
			var a:=TAU*i/64
			var frac:=lerpf(.748,1.015,t)+.012*cos(i*PI+j*PI)
			path.append(Vector3(cos(a)*rx*frac,ht*t,sin(a)*rz*frac))
		cord(path,.012 if j<6 else .026,"#caa471" if j%2==0 else "#b18454",6)
	flush(node)

func fish(p:Node3D,at:Vector3,angle:float,length:float,tone:String,pose_index:int):
	var node:=group(p,"LandedBream",at)
	node.rotation=Vector3(deg_to_rad([-19.,24.,-9.,34.][pose_index%4]),angle,deg_to_rad([-9.,6.,-4.,12.][pose_index%4]))
	# Each fish lies on its flank; a high shoulder tapers into the narrow caudal peduncle.
	var spans:=[.045,.59,.92,1.,.96,.76,.47,.23,.15]
	var xs:=[-.57,-.47,-.33,-.17,.015,.17,.28,.37,.43]
	var warm:=tone=="#b5786d"
	var belly:="#e7cec0" if warm else "#e0dace"
	var back:="#a36963" if warm else "#546d77"
	for i in spans.size()-1:
		var a0:float=xs[i]
		var a1:float=xs[i+1]
		for j in 20:
			var a:=TAU*j/20.
			var b:=TAU*(j+1)/20.
			var u:=Vector3(0,sin(a)*.130,cos(a)*.233)
			var v:=Vector3(0,sin(b)*.130,cos(b)*.233)
			var co:=cos((a+b)*.5)
			var tint:String=back if co>.58 else (belly if co<-.29 else tone)
			quad(batch(tint),(Vector3.RIGHT*a0+u*spans[i])*length,(Vector3.RIGHT*a1+u*spans[i+1])*length,(Vector3.RIGHT*a1+v*spans[i+1])*length,(Vector3.RIGHT*a0+v*spans[i])*length,(u+v).normalized())
	var root_f:=Vector3(.39,.012,0)*length
	var notch:=Vector3(.52,.032,0)*length
	for side:float in [-1.,1.]:
		var tip:=Vector3(.665,.038,side*.211)*length
		var heel:=Vector3(.45,.008,side*.044)*length
		quad(batch(back),root_f,heel,tip,notch,Vector3.UP)
		for k in 4:
			var t:float=.18+k*.20
			cord([heel,notch.lerp(tip,t)],.004,"#bca69a",4)
	# The dorsal fin and pectoral fin have a raised rim, visible edge-on above the basket.
	var ridge:=[Vector3(-.25,.003,.213),Vector3(-.14,.043,.318),Vector3(.04,.049,.282),Vector3(.19,.023,.191),Vector3(.25,.005,.142)]
	for i in ridge.size()-1:
		var a:Vector3=ridge[i]*length
		var b:Vector3=ridge[i+1]*length
		quad(batch(back),a,b,Vector3(b.x,.005,b.z*.62),Vector3(a.x,.005,a.z*.62),Vector3.UP)
		cord([Vector3(a.x,.003,a.z*.65),a],.004,"#bca89a",4)
	triangle(batch("#ba9383"),Vector3(-.17,.122,.014)*length,Vector3(.085,.162,-.106)*length,Vector3(-.072,.118,-.083)*length,Vector3.UP)
	var eye:=Vector3(-.42,.083,.057)*length
	brush_clump(batch("#d4b67e"),eye,Vector3(.038,.019,.039)*length,75)
	brush_clump(batch("#263943"),eye+Vector3.UP*.010,Vector3(.021,.013,.025)*length,46)
	brush_clump(batch("#deded2"),eye+Vector3(-.01,.024,-.006),Vector3(.006,.004,.007),3)
	cord([Vector3(-.35,.068,-.095)*length,Vector3(-.28,.118,-.009)*length,Vector3(-.31,.091,.097)*length],.006,"#987f72",5)
	for i in 5:
		var x:float=-.20+i*.078
		cord([Vector3(x,.102,.095)*length,Vector3(x+.024,.117,.057)*length],.005,"#c4cece",4)
	flush(node)
	for mesh in node.get_children():
		if mesh is MeshInstance3D and mesh.material_override.resource_name in [back,belly,tone]:
			pigment(mesh,"#c58f80" if warm else "#98aeb7",4)

func market_stand(p:Node3D):
	var booth:=group(p,"FishmongersBay")
	for x:float in [-3.40,2.72]:
		for z:float in [-3.34,-1.47]:
			var postmesh:=SurfaceTool.new()
			postmesh.begin(Mesh.PRIMITIVE_TRIANGLES)
			var plan:=[Vector2(-.122,-.103),Vector2(-.095,-.138),Vector2(.097,-.138),Vector2(.124,-.108),Vector2(.124,.105),Vector2(.090,.140),Vector2(-.102,.140),Vector2(-.123,.113)]
			for k in 8:
				var a:Vector2=plan[k]
				var b:Vector2=plan[(k+1)%8]
				var bottom:=Vector3(a.x,0,a.y)
				var next:=Vector3(b.x,0,b.y)
				quad(postmesh,bottom,next,next+Vector3.UP*3.17,bottom+Vector3.UP*3.17,Vector3(b.y-a.y,0,a.x-b.x).normalized())
			pigment(display(booth,"AdzedOakPost",Vector3(x,0,z),postmesh.commit(),"timber"),"#865f44",1)

			for end_x:float in [-1.,1.]:
				if (x<0. and end_x>0.) or (x>0. and end_x<0.):
					spar(booth,"PinnedKnee",Vector3(x,2.17,z),Vector3(x+end_x*.76,2.94,z),.16,.19,"#98764c")
			var nail:=cylinder(booth,"ForgedPeg",Vector3(x,2.80,z+.146),.042,.047,.042,10,"#4b4035")
			nail.rotation.x=PI*.5
			var collar:=body(booth,"ColumnFoot",Vector3(x,0,z))
			solid(collar,Vector3(0,1.5,0),Vector3(.25,3,.28))
		spar(booth,"TieAndTenon",Vector3(x,3.27,-3.7),Vector3(x,2.93,.88),.215,.19,"#795637")
		spar(booth,"OuterBracket",Vector3(x,2.08,-1.47),Vector3(x,2.97,-.61),.16,.21,"#9c7652")
	# A serving-end post carries a belayed line and an actual cork-and-cord net float.
	var fixture:=Vector3(2.72,1.11,-1.47)
	for j in 4:
		var wrap:Array=[]
		for k in 29:
			var a:=TAU*k/28
			var sx:=signf(cos(a))*pow(abs(cos(a)),.46)
			var sz:=signf(sin(a))*pow(abs(sin(a)),.46)
			wrap.append(fixture+Vector3(sx*.160,j*.032+.018*sin(a+.85),sz*.169))
		cord(wrap,.020,"#ac8e61",6)
	var float_at:=fixture+Vector3(.23,-.31,.18)
	brush_clump(batch("#539296"),float_at,Vector3(.118,.135,.115),493)
	for k in 8:
		var a:=TAU*k/8
		var line:=[fixture+Vector3(.15,.08,.12),float_at+Vector3(.07*cos(a),.105,.07*sin(a)),float_at+Vector3(.115*cos(a+.28),0,.115*sin(a+.28)),float_at+Vector3(0,-.12,0)]
		cord(line,.009,"#c0a06f",5)
	for y:float in [2.59,2.83]:
		var pin:=cylinder(booth,"RoundOakPeg",Vector3(2.72,y,-1.319),.032,.04,.039,12,"#664835")
		pin.rotation.x=PI*.5
	flush(booth)
	for z:float in [-3.43,-1.47,.56]:
		plank(booth,"LongitudinalPlate",Vector3(-.35,3.06-(z+1.47)*.068,z),Vector3(6.90,.24,.22),"#755139")
	for i in 16:
		var x:float=-3.67+i*.45
		spar(booth,"HandSawnRafter",Vector3(x,3.42,-3.79),Vector3(x,3.05,.90),.117,.16,"#966d4a")
	for j in 13:
		var z:float=-3.64+j*.345
		var deck=plank(booth,"SoffitBoard",Vector3(-.31,3.49-(z+3.64)*.08,z),Vector3(7.03,.085,.337),["#765642","#82664e","#6c5140"][j%3])
		deck.rotation.x=.08
	var skin=box(booth,"MetalCappedLeanTo",Vector3(-.31,3.39,-1.48),Vector3(7.15,.13,4.83),"tile")
	skin.rotation.x=.08
	# A partial back partition gives the seller a working aisle and a shaded preparation shelf.
	pigment(box(booth,"LimePlaster",Vector3(-.26,1.31,-3.41),Vector3(5.94,2.63,.13),"plaster"),"#d6cbc0",2)
	plank(booth,"PrepBench",Vector3(.28,.81,-2.97),Vector3(3.44,.09,.64),"#82664d")
	for z:float in [-3.35,-3.18]:
		for x:float in [-1.09,1.91]:
			plank(booth,"PrepLeg",Vector3(x,.39,z+.23),Vector3(.11,.78,.12),"#896d55")
	for shelf in 2:
		var y:float=[1.45,2.20][shelf]
		var span:float=[2.02,3.28][shelf]
		var cx:float=[1.14,.46][shelf]
		plank(booth,"BackShelf",Vector3(cx,y,-3.16),Vector3(span,.075,.39),"#756253")
		for side:float in [-1.,1.]:
			var bx:=cx+side*(span*.5-.20)
			spar(booth,"ShelfBracket",Vector3(bx,y-.28,-3.30),Vector3(bx,y-.055,-3.03),.065,.07,"#8b7255")
	for spec in [[-1.01,2.20,.32,"#829ca0"],[-.58,2.20,.27,"#b6afa1"],[.58,2.20,.37,"#647f81"],[.99,2.20,.21,"#9e876b"],[1.87,1.45,.29,"#88979a"]]:
		var at:=Vector3(spec[0],spec[1]+.05,-3.14)
		var h:float=spec[2]
		var col:String=spec[3]
		var jar=group(booth,"Stoneware",at)
		cylinder(jar,"Foot",Vector3(0,.13*h,0),.30*h,.47*h,.26*h,18,col)
		cylinder(jar,"JarBody",Vector3(0,.47*h,0),.47*h,.53*h,.42*h,18,col)
		cylinder(jar,"Shoulder",Vector3(0,.78*h,0),.53*h,.25*h,.2*h,18,col)
		cylinder(jar,"Mouth",Vector3(0,.93*h,0),.24*h,.30*h,.13*h,18,col)
		cylinder(jar,"Interior",Vector3(0,1.004*h,0),.22*h,.22*h,.013,18,"#514e46")
	for k in 4:
		var bowl:=Vector3(.54,1.54+k*.048,-3.10)
		cylinder(booth,"StackedEnamelBowl",bowl,.15,.205,.08,20,"#b5bbb4")
		cylinder(booth,"IndigoRim",bowl+Vector3.UP*.042,.203,.21,.014,20,"#66808d")
	# Uneven linen edge with a turned hem and a stripe in the yarn.
	var cloth:=SurfaceTool.new()
	cloth.begin(Mesh.PRIMITIVE_TRIANGLES)
	for i in 26:
		var corners:Array=[]
		for di in [0,1]:
			var t:float=(i+di)/26.
			var x:float=lerpf(.68,3.03,t)
			var dip:float=.20*sin(t*PI)+.05*sin(t*TAU*4.)
			corners.append([Vector3(x,3.02,-1.35),Vector3(x,2.76-dip*.35,-.29),Vector3(x,2.60-dip,.65),Vector3(x,2.48-dip,.64)])
		for j in 3:
			var a:Vector3=corners[0][j]
			var b:Vector3=corners[1][j]
			var c:Vector3=corners[1][j+1]
			var d:Vector3=corners[0][j+1]
			quad(cloth,a,b,c,d,(d-a).cross(b-a).normalized())
	pigment(display(booth,"FoldedSailcloth",Vector3.ZERO,cloth.commit(),"plaster"),"#d3c5ae",3)
	# Counter slightly forward of supports, with separate legs, planks and removable trays.
	var counter:=group(booth,"WetFishCounter",Vector3(-.65,0,-1.64))
	for x:float in [-1.22,1.22]:
		for z:float in [-.36,.40]: plank(counter,"TrestleLeg",Vector3(x,.47,z),Vector3(.11,.93,.12),"#856246")
	for j in 5:
		plank(counter,"CounterBoard",Vector3(0,.91,-.45+j*.215),Vector3(2.85,.105,.206),"#a48768" if j%2 else "#9b7f60")
	solid(body(counter,"CounterCollision",Vector3.ZERO),Vector3(0,.44,-.012),Vector3(2.82,.88,.90))
	for z:float in [-.42,.39]:
		plank(counter,"TableApron",Vector3(0,.78,z),Vector3(2.54,.16,.085),"#7f654c")
	plank(counter,"TrestleStretcher",Vector3(0,.29,-.26),Vector3(2.54,.095,.092),"#886f54")
	# An indigo work cloth changes plane over the board edge.
	var napkin:=SurfaceTool.new()
	napkin.begin(Mesh.PRIMITIVE_TRIANGLES)
	for k in 13:
		var l:float=-.80+k*.051
		var r:=l+.051
		var z:=.542
		var al:=.062*sin(k*.66)
		var ar:=.062*sin((k+1)*.66)
		quad(napkin,Vector3(l,.974,-.20),Vector3(r,.974,-.20),Vector3(r,.977,z+ar*.22),Vector3(l,.977,z+al*.22),Vector3.UP)
		quad(napkin,Vector3(l,.977,z+al*.22),Vector3(r,.977,z+ar*.22),Vector3(r,.65+ar,z+ar*.49),Vector3(l,.65+al,z+al*.49),Vector3.BACK)
	pigment(display(counter,"LinenWorkCloth",Vector3.ZERO,napkin.commit(),"plaster"),"#8097a1",3)
	var arrangements:=[
		[Vector3(-.09,.038,-.095),Vector3(.04,.065,.09),Vector3(.04,.118,-.026)],
		[Vector3(-.13,.06,.086),Vector3(.075,.093,-.094),Vector3(.080,.131,.059)],
		[Vector3(.02,.035,-.09),Vector3(-.04,.112,.10)]]
	for j in 3:
		var cx:float=-.90+j*.91
		var height:float=[1.00,1.085,1.035][j]
		var center:=Vector3(cx,height,.105 if j!=1 else -.03)
		if j==1: plank(counter,"TrayFoot",center+Vector3.DOWN*.075,Vector3(.64,.15,.44),"#937857")
		basket(counter,center,.474,.335,.113)
		for ice in 29:
			var theta:=ice*2.4
			var dist:=sqrt(ice/29.)*.91
			var chip:=center+Vector3(.405*dist*cos(theta),.108+.035*(1.-dist)+.012*cos(ice*3.4),.267*dist*sin(theta))
			brush_clump(batch(["#b2c5c1","#c1cdc2","#a5b8b7"][ice%3]),chip,Vector3(.094,.045,.071),190+ice*17+j*73)
		flush(counter)
		for k in arrangements[j].size():
			var v:Vector3=arrangements[j][k]
			var headings:=[-1.18,.37,1.92,-1.07,2.02,-.77,.47,-1.24]
			var tint:String=["#9babb0","#b5786d","#9ba7ad"][j]
			fish(counter,center+Vector3.UP*.125+v,headings[(j*3+k)%8],.626+.070*sin(j*4+k),tint,j+k)
	for k in 2:
		var at:=Vector3(1.48+k*.57,.22,-1.88-k*.34)
		for side:float in [-1.,1.]:
			for row in 4:
				plank(booth,"CrateSlat",at+Vector3(0,-.14+row*.104,side*.23),Vector3(.61,.086,.045),"#aa8961")
			plank(booth,"CrateCorner",at+Vector3(side*.27,.005,0),Vector3(.08,.45,.48),"#90734f")
		basket(booth,at+Vector3.UP*.23,.24,.19,.16)
	# A penned hanging scale, with a real suspended pan and yoke.
	var hook:=Vector3(1.64,2.98,-1.0)
	cord([hook,hook+Vector3.DOWN*.61],.015,"#534c43")
	var hub:=hook+Vector3.DOWN*.63
	var pan:=hub-Vector3.UP*.39
	for i in 36:
		var a:=TAU*i/36.
		var b:=TAU*(i+1)/36.
		var u:=Vector3(cos(a),0,sin(a))
		var v:=Vector3(cos(b),0,sin(b))
		for j in 4:
			var t:=j/4.
			var q:=(j+1)/4.
			var ra:=pan+Vector3.UP*(t*t*.092-.062)
			var rb:=pan+Vector3.UP*(q*q*.092-.062)
			quad(batch("#a98f62" if j<3 else "#806f52"),ra+u*t*.265,ra+v*t*.265,rb+v*q*.265,rb+u*q*.265,(u+v+Vector3.UP*3.).normalized())
	var rim:Array=[]
	for i in 37: rim.append(pan+Vector3(.267*cos(TAU*i/36),.032,.267*sin(TAU*i/36)))
	cord(rim,.014,"#c5a877",7)
	for i in 3:
		var a:=TAU*i/3
		var lug:=pan+Vector3(.251*cos(a),.045,.251*sin(a))
		var loop:Array=[]
		for j in 15: loop.append(lug+Vector3(.027*cos(TAU*j/14)*cos(a),.032*sin(TAU*j/14),.027*cos(TAU*j/14)*sin(a)))
		cord(loop,.008,"#786853")
		cord([hub,lug+Vector3.UP*.021],.009,"#6d6054",6)
	flush(booth)


func flagstone(center:Vector3,w:float,d:float,thickness:float,col:String,rng:RandomNumberGenerator):
	var pts:Array=[]
	for pair in [[-.5,-.34],[-.38,-.5],[.35,-.5],[.5,-.37],[.5,.36],[.37,.5],[-.38,.5],[-.5,.36]]:
		pts.append(center+Vector3(pair[0]*w+rng.randf_range(-.019,.019),rng.randf_range(-.011,.011),pair[1]*d+rng.randf_range(-.02,.02)))
	for i in pts.size():
		var a:Vector3=pts[i]
		var b:Vector3=pts[(i+1)%pts.size()]
		var c:=center+(a-center)*.97+Vector3.UP*.023
		var e:=center+(b-center)*.97+Vector3.UP*.023
		triangle(batch(col),c,e,center+Vector3.UP*.021,Vector3.UP)
		quad(batch(col),a,b,e,c,(b-a).cross(c-a).normalized())
		quad(batch(col),a,b,b-Vector3.UP*thickness,a-Vector3.UP*thickness,(a+b-2.*center).normalized())

func stone_landing(p:Node3D):
	var rng:=RandomNumberGenerator.new()
	rng.seed=35209
	var colors:=["#a99f96","#b8aa98","#a7a1a4","#c4b7a3","#b3aaa4","#a8a8a1","#988f85"]
	var steps:=group(p,"TideStair")
	pigment(box(steps,"LimeAndSandBedding",Vector3(3.50,-.055,-2.40),Vector3(17.82,.145,5.21),"stone"),"#827f7e",2)
	# Irregular surfacing extends back under the open aisle. Structural collision stays smooth.
	solid(body(steps,"UpperQuaySurface",Vector3.ZERO),Vector3(3.50,-.007,-2.40),Vector3(17.8,.14,5.20))
	for row in 9:
		var z:float=-4.72+row*.58
		var x:float=-5.4
		while x<12.4-.03:
			var size:=minf(12.4-x,rng.randf_range(.66,1.43))
			flagstone(Vector3(x+size/2,.064,z),size-.016,.56,.083,colors[rng.randi()%7],rng)
			x+=size
	for step in 11:
		var z:=.40+step*.42
		var y:float=-.085-step*.238
		var width:float=5.5-.16*step+.11*sin(step)
		var left:=2.52-width*.5
		pigment(box(steps,"CoursedRiser",Vector3(2.52,y-.19,z),Vector3(width-.02,.34,.46),"stone"),"#8d8983" if step<7 else "#71837e",2)
		var x:=left
		while x<left+width-.025:
			var w:=minf(left+width-x,rng.randf_range(.85,1.72))
			var tint:String=colors[rng.randi()%7] if step<8 else ["#7e8980","#83948b","#86897c"][rng.randi()%3]
			flagstone(Vector3(x+w*.5,y,z),w-.012,.49,.30,tint,rng)
			x+=w
	# The ramp follows the stone nosings so the capsule can climb back up the same stair.
	var ramp:=body(steps,"StairWalkingSurface",Vector3(2.52,-1.27,2.49))
	var slope:=solid(ramp,Vector3.ZERO,Vector3(3.91,.14,5.24))
	slope.rotation.x=atan2(.238,.42)
	for i in 12:
		plank(steps,"LandingBoard",Vector3(2.54,-2.60,4.77+i*.16),Vector3(3.95,.12,.152),["#786b57","#8e816a","#81735d"][i%3])
	solid(body(steps,"LandingFloor",Vector3(2.54,-2.60,5.64)),Vector3.ZERO,Vector3(3.96,.12,1.91))
	for at:Vector3 in [Vector3(.72,-2.05,6.32),Vector3(4.31,-1.91,6.34),Vector3(5.75,.33,.33),Vector3(9.8,.35,.24)]:
		var long:float=2.0 if at.y<0 else .95
		pigment(cylinder(steps,"WornMooringPile",at-Vector3.UP*long*.5,.146,.18,long,14,"timber"),"#847357",1)
		for j in 3:
			var loop:Array=[]
			for k in 25: loop.append(at+Vector3(.185*cos(TAU*k/24),-.22+j*.04,.185*sin(TAU*k/24)))
			cord(loop,.025,"#bc9968",5)
		var cap:=cylinder(steps,"PileEndgrain",at+Vector3.UP*.007,.167,.161,.03,14,"#b5a185")
		cap.rotation.y=.12
	# Visible stone aggregate runs below the surface along the lowest stair.
	for i in 64:
		var x:=rng.randf_range(-2.,15.)
		var z:=rng.randf_range(4.7,8.)
		var v:=rng.randf_range(.10,.45)
		brush_clump(batch(["#748d85","#829b8c","#a4a487"][i%3]),Vector3(x,-3.47+rng.randf_range(-.12,.09),z),Vector3(v,.40*v,v*.62),rng.randi())
	flush(steps)
	# Finish the shared tessellated stone materials in object space.
	for node in steps.get_children():
		if node is MeshInstance3D and node.material_override.resource_name in colors:
			var ink:=Color(node.material_override.resource_name).lerp(Color("#938e91"),.31).darkened(.15)
			pigment(node,"#"+ink.to_html(false),2)

func hull_point(t:float,side:float,course:float)->Vector3:
	var beam:=.087+1.13*pow(maxf(0.,sin(PI*t)),.74)
	var sheer:=.66+.37*pow(absf(2.*t-1.),2.25)
	return Vector3(lerpf(-3.8,3.8,t),lerpf(-.16,sheer,course),side*beam*lerpf(.25,1.,pow(course,.74)))

func packet(p:Node3D):
	var boat:=group(p,"MooredFishCarrier",Vector3(8.55,-3.35,6.65))
	boat.rotation.y=-1.28
	for side:float in [-1.,1.]:
		for course in 5:
			var ink:String=["#87604d","#ac7657","#c3a084","#e1d7bc","#c4ccbf"][course]
			for i in 26:
				var t:=i/26.
				var s:=(i+1)/26.
				var a:=hull_point(t,side,course/5.)
				var b:=hull_point(s,side,course/5.)
				var c:=hull_point(s,side,(course+1)/5.)
				var d:=hull_point(t,side,(course+1)/5.)
				quad(batch(ink),a,b,c,d,Vector3(0,.03,side))
				quad(batch("#967961"),d,c,c+Vector3(0,.022,side*.018),d+Vector3(0,.022,side*.018),Vector3.UP)
				if course==4:
					var in_a:=d-Vector3(0,.09,side*.14)
					var in_b:=c-Vector3(0,.09,side*.14)
					quad(batch("#bd9c6c"),d,c,in_b,in_a,Vector3.UP)
					quad(batch("#7a6858"),in_a,in_b,Vector3(in_b.x,.15,in_b.z*.66),Vector3(in_a.x,.15,in_a.z*.66),Vector3(0,.2,-side))
		var rim:Array=[]
		for i in 27: rim.append(hull_point(i/26.,side,1.)+Vector3.UP*.016)
		cord(rim,.045,"#8f6346",7)
	flush(boat)
	for i in 13:
		var t:float=(i+1)/15.
		var at:=hull_point(t,1.,.63)
		plank(boat,"BilgeFloor",Vector3(at.x,.16,0),Vector3(.53,.09,maxf(.24,at.z*1.61)),"#8c806c")
		for side:float in [-1.,1.]:
			spar(boat,"SteamBentFrame",Vector3(at.x,.18,at.z*side*.66),hull_point(t,side,1.)-Vector3(0,.13,side*.14),.07,.087,"#826f55")
	for t:float in [.18,.38,.65,.86]:
		var at:=hull_point(t,1.,1.)
		plank(boat,"Thwart",Vector3(at.x,.55,0),Vector3(.32,.085,at.z*1.71),"#b29a73")
	spar(boat,"Mast",Vector3(-.96,.17,0),Vector3(-1.06,4.90,0),.115,.135,"#947953")
	for v:Vector3 in [Vector3(-3.53,.91,0),Vector3(3.48,.90,0),Vector3(.65,.63,.99)]:
		cord([Vector3(-1.06,4.79,0),v.lerp(Vector3(-1.06,4.79,0),.49)-Vector3.UP*.09,v],.021,"#8c795c")
	# Small pilothouse leaves the forward hold open.
	pigment(box(boat,"Cabin",Vector3(-1.45,.87,0),Vector3(1.46,.86,1.20),"plaster"),"#d4c8a8",2)
	for side:float in [-1.,1.]:
		for i in 3:
			plank(boat,"WindowJamb",Vector3(-1.90+i*.45,1.01,side*.614),Vector3(.39,.37,.034),"#927752")
			box(boat,"CabinGlass",Vector3(-1.90+i*.45,1.01,side*.636),Vector3(.32,.294,.030),"#526d71")
	plank(boat,"CabinRoof",Vector3(-1.44,1.37,0),Vector3(1.77,.12,1.53),"#998e70")
	plank(boat,"Oar",Vector3(.71,.69,-.22),Vector3(2.40,.058,.075),"#a78a5c")
	for x:float in [.45,1.25]: basket(boat,Vector3(x,.25,0),.36,.30,.25)
	# Each end of the painter is fixed to a specific fitting, with sag between the two.
	for pair in [[Vector3(-3.59,.90,0),Vector3(4.31,-2.06,6.34)],[Vector3(3.49,.88,0),Vector3(9.80,.16,.24)]]:
		var a:Vector3=boat.transform*pair[0]
		var b:Vector3=pair[1]
		var line:Array=[]
		for j in 13:
			var t:=j/12.
			line.append(a.lerp(b,t)-Vector3.UP*.38*sin(PI*t))
		cord(line,.031,"#ac926c",7)
	flush(p)

func shore_details(p:Node3D,d:Dictionary):
	super.shore_details(p,d)
	if d.id!="A": return
	p.get_node("MarketLanding").free()
	var bay:=group(p,"FishAuctionLanding",View.ORIGIN)
	bay.rotation.y=View.ANGLE
	market_stand(bay)
	stone_landing(bay)
	packet(bay)

func fishing_boat(p:Node3D,pos:Vector3,angle:float):
	# Keep only the distant workboat beyond the single detailed carrier.
	if pos.x > -20.:
		super.fishing_boat(p,pos,angle+.38)
		var last=p.get_child(-1)
		last.scale=Vector3(.63,.73,.65)

func horizons(p:Node3D,expanded:bool):
	super.horizons(p,expanded)
	# This low headland closes the sightline behind the bridge; open sea stays to its right.
	var ridge_colors:=["#b2beca","#97acb5","#839da5"]
	for layer in 3:
		var surf:=SurfaceTool.new()
		surf.begin(Mesh.PRIMITIVE_TRIANGLES)
		for i in 128:
			var pts:Array=[]
			for index in [i,i+1]:
				var z:float=-193.+index*1.76-layer*2.6
				var taper:=1.-smoothstep(-49.,30.-layer*4.,z)
				var h:float=(29.-layer*7.+3.2*sin(z*.074+layer*1.4)+2.6*cos(z*.19+layer)+1.05*sin(z*.54)+.53*cos(z*1.7))*taper-1.2
				pts.append(Vector3(145.-layer*21.+sin(z*.09)*3.4,h,z))
			var a:Vector3=pts[0]
			var b:Vector3=pts[1]
			quad(surf,a,b,Vector3(b.x,-4,b.z),Vector3(a.x,-4,a.z),Vector3(-1,.40,0))
		var mesh=display(p,"EstuaryHeadland",Vector3.ZERO,surf.commit(),ridge_colors[layer])
		mesh.material_override.set_shader_parameter("surface_kind",7)
		mesh.cast_shadow=GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	var skiffs:=p.find_children("HarborSkiff*","Node3D",false,false)
	for i in skiffs.size():
		if i%2==1: skiffs[i].free()

func market_figure(parent:Node3D,at:Vector3,index:int,rng:RandomNumberGenerator):
	if index!=0:
		super.market_figure(parent,at,index,rng)
		return
	# The existing fish seller works in the clear space between the bench and the counter.
	var pos:=View.point(Vector3(-.55,0,-2.54))
	var seller:=group(parent,"FishSeller",pos)
	seller.rotation.y=View.ANGLE+.23
	for side:float in [-1.,1.]:
		pigment(cylinder(seller,"Boot",Vector3(side*.103,.26,0),.083,.077,.49,12,"timber"),"#514e48")
	pigment(cylinder(seller,"IndigoJacket",Vector3(0,.94,0),.24,.204,.70,20,"plaster"),"#586d79")
	pigment(cylinder(seller,"Collar",Vector3(0,1.32,.008),.13,.081,.10,16,"plaster"),"#abb0ab")
	var head:=SphereMesh.new()
	head.radius=.135
	head.height=.34
	head.radial_segments=20
	head.rings=9
	pigment(display(seller,"Face",Vector3(0,1.48,.04),head,"plaster"),"#b29377")
	var cap:=SphereMesh.new()
	cap.radius=.15
	cap.height=.17
	cap.radial_segments=20
	cap.rings=7
	pigment(display(seller,"Headscarf",Vector3(0,1.601,.014),cap,"plaster"),"#a99d91",3)
	pigment(cylinder(seller,"Apron",Vector3(0,.87,.094),.20,.15,.59,18,"plaster"),"#c4b496",3)
	for side:float in [-1.,1.]:
		var elbow:=Vector3(side*.26,1.00,.09)
		var wrist:=Vector3(side*.13,1.11,.36)
		spar(seller,"RolledSleeve",Vector3(side*.15,1.25,.02),elbow,.123,.13,"#657d8a")
		spar(seller,"Forearm",elbow,wrist,.089,.095,"#bb9775")
		brush_clump(batch("#ba9779"),wrist,Vector3(.062,.047,.074),64+int(side))
	flush(seller)
