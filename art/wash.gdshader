shader_type spatial;
render_mode unshaded, cull_disabled;
uniform vec4 pigment : source_color = vec4(0.8,0.7,0.57,1.);
uniform float water = 0.0;
uniform int surface_kind = 0;
varying vec3 surface_pt;
varying vec3 face_normal;
float hash(vec2 p){
    return fract(sin(dot(mod(p,256.0),vec2(127.1,311.7)))*4375.5453);
}
float wash(vec2 p){
    vec2 i=floor(p), f=fract(p);
    f=f*f*(3.0-2.0*f);
    return mix(mix(hash(i),hash(i+vec2(1,0)),f.x),mix(hash(i+vec2(0,1)),hash(i+1.0),f.x),f.y);
}
void vertex(){
    surface_pt = (MODEL_MATRIX * vec4(VERTEX,1.0)).xyz;
    face_normal = normalize(MODEL_NORMAL_MATRIX*NORMAL);
}
void fragment(){
    vec3 n=normalize(face_normal);
    vec2 p=abs(n.y)>.75 ? surface_pt.xz : vec2(abs(n.x)>abs(n.z)?surface_pt.z:surface_pt.x,surface_pt.y);
    if(surface_kind==2) p=surface_pt.xz;
    float m=wash(p*0.73+7.0);
    float fine=wash(vec2(p.x*4.0+p.y*1.2,p.y*13.0));
    float paper=wash(p*48.0);
    float value=(m-.5)*.17+(fine-.5)*.095+(paper-.5)*.03;
    vec3 color=pigment.rgb*(0.75+0.25*clamp(dot(n,normalize(vec3(-.45,.9,.6))),0.,1.)+value);
    color=mix(color,vec3(.97,.92,.82),smoothstep(.57,.95,fine)*.075);
    if(surface_kind==7){
        color=pigment.rgb*(.97+.025*wash(surface_pt.xz*.11));
    }
    float local_detail=1.-smoothstep(.07,.24,max(fwidth(p.x),fwidth(p.y)));
    if(surface_kind==1 || surface_kind==3 || surface_kind==4){
        vec2 unit=surface_kind==1?vec2(.48,.19):(surface_kind==3?vec2(.86,.43):vec2(.72,.49));
        vec2 cell=p/unit + vec2(.014,.018)*(m+fine-.85);
        cell.x+=.5*mod(floor(cell.y),2.);
        vec2 line=abs(fract(cell+.5)-.5);
        float mortar=1.-smoothstep(.026,.081,min(line.x*1.5,line.y));
        float tint=hash(floor(cell));
        color*=1.+(tint-.5)*.17*local_detail;
        color=mix(color, surface_kind==1 ? vec3(.89,.75,.61) : pigment.rgb*.68,
                  mortar*(.40+.25*fine)*local_detail);
    }
    if(surface_kind==2){
        float rib=abs(fract(p.x*4.7+.06*m)-.5);
        float course=abs(fract(p.y*3.1)-.5);
        color*=1.+local_detail*(.17*smoothstep(.33,.46,rib)-.22*(1.-smoothstep(.02,.105,course)));
    }
    if(surface_kind==5){
        float grain=wash(vec2(p.x*15.+m,p.y*1.8));
        color*=1.+(grain-.5)*.33*local_detail;
    }
    if(surface_kind==6){
        float refl=smoothstep(.38,.76,wash(vec2(p.x*1.4+p.y*.8,p.y*.64)));
        color=mix(color,vec3(.67,.79,.79),.28*refl);
    }
    if(water>.5){
        float rip=wash(vec2(p.x*1.1+p.y*.3,p.y*8.0));
        float broken=smoothstep(.62,.80,rip)*smoothstep(.36,.76,wash(p*1.3));
        float bank=(1.-smoothstep(0.,4.8,abs(abs(p.x)-8.2)))*(1.-smoothstep(17.,32.,abs(p.y)));
        float near_view=1.-smoothstep(.07,.39,max(fwidth(p.x),fwidth(p.y)));
        color=mix(color,vec3(.16,.46,.56),.58);
        color=mix(color,vec3(.52,.76,.72),.60*bank);
        color=mix(color,vec3(.92,.94,.84),broken*(.22+.55*bank)*near_view);
    }
    ALBEDO=color;
}
