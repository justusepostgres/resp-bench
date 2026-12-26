// Three glass slabs, one per durability track, with a glass bar on them for every published run.
// Each pixel follows one ray through every box from top to bottom. The camera always looks from above, so that is
// also front to back. The canvas writes light with alpha: the title under it stays ordinary text.
const LAYERS = ['ephemeral', 'durable-async', 'durable-sync']
const MAXBOX = 27, BARS = 8

function makeStack(host, onPick) {
  const canvas = host.querySelector('canvas'), root = document.documentElement
  const gl = canvas.getContext('webgl2', { antialias: false, depth: false })
  if (!gl) return null
  const vs = `#version 300 es
void main(){ vec2 p=vec2(gl_VertexID&1,gl_VertexID>>1)*4.-1.; gl_Position=vec4(p,0.,1.); }`
  const fs = `#version 300 es
precision highp float;
uniform vec3 mid[${MAXBOX}], hs[${MAXBOX}]; uniform vec2 mat[${MAXBOX}]; // glow, kind (0 slab, 1 bar)
uniform int n; uniform vec3 eye; uniform mat3 cam; uniform vec2 centre; uniform float unit, dark;
out vec4 o;
vec3 srgb(vec3 c){ return mix(12.92*c,1.055*pow(max(c,0.),vec3(1./2.4))-.055,step(.0031308,c)); }
float softbox(vec2 p,vec2 c,vec2 h){ vec2 d=smoothstep(h+.08,h-.08,abs(p-c)); return d.x*d.y; }
float studio(vec3 r){ float l=.05+.12*max(r.y,0.); if(r.y>.03){ vec2 p=r.xz/r.y; l+=1.5*softbox(p,vec2(-.4,-1.3),vec2(1.5,.22))+.8*softbox(p,vec2(1.4,.6),vec2(.25,1.3)); } return l; }
void ray(vec2 px,out vec3 T,out vec3 S){
  vec3 rd=normalize(cam*vec3((px-centre)/unit,-9.)); T=vec3(1.); S=vec3(0.);
  for(int i=0;i<${MAXBOX};i++){ if(i>=n) break;
    vec3 q=eye-mid[i], k=1./rd, c=-q*k, h=abs(k)*hs[i], a=c-h, b=c+h;
    float t0=max(a.x,max(a.y,a.z)), t1=min(b.x,min(b.y,b.z)); if(t1<=t0) continue;
    float len=t1-t0, g=mat[i].x, bar=mat[i].y;
    vec3 p=q+rd*t0, nn=a.x>=t0?vec3(1,0,0):a.y>=t0?vec3(0,1,0):vec3(0,0,1), d=hs[i]-abs(p)+nn*9.;
    float side=1.-nn.y, edge=min(d.x,min(d.y,d.z)), rim=smoothstep(.022,.004,edge);
    vec3 e=hs[i]-abs(q+rd*t1); nn*=-sign(rd);
    // Slate at rest, indigo when its track is chosen. A bar holds more pigment than the slab that carries it.
    vec3 sig=mix(vec3(1.05,.86,.60),vec3(3.5,2.2,.62),g)*(1.+bar*2.6);
    float fr=.04+.96*pow(1.-max(dot(-rd,nn),0.),5.);
    vec3 glass=mix(mix(vec3(.20,.24,.34),vec3(.024,.072,.30),g),mix(vec3(.055,.075,.125),vec3(.075,.17,.66),g),dark);
    float body=1.-exp(-len*mix(1.1,2.4,dark)*(1.+bar));
    S+=T*(studio(reflect(rd,nn))*min(fr,.5)*mix(1.,.75,dark)+glass*body*mix(.42,.62+bar*.5,dark)*(1.+side*.7));
    S+=T*rim*mix(mix(vec3(.10,.12,.17),vec3(.07,.12,.28),g),mix(vec3(.10,.13,.2),vec3(.20,.34,.80),g),dark);
    T*=exp(-sig*(len+side*.10))*mix(vec3(1.),mix(vec3(.86,.88,.92),vec3(.55,.68,.95),g),rim*(1.-dark));
  }
}
void main(){
  vec3 T=vec3(0.),S=vec3(0.),t,s;
  for(int i=0;i<4;i++){ vec2 j=vec2(i&1,i>>1)*.5-.25; j=vec2(j.x*.9-j.y*.45,j.x*.45+j.y*.9); ray(gl_FragCoord.xy+j,t,s); T+=t*.25; S+=s*.25; }
  // Soft shade on the page by day, a faint glow by night.
  vec3 rd=normalize(cam*vec3((gl_FragCoord.xy-centre)/unit,-9.)); vec3 g=eye+rd*((-1.35-eye.y)/rd.y); vec2 q=abs(g.xz-vec2(.12,-.1))-vec2(1.0,.55);
  float sh=smoothstep(1.15,0.,length(max(q,0.))+min(max(q.x,q.y),0.)); sh*=sh*smoothstep(0.,.5*unit,gl_FragCoord.y);
  vec3 page=mix(vec3(.9301,.8879,.8388),vec3(.0033,.0044,.0080),dark);
  vec3 floor_=mix(page*exp(-sh*vec3(.42,.34,.18)),page+vec3(.004,.010,.040)*sh,dark);
  vec3 base=srgb(page), want=srgb(floor_*T), r=clamp(want/base,0.,1.); float al=1.-min(r.r,min(r.g,r.b));
  // Alpha also covers the light the glass adds; colour makes up the rest, so the page behind comes out exact.
  vec3 lit=srgb(floor_*T+S), add=lit-want; al=clamp(max(al,max(add.r,max(add.g,add.b))),0.,1.);
  vec3 c=max(lit-base*(1.-al),0.); c+=(fract(sin(dot(gl_FragCoord.xy,vec2(12.99,78.23)))*43758.5)-.5)/255.*step(.002,sh+al);
  o=vec4(min(c,vec3(max(al,max(c.r,max(c.g,c.b))))),clamp(max(al,max(c.r,max(c.g,c.b))),0.,1.));
}`
  const prog = gl.createProgram()
  for (const [t, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) { const s = gl.createShader(t); gl.shaderSource(s, src); gl.compileShader(s); gl.attachShader(prog, s) }
  gl.linkProgram(prog)
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) { console.warn(gl.getProgramInfoLog(prog)); return null }
  gl.useProgram(prog); gl.bindVertexArray(gl.createVertexArray())
  const U = Object.fromEntries(['mid', 'hs', 'mat', 'n', 'eye', 'cam', 'centre', 'unit', 'dark'].map(k => [k, gl.getUniformLocation(prog, k)]))

  const HX = 1.3, HZ = .8, THICK = [.025, .065, .125], tags = [...host.querySelectorAll('.tag')], still = matchMedia('(prefers-reduced-motion: reduce)')
  let yaw = -.52, pitch = .47, active = 1, runs = [[], [], []], glow = [0, 1, 0], grown = [1, 1, 1], W = 0, H = 0, unit = 1, dpr = 1, queued = false, boxes = [], last = 0
  const mid = new Float32Array(MAXBOX * 3), hs = new Float32Array(MAXBOX * 3), mat = new Float32Array(MAXBOX * 2)
  let cam, eye
  const shift = () => Math.min(125, W / dpr * .32) * dpr // the names stand to the right of the slabs
  const look = () => {
    const cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch)
    const right = [cy, 0, -sy], back = [sy * cp, sp, cy * cp], up = [-sy * sp, cp, -cy * sp]
    cam = [...right, ...up, ...back]; eye = back.map(v => v * 9)
  }
  // Where a point of the scene lands on the page, in CSS pixels.
  const place = (x, y, z) => {
    const d = [x - eye[0], y - eye[1], z - eye[2]], dot = i => d[0] * cam[i] + d[1] * cam[i + 1] + d[2] * cam[i + 2], k = -9 / dot(6) * unit / dpr
    return [(W - shift()) / dpr / 2 + dot(0) * k, H / dpr / 2 - dot(3) * k]
  }
  function build() {
    boxes = []
    const add = (l, m, h, bar) => boxes.push({ l, m, h, bar })
    LAYERS.forEach((_, l) => {
      const y = [.86, .02, -.84][l], out = glow[l] * .3, top = y + THICK[l], list = runs[l].slice(0, BARS), max = Math.max(...list, 1), pitchZ = Math.min(.5, 1.4 / list.length)
      list.forEach((v, i) => { const len = (HX - .1) * v / max * grown[l], hh = .05 + .05 * glow[l]; add(l, [-HX + .1 + len, top + .012 + hh, HZ - .1 - pitchZ * (i + .5) + out - (1.4 - pitchZ * list.length) / 2], [Math.max(len, .01), hh, pitchZ * .32], 1) })
      add(l, [0, y, out], [HX, THICK[l], HZ], 0)
    })
    boxes.forEach((b, i) => { mid.set(b.m, i * 3); hs.set(b.h, i * 3); mat.set([glow[b.l], b.bar], i * 2) })
  }
  function draw() {
    if (!W || !H) return
    look(); build()
    gl.viewport(0, 0, W, H)
    gl.uniform3fv(U.mid, mid); gl.uniform3fv(U.hs, hs); gl.uniform2fv(U.mat, mat); gl.uniform1i(U.n, boxes.length)
    gl.uniform3fv(U.eye, eye); gl.uniformMatrix3fv(U.cam, false, cam); gl.uniform2f(U.centre, (W - shift()) / 2, H / 2); gl.uniform1f(U.unit, unit); gl.uniform1f(U.dark, root.dataset.theme === 'dark' ? 1 : 0)
    gl.drawArrays(gl.TRIANGLES, 0, 3)
    // Each name hangs at its slab's rightmost corner.
    tags.forEach((el, l) => {
      const b = boxes.find(b => b.l === l && !b.bar), best = [[1, 1], [1, -1], [-1, 1], [-1, -1]].map(([x, z]) => place(x * HX, b.m[1], b.m[2] + z * HZ)).reduce((a, c) => c[0] > a[0] ? c : a)
      el.style.transform = `translate(${Math.min(best[0] + 10, W / dpr - el.offsetWidth - 8).toFixed(1)}px,${(best[1] - 8).toFixed(1)}px)`
    })
  }
  const ask = () => { if (!queued) { queued = true; requestAnimationFrame(tick) } }
  function tick(now) {
    queued = false
    const dt = Math.min(.05, (now - last) / 1000), f = still.matches ? 1 : 1 - Math.exp(-dt * 9); last = now
    let moving = false
    LAYERS.forEach((_, l) => {
      const to = l === active ? 1 : 0
      glow[l] += (to - glow[l]) * f; grown[l] += (1 - grown[l]) * f
      if (Math.abs(to - glow[l]) < .003) glow[l] = to; else moving = true
      if (1 - grown[l] < .003) grown[l] = 1; else moving = true
    })
    draw(); if (moving) ask()
  }
  function resize() {
    const r = host.getBoundingClientRect(); dpr = Math.min(devicePixelRatio || 1, 2)
    const w = Math.round(r.width * dpr), h = Math.round(r.height * dpr); if (w === W && h === H) return
    W = canvas.width = w; H = canvas.height = h
    // Room for the names at the side; any turn of the slabs stays inside.
    unit = Math.min((w - shift()) / 3.3, h / 3.6); draw()
  }
  // Drag turns, a tap chooses the slab under it.
  let grab = null
  canvas.addEventListener('pointerdown', e => { grab = { x: e.clientX, y: e.clientY, yaw, pitch, far: 0 }; canvas.setPointerCapture(e.pointerId) })
  canvas.addEventListener('pointermove', e => {
    if (!grab) return
    const dx = e.clientX - grab.x, dy = e.clientY - grab.y; grab.far = Math.max(grab.far, Math.hypot(dx, dy))
    yaw = grab.yaw - dx * .008; pitch = Math.min(.95, Math.max(.2, grab.pitch + dy * .005)); ask()
  })
  canvas.addEventListener('pointerup', e => {
    if (grab && grab.far < 6) { const l = under(e); if (l >= 0) onPick(LAYERS[l]) }
    grab = null
  })
  canvas.addEventListener('pointercancel', () => { grab = null })
  function under(e) {
    const r = canvas.getBoundingClientRect(), v = [((e.clientX - r.left) * dpr - (W - shift()) / 2) / unit, (r.height / 2 - e.clientY + r.top) * dpr / unit, -9]
    const rd = [0, 1, 2].map(i => cam[i] * v[0] + cam[i + 3] * v[1] + cam[i + 6] * v[2])
    for (const b of boxes) {
      let t0 = -1e9, t1 = 1e9
      for (let i = 0; i < 3; i++) { const a = (b.m[i] - b.h[i] - eye[i]) / rd[i], c = (b.m[i] + b.h[i] - eye[i]) / rd[i]; t0 = Math.max(t0, Math.min(a, c)); t1 = Math.min(t1, Math.max(a, c)) }
      if (t1 > t0) return b.l
    }
    return -1
  }
  new ResizeObserver(resize).observe(host)
  addEventListener('themechange', ask)
  canvas.addEventListener('webglcontextlost', () => root.classList.add('flat'))
  return {
    // values: median ops/s of the runs to show on each slab, fastest first
    set(track, values, first) {
      const l = LAYERS.indexOf(track)
      if (!first && (l !== active || String(values[l]) !== String(runs[l]))) grown[l] = still.matches ? 1 : .15
      active = l; runs = values
      if (first) { glow = LAYERS.map((_, i) => i === l ? 1 : 0); grown = [1, 1, 1]; resize() } else { last = performance.now(); ask() }
    },
  }
}
