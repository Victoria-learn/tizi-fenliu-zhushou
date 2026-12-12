#version 330
in vec2 uv;
out vec4 pixel;
uniform sampler2D seeds;
uniform float tilt, spin, roll;
uniform vec3 tint;

mat2 rot(float a) {return mat2(cos(a),sin(a),-sin(a),cos(a));}
float sq(float v) {return v*v;}
float noise2(vec2 p) {
    vec2 f=fract(p);
    return texture(seeds,(floor(p)+f*f*(3.-2.*f)+.5)/512.).r;
}
float fb(vec2 p) {
    float value=0., weight=.53;
    for(int i=0;i<5;i++) {
        value+=noise2(p)*weight;
        weight*=.48;
        p=mat2(1.725,-1.137,1.137,1.725)*p+7.11;
    }
    return value;
}
vec3 clouds(vec2 p) {
    float r=length(p);
    float a=atan(p.y,p.x)-6.35*pow(r,.53);
    float cloud=fb(p*5.5+45.15);
    float f=fb(p*13.4+1.36*cloud);
    float y=fb(p*48.+2.1*f);
    float w=fb(p*174.+2.8*y);
    float lane=sin(2.*a+.57*(cloud-.5)+.62*(f-.5)+.62*(y-.5));
    float d=abs(lane)*pow(max(.001,r),.64);
    float mist=exp(-sq(d*2.88));
    float arm=exp(-sq(d*6.9));
    float density=pow(1.77*(.17*cloud+.41*f+.28*y+.14*w),3.);
    vec3 sec=mix(tint,tint.bgr*.83,smoothstep(.38,.88,f)*.75);
    vec3 c=sec*(.83*mist+.14)*density;
    c+=mix(tint,vec3(1.),.62)*arm*.51*(.25+1.53*density);
    c*=1.-.84*smoothstep(.44,.67,y)*exp(-sq((d-.093)*12.));
    c+=mix(tint,vec3(1.,.79,.5),.5)*exp(-sq(r*3.4))*.52;
    return c*(1.-smoothstep(.82,1.17,r));
}
void main() {
    vec2 q=rot(-roll)*uv;
    vec3 eye=vec3(0.,0.,5.), ray=vec3(q,-5.);
    eye.yz=rot(-tilt)*eye.yz;
    ray.yz=rot(-tilt)*ray.yz;
    vec3 c=vec3(0.);
    if(ray.z<-.03) {
        vec3 hit=eye-ray*(eye.z/ray.z);
        if(length(hit.xy)<1.18) c=clouds(rot(-spin)*hit.xy)*.69;
    }
    float r=length(uv);
    vec3 core=mix(tint,vec3(1.,.87,.73),.55);
    c+=core*(.33*exp(-sq(length(q*vec2(.97,1.86))*3.2))+1.78*exp(-r*8.8));
    c+=vec3(1.,.93,.81)*exp(-sq(r*11.))*.89;
    c+=tint*(.21*exp(-abs(uv.y)*162.-abs(uv.x)*2.92)+.052*exp(-r*2.61));
    pixel=vec4(1.-exp(-c*1.29),1.);
}
