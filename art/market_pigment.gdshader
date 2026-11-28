shader_type spatial;
render_mode cull_disabled,specular_disabled;
uniform sampler2D fibre : repeat_enable, filter_linear_mipmap_anisotropic;
uniform vec4 base : source_color;
uniform int kind=0;
uniform int axis=1;
varying vec3 local;
varying vec3 normal_l;
void vertex(){local=VERTEX;normal_l=NORMAL;}
void fragment(){
	vec3 n=abs(normalize(normal_l));
	vec2 uv=n.y>.68?local.xz:(n.x>n.z?local.zy:local.xy);
	float along=axis==0?local.x:(axis==1?local.y:local.z);
	float across=axis==0?(n.y>.65?local.z:local.y):(axis==1?(n.x>n.z?local.z:local.x):(n.y>.65?local.x:local.y));
	vec3 tex=texture(fibre,kind==1?vec2(across*1.9,along*.53):uv*.83).rgb;
	vec3 color=base.rgb;
	if(kind==1){
		float knot=texture(fibre,vec2(across*.86+.21,along*.21)).b;
		color*=.58+.66*tex.r+.19*tex.b+.13*knot;
		color=mix(color,vec3(.43,.35,.29),smoothstep(.69,.96,tex.r)*.23);
	}else if(kind==2){
		color*=.68+.57*tex.b+.16*tex.g;
		color=mix(color,vec3(.69,.69,.67),smoothstep(.58,.84,tex.b)*.26);
	}else if(kind==4){
		float belly=1.-smoothstep(-.073,.038,local.z);
		float dorsal=smoothstep(.025,.137,local.z);
		color=mix(color,vec3(.75,.69,.58),.58*belly);
		color=mix(color,color*vec3(.54,.70,.77),dorsal*.68);
		vec2 sc=local.xz*vec2(92.,156.);
		sc.x+=.5*mod(floor(sc.y),2.);
		float flake=smoothstep(.42,.51,length(fract(sc)-.5))*(1.-smoothstep(.47,.58,length(fract(sc)-.5)));
		color=mix(color,vec3(.81,.84,.81),.19*flake*smoothstep(.028,.076,local.y));
		color*=.97+.10*tex.b;
	}else if(kind==3){
		color*=.72+.48*tex.b+.13*tex.g;
		float stripe=1.-smoothstep(.027,.052,abs(fract(uv.x*2.1)-.34));
		color=mix(color,vec3(.32,.45,.49),.35*stripe);
	}else{
		color*=.78+.38*tex.b+.08*tex.g;
	}
	float dry=smoothstep(.70,.93,tex.g)*smoothstep(.46,.71,tex.b);
	ALBEDO=color*(1.-.065*dry)+vec3(.73,.69,.61)*.065*dry;
	if(kind==4){ EMISSION=color*.15; }
	ROUGHNESS=1.0;
}
void light(){ DIFFUSE_LIGHT+=LIGHT_COLOR*ATTENUATION*(.10+.78*max(dot(NORMAL,LIGHT),0.))/3.14159; }

