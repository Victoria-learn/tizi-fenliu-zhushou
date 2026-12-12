"""Render three perspective star fields into a shared surface for the Qt compositor."""
from pathlib import Path
from random import Random
import math

from PySide6.QtGui import QImage
import moderngl as gl

ART = Path(__file__).parent / "art"
TINTS = [(0.18, .7, 1.), (1., .49, .16), (.64, .32, 1.)]
TILTS = (.79, 1.04, .87)
ROLLS = (-.39, .21, -.51)
PHASES = (1.4, .23, 2.82)
DISTANCE = 5.0

VERTEX = """
#version 330
uniform sampler2D seeds;
uniform float t, tilt, spin, roll, resolution;
uniform vec3 tint;
uniform int lane;
out vec3 light;
mat2 rot(float a){return mat2(cos(a),sin(a),-sin(a),cos(a));}
vec4 rand4(int i) {return texelFetch(seeds,ivec2(i%512,(i/512)%512),0);}
void main() {
    int i=gl_VertexID+lane*41000;
    vec4 a=rand4(i), b=rand4(i*7+5), c=rand4(i*13+151);
    float r=.018+pow(a.x,1.23)*1.13;
    float dispersion=(a.y+b.y+c.y-1.5);
    float theta=spin+6.35*pow(r,.53)+3.14159*float(i%2)+dispersion*(.36+.24/(.16+r));
    if(a.w<.26) theta=spin+a.z*6.283;
    float h=(b.z+c.z+b.w-1.5)*(.052+.17*exp(-r*4.));
    vec3 pos=vec3(r*cos(theta),r*sin(theta),h);
    pos.yz=rot(tilt)*pos.yz;
    pos.xy=rot(roll)*pos.xy;
    float projection=5./(5.-pos.z);
    gl_Position=vec4(pos.xy*projection/1.53,-pos.z*.43,1.);
    float bright=pow(c.x,22.);
    float intensity=(.048+.82*bright)*(.84+.16*sin(1.21*t+b.x*25.));
    vec3 hue=mix(tint,vec3(1.,.88,.67),.86*exp(-r*3.7));
    hue=mix(hue,vec3(1.,.95,.87),pow(c.w,5.));
    light=hue*intensity*(1.-smoothstep(.88,1.15,r));
    gl_PointSize=max(1.5,(1.68+bright*4.6)*projection*resolution/410.);
}
"""
POINT = """
#version 330
in vec3 light;
out vec4 pixel;
void main() {
    vec2 p=gl_PointCoord*2.-1.;
    float d=dot(p,p);
    pixel=vec4(light*(exp(-d*11.)+.088*exp(-d*2.6)),1.);
}
"""
QUAD = """
#version 330
out vec2 uv;
void main() {
    vec2 p=vec2(gl_VertexID==1?2.:0.,gl_VertexID==2?2.:0.);
    uv=(2.*p-1.)*1.53;
    gl_Position=vec4(2.*p-1.,0.,1.);
}
"""


class Galaxies:
    def __init__(self):
        self.context = ctx = gl.create_standalone_context(require=330)
        self.seeds = ctx.texture((512, 512), 4, Random(127).randbytes(512*512*4))
        self.seeds.use(0)
        self.dust = ctx.program(vertex_shader=QUAD, fragment_shader=(ART/"galaxy.frag").read_text())
        self.stars = ctx.program(vertex_shader=VERTEX, fragment_shader=POINT)
        self.quad = ctx.vertex_array(self.dust, [])
        self.points = ctx.vertex_array(self.stars, [])
        ctx.enable(gl.PROGRAM_POINT_SIZE)
        ctx.blend_func = gl.ONE, gl.ONE
        self.frame = None

    def render(self, size, t, pitch, yaw):
        ctx = self.context
        if not self.frame or self.frame.height != size:
            if self.frame:
                self.frame.release()
            self.frame = ctx.simple_framebuffer((3*size, size), components=4, dtype="f1")
        self.frame.use()
        self.frame.clear()
        for lane, tint in enumerate(TINTS):
            ctx.viewport = (size * lane, 0, size, size)
            for shader in (self.dust, self.stars):
                shader["tilt"] = TILTS[lane] + pitch
                shader["spin"] = PHASES[lane] + yaw + t * (.068 + lane*.012)
                shader["roll"] = ROLLS[lane] + .26*yaw
                shader["tint"] = tint
            ctx.disable(gl.BLEND)
            self.quad.render(vertices=3)
            self.stars["resolution"] = float(size)
            self.stars["lane"] = lane
            self.stars["t"] = t
            ctx.enable(gl.BLEND)
            self.points.render(mode=gl.POINTS, vertices=17600)
        raw = self.frame.read(components=4)
        return QImage(raw, 3*size, size, QImage.Format.Format_RGBX8888).copy()


def project(angle, radius, lane, pitch, yaw):
    """Map a point on an inclined orbit to screen space and return its apparent scale."""
    tilt = TILTS[lane]*.54 + pitch*.71
    roll = ROLLS[lane] + yaw*.26
    x = math.cos(angle)*radius
    y = math.sin(angle)*radius
    scale = DISTANCE / (DISTANCE - y*math.sin(tilt))
    y *= math.cos(tilt)
    return ((x*math.cos(roll)-y*math.sin(roll))*scale,
            (y*math.cos(roll)+x*math.sin(roll))*scale, scale)
