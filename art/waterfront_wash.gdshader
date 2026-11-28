shader_type spatial;
render_mode cull_disabled, specular_disabled;
uniform vec4 pigment : source_color = vec4(0.8,0.7,0.57,1.);
uniform float water = 0.;
uniform int surface_kind = 0;
uniform int grain_axis = 1;
varying vec3 world_p;
varying vec3 object_p;
varying vec3 n_world;
varying vec3 n_local;
float hash(vec2 p) {
    vec3 a=fract(vec3(p.xyx)*vec3(.1031,.1030,.0973));
    a+=dot(a,a.yzx+33.33);
    return fract((a.x+a.y)*a.z);
}
float field(vec2 p){
    vec2 i=floor(p), f=fract(p);
    f=f*f*(3.-2.*f);
    return mix(mix(hash(i),hash(i+vec2(1,0)),f.x),mix(hash(i+vec2(0,1)),hash(i+1.),f.x),f.y);
}
float segment_distance(vec2 p,vec2 a,vec2 b){
    vec2 v=b-a;
    return length(p-a-v*clamp(dot(p-a,v)/dot(v,v),0.,1.));
}
void vertex(){
    world_p=(MODEL_MATRIX*vec4(VERTEX,1)).xyz;
    object_p=VERTEX; n_world=normalize(MODEL_NORMAL_MATRIX*NORMAL); n_local=NORMAL;
}
void fragment(){
    vec3 n=normalize(n_world),l=abs(normalize(n_local));
    vec2 uv=l.y>.72?object_p.xz:(l.x>l.z?object_p.zy:object_p.xy);
    vec2 pos=world_p.xz;
    float broad=field(uv*.66)+.38*field(uv*2.9);
    float brush=field(vec2(uv.x*5.+uv.y*1.3,uv.y*17.)+broad);
    float grain=field(uv*76.);
    float detail=1.-smoothstep(.03,.19,max(fwidth(uv.x),fwidth(uv.y)));
    float split=clamp(.5+.58*dot(n,normalize(vec3(-.48,.81,.58))),0.,1.);
    vec3 col=pigment.rgb*mix(vec3(.52,.55,.65),vec3(1.10,1.06,1.),split);
    col*=.85+.19*broad+.07*(brush-.5)*detail;
    if(surface_kind==2){
        vec2 tile=object_p.xz*vec2(4.8,3.35);
        float jitter=field(tile*.18);
        tile+=vec2(.036*jitter,.07*jitter);
        float lip=abs(fract(tile.y)-.5)*2.;
        float bead=.5+.5*cos(tile.x*6.283);
        float cell=hash(floor(tile));
        col=mix(col,col*vec3(.78,.86,1.07),.62);
        col*=1.+detail*(.30*(cell-.5)+.21*bead-.44*smoothstep(.80,.99,lip));
        col+=vec3(.13,.12,.08)*detail*smoothstep(.78,.95,brush)*smoothstep(.55,.86,bead);
    }else if(surface_kind==1 || surface_kind==3 || surface_kind==4){
        bool stone=surface_kind==3;
        vec2 cell=uv/(stone?vec2(.84,.45):(surface_kind==1?vec2(.43,.19):vec2(.73,.49)));
        cell+=vec2((broad-.65)*.12,(field(uv*2.8)-.5)*.19);
        float row=floor(cell.y);
        cell.x=cell.x*(.91+.15*hash(vec2(row,9)))+hash(vec2(row,1))*2.5;
        vec2 mortar=abs(fract(cell)-.5)*2.;
        float edge=smoothstep(.87,.99,max(mortar.x,mortar.y));
        float tone=hash(floor(cell));
        col*=1.+detail*(tone-.5)*(stone?.52:.29);
        col=mix(col,col*vec3(.43,.44,.51),edge*detail*.78);
        col=mix(col,vec3(.81,.80,.65),detail*max(0.,.22-abs(fract(cell.y)-.92))*.7);
        if(stone){
            float wet=1.-smoothstep(-3.30,-1.94,world_p.y+.19*broad);
            col=mix(col,col*vec3(.39,.58,.56),wet*.9);
            col=mix(col,vec3(.46,.52,.34),wet*smoothstep(.64,.83,brush)*.39);
        }
    }else if(surface_kind==5){
        float along=grain_axis==0?object_p.x:(grain_axis==2?object_p.z:object_p.y);
        float across=grain_axis==0?(l.y>.7?object_p.z:object_p.y):(grain_axis==2?(l.x>.7?object_p.y:object_p.x):(l.x>.7?object_p.z:object_p.x));
        vec2 wood=vec2(across,along);
        float knot=exp(-length(vec2(sin(across*3.6+along*.16)*3.,sin(along*2.8+across)*1.2))*3.);
        float veins=field(vec2(across*23.+2.4*knot+.55*field(wood*2.),along*1.6));
        float thread=abs(sin(across*106.+veins*5.+knot*13.));
        col*=.85+.28*veins+.055*thread*detail-.084*knot;
        col=mix(col,vec3(.79,.61,.40),.20*smoothstep(.64,.87,veins)*detail);
    }else if(surface_kind==6){
        col=mix(col,vec3(.56,.73,.75),smoothstep(.4,.80,field(uv*vec2(1.3,2.7)))*.32);
    }
    if(surface_kind==8){
        vec2 stone_uv=vec2(world_p.x*.85+world_p.z*.53,world_p.y);
        float pits=field(stone_uv*vec2(19.,28.));
        float bleed=field(stone_uv*vec2(1.1,2.8))+.34*field(stone_uv*7.);
        float wet=1.-smoothstep(-3.20,-1.97,world_p.y+.92*(bleed-.69)+.11*pits);
        col=mix(col,col*vec3(.46,.58,.58),wet*.87);
        col=mix(col,vec3(.39,.45,.32),wet*.47*smoothstep(.57,.80,bleed));
        col*=.96+.09*bleed-.25*smoothstep(.79,.95,pits);
    }
    if(water>.5){
        float a=segment_distance(pos,vec2(-69,48),vec2(-39,31));
        float b=segment_distance(pos,vec2(-39,31),vec2(-18,17));
        float c=segment_distance(pos,vec2(-18,17),vec2(-8,2));
        float coast=min(min(a,b),min(c,length((pos-vec2(-3,28.4))*vec2(.91,1.2))-3.3));
        float swash=field(pos*.57);
        float shallow=1.-smoothstep(.2,7.9,coast+swash*1.9);
        float ribbons=field(vec2(pos.x*.26+pos.y*.12,pos.y*1.2))+field(pos*.75)*.30;
        col=mix(vec3(.13,.41,.65),vec3(.35,.64,.81),smoothstep(.28,.91,ribbons));
        col=mix(col,vec3(.44,.66,.65),shallow*.88);
        vec2 ripple=vec2(pos.x+.29*pos.y,pos.y-.26*pos.x);
        float local=field(pos*1.65);
        float wave=field(ripple*vec2(4.6,14.5)+vec2(1.2*local,2.*swash));
        float finewave=field(ripple*vec2(10.,29.)+local);
        float crest=smoothstep(.69,.86,.71*wave+.29*finewave)*smoothstep(.35,.72,local);
        float pocket=field(pos*3.3+swash);
        float surf=(1.-smoothstep(.0,1.0,abs(coast-.83-swash*.92)))*smoothstep(.64,.84,wave)*smoothstep(.43,.72,pocket);
        vec2 dockpos=pos-vec2(-46.,34.8);
		vec2 dock=vec2(dot(dockpos,vec2(.85717,-.51504)),dot(dockpos,vec2(.51504,.85717)));
		float shoal=(1.-smoothstep(4.,10.,dock.y))*(1.-smoothstep(9.,17.,abs(dock.x-3.)));
		float stones=field(dock*vec2(2.1,3.))+field(dock*6.)*.25;
		col=mix(col,mix(vec3(.31,.51,.50),vec3(.50,.65,.57),smoothstep(.48,.85,stones)),.47*shoal);
		float disturbance=max(1.-smoothstep(.9,3.4,abs(coast-.9)),1.-smoothstep(1.,5.,length((dock-vec2(8.55,6.65))*vec2(.48,1.))));
		float reef=segment_distance(pos,vec2(-23.,42.),vec2(15.,19.));
		float breakers=(1.-smoothstep(1.2,4.2,reef))*smoothstep(.37,.74,swash);
		crest*=max(.32,max(disturbance,breakers));
		col=mix(col,vec3(.68,.83,.82),breakers*(.22+.38*wave));
		float washstroke=smoothstep(.56,.83,wave)*smoothstep(.43,.72,local);
		col=mix(col,vec3(.32,.54,.69),washstroke*.42);
		col*=.93+.14*local;
        col=mix(col,vec3(.90,.94,.85),clamp(crest*(.69+.35*shallow)+surf*.71,0.,1.));
        // Tide shadows follow the landing basis and local, irregular wash.
        vec2 q=pos-vec2(-41.9,33.3);
        vec2 pier=vec2(.866*q.x-.5*q.y,.5*q.x+.866*q.y);
        float under=(1.-smoothstep(.8,1.7,abs(pier.x-3.12)))*(1.-smoothstep(2.45,3.6,abs(pier.y)));
        float pil=length(vec2(min(abs(pier.x-2.12),abs(pier.x-4.1)),min(min(abs(pier.y+2.8),abs(pier.y+.95)),min(abs(pier.y-1.),abs(pier.y-2.85)))));
        col=mix(col,vec3(.12,.31,.32),under*(.27+.19*swash)+(1.-smoothstep(.12,.48,pil))*.32);
        col=mix(col,vec3(.67,.82,.72),(.7*smoothstep(.62,.83,local))*(1.-smoothstep(.03,.13,abs(pil-.28))));
    }else{
        float dry=smoothstep(.73,.92,brush+.065*grain)*detail;
        col=mix(col,vec3(.98,.91,.75),.09*dry);
        col+=vec3((grain-.5)*.022*detail);
    }
    ROUGHNESS=1.;
    SPECULAR=0.;
    if(water>.5){
        EMISSION=col*.78;
        ALBEDO=col*.24;
    }else if(surface_kind==7){
        // Separate the distant cool washes from the stronger blue-green foothills.
        float far_wash=smoothstep(135.,210.,-world_p.z);
        float folds=field(world_p.xy*vec2(.16,.10)+vec2(world_p.y*.14,0.));
        col=mix(pigment.rgb*vec3(.75,.93,1.05),vec3(.74,.83,.92),far_wash*.51);
        col*=.85+.22*folds+.08*broad;
        EMISSION=col*.99;
        ALBEDO=col*.10;
    }else{
        ALBEDO=clamp(col*.88,vec3(0),vec3(1));
    }
}


void light(){
    float direct=max(dot(NORMAL,LIGHT),0.);
    DIFFUSE_LIGHT+=LIGHT_COLOR*ATTENUATION*(.18+.69*direct)/3.14159;
}
