"""WebGL rendering only. Geometry decisions come from curve_fit, never the canvas."""
DRAW=r"""
'use strict';
const $=id=>document.getElementById(id), doc=JSON.parse($('data').textContent);
const points=new Float32Array(Uint8Array.from(atob(vertices),v=>v.charCodeAt(0)).buffer);
const low=doc.bounds_mm.min, hi=doc.bounds_mm.max, mid=low.map((x,k)=>(x+hi[k])/2), dims=low.map((x,k)=>hi[k]-x);
const span=Math.hypot(...dims),canvas=$('ink'),ctx=canvas.getContext('2d');
const defaultYaw=dims[1]>dims[0]*1.2?-.90:-.37;
let selected, mode='cut', k=1, zoom=1, yaw=defaultYaw,pitch=.43, origin=mid, W,H,scale, drag;
const states=['hit','inside','unknown','tight','touch','outside','clear'];
const rows=doc.rows.slice().sort((a,b)=>states.indexOf(a.state)-states.indexOf(b.state)||a.margin_mm-b.margin_mm);
const fmt=(x,n=2)=>x==null?'—':(+x).toFixed(n),label=r=>(r.board?r.board+' 版 · ':'')+r.ref;
const hit=()=>selected.witness_mm||selected.box.slice(0,3).map((x,i)=>(x+selected.box[i+3])/2);
let gl=null,program;
function makeGL(){
 const g=$('gl').getContext('webgl',{antialias:true,preserveDrawingBuffer:true,alpha:true});
 if(!g)return null;
 const vs='attribute vec3 v; attribute vec3 n;uniform vec3 origin;uniform mat3 orient;uniform vec3 scale;varying vec3 normal;varying vec3 world;void main(){world=v;normal=orient*n;gl_Position=vec4((orient*(v-origin))*scale,1.0);}';
 const fs='precision highp float;varying vec3 normal;varying vec3 world;uniform vec4 clip;void main(){if(dot(clip.xyz,world)<clip.w) discard;vec3 n=normal;if(n.z>0.)n=-n;float l=.60+.34*dot(n,normalize(vec3(-.45,.79,-.58)))+.1*abs(n.x);gl_FragColor=vec4(vec3(.56,.73,.8)*(.28+.84*l),1.0);}';
 program=g.createProgram();
 for(const [kind,src] of [[g.VERTEX_SHADER,vs],[g.FRAGMENT_SHADER,fs]]){
  const shader=g.createShader(kind);g.shaderSource(shader,src);g.compileShader(shader);
  if(!g.getShaderParameter(shader,g.COMPILE_STATUS))return null;g.attachShader(program,shader)
 }
 g.linkProgram(program);if(!g.getProgramParameter(program,g.LINK_STATUS))return null;
 g.useProgram(program);g.bindBuffer(g.ARRAY_BUFFER,g.createBuffer());
 const attr=new Float32Array(points.length*2);
 for(let i=0;i<points.length;i+=9){
  const a=points[i+3]-points[i],b=points[i+4]-points[i+1],c=points[i+5]-points[i+2],
        d=points[i+6]-points[i],e=points[i+7]-points[i+1],f=points[i+8]-points[i+2];
  let nx=b*f-c*e,ny=c*d-a*f,nz=a*e-b*d,q=Math.hypot(nx,ny,nz)||1;
  for(let j=i;j<i+9;j+=3){
   attr[2*j]=points[j];attr[2*j+1]=points[j+1];attr[2*j+2]=points[j+2];
   attr[2*j+3]=nx/q;attr[2*j+4]=ny/q;attr[2*j+5]=nz/q
  }
 }
 g.bufferData(g.ARRAY_BUFFER,attr,g.STATIC_DRAW);
 for(const [n,off] of [['v',0],['n',12]]){const id=g.getAttribLocation(program,n);g.enableVertexAttribArray(id);g.vertexAttribPointer(id,3,g.FLOAT,false,24,off)}
 g.enable(g.DEPTH_TEST);g.clearColor(0,0,0,0);return g
}
function plane(){return [[1,2],[0,2],[0,1]][k]}
function screen(p){
 const t=p.map((v,i)=>v-origin[i]);
 if(mode==='line'){const [a,b]=plane();return [W/2+scale*t[a],H/2-scale*t[b]]}
 const [x,y,z]=t,d=-Math.sin(yaw)*x+Math.cos(yaw)*y;
 return [W/2+scale*(Math.cos(yaw)*x+Math.sin(yaw)*y),H/2-scale*(Math.sin(pitch)*d+Math.cos(pitch)*z)]
}
function paintGL(q){
 const g=gl,loc=x=>g.getUniformLocation(program,x),c=Math.cos(yaw),s=Math.sin(yaw),p=Math.cos(pitch),b=Math.sin(pitch);
 g.viewport(0,0,g.canvas.width,g.canvas.height);g.clear(g.COLOR_BUFFER_BIT|g.DEPTH_BUFFER_BIT);
 g.uniform3fv(loc('origin'),origin);g.uniformMatrix3fv(loc('orient'),false,[c,-s*b,-s*p,s,c*b,c*p,0,p,-b]);
 g.uniform3f(loc('scale'),2*scale/W,2*scale/H,.65/span);
 const clip=[0,0,0,-1];
 if(mode==='cut'){clip[k]=[ -1,1,-1 ][k];clip[3]=q[k]*clip[k]}
 g.uniform4fv(loc('clip'),clip);g.drawArrays(g.TRIANGLES,0,points.length/3)
}
function slice(q){
 let segments=0;
 ctx.strokeStyle='#1d536a';ctx.lineWidth=1.9;ctx.beginPath();
 for(let i=0;i<points.length;i+=9){
  let a=i+6,u;
  for(let j=i;j<i+9;j+=3){
   const A=points[a+k]-q[k],B=points[j+k]-q[k];
   if((A>0)!==(B>0)){
    const dt=A/(A-B),v=screen([0,1,2].map(m=>points[a+m]+dt*(points[j+m]-points[a+m])));
    if(u){ctx.moveTo(...u);ctx.lineTo(...v);segments++}else u=v
   }a=j
  }
 }ctx.stroke();
 if(!segments){ctx.fillStyle='#536d7d';ctx.fillText('此平面没有可显示的壳体截线',14,H-18)}
}
function outlineBoard(r,q,focus){
 const b=r.box,p=r.outline_mm,z=b[2],Z=b[5],inPlane=q[k]>=b[k]-.00001&&q[k]<=b[k+3]+.00001;
 const face=(h,fill)=>{
   ctx.beginPath();p.forEach(([x,y],i)=>{const t=screen([x,y,h]);if(i)ctx.lineTo(...t);else ctx.moveTo(...t)});
   ctx.closePath();if(fill)ctx.fill();ctx.stroke()
 };
 if(mode!=='line'){
   face(z,false);face(Z,focus);ctx.beginPath();
   for(const [x,y] of p){ctx.moveTo(...screen([x,y,z]));ctx.lineTo(...screen([x,y,Z]))}ctx.stroke();return
 }
 if(!focus&&!inPlane)return;
 if(k===2){face(z,inPlane);return}
 const cut=q[k],u=1-k,hits=[],spans=[];
 for(let i=0;i<p.length;i++){
   const a=p[i],c=p[(i+1)%p.length];
   if(a[k]===cut&&c[k]===cut)spans.push([Math.min(a[u],c[u]),Math.max(a[u],c[u])]);
   if((a[k]>cut)!==(c[k]>cut))hits.push(a[u]+(cut-a[k])*(c[u]-a[u])/(c[k]-a[k]))
 }
 hits.sort((a,b)=>a-b);for(let i=1;i<hits.length;i+=2)spans.push([hits[i-1],hits[i]]);
 const merged=[];
 for(const [a,c] of spans.sort((a,b)=>a[0]-b[0])){
   const last=merged[merged.length-1];if(last&&last[1]>=a-1e-8)last[1]=Math.max(last[1],c);else merged.push([a,c])
 }
 for(const [a,c] of merged){
   const l=screen(k===1?[a,cut,z]:[cut,a,z]),h=screen(k===1?[c,cut,Z]:[cut,c,Z]);
   ctx.fillRect(...l,h[0]-l[0],h[1]-l[1]);ctx.strokeRect(...l,h[0]-l[0],h[1]-l[1])
 }
}
function outlineBox(r,q,focus){
 const col=({clear:'#008375',hit:'#da3842',inside:'#da3842'})[r.state]||'#ce7b0d';
 const box=r.box;ctx.strokeStyle=focus?col:'#55738f';ctx.fillStyle=focus?col+'32':'#50709012';ctx.lineWidth=focus?2.25:1;
 if(r.outline_mm)return outlineBoard(r,q,focus);
 if(mode==='line'){
  if(!focus&&(box[k]>q[k]||box[k+3]<q[k]))return;
  const a=screen(box.slice(0,3)),b=screen(box.slice(3)),w=b[0]-a[0],h=b[1]-a[1];
  if(box[k]<=q[k]+.00001&&box[k+3]>=q[k]-.00001)ctx.fillRect(...a,w,h);
  ctx.strokeRect(...a,w,h);
  if(focus&&doc.required_mm){let g=doc.required_mm*scale;ctx.setLineDash([4,3]);ctx.strokeRect(a[0]-g,a[1]+g,w+2*g,h-2*g);ctx.setLineDash([])}
  return
 }
 const v=Array.from({length:8},(_,n)=>screen([0,1,2].map(j=>box[j+(n&(1<<j)?3:0)])));
 if(focus)for(const face of [[4,5,7,6],[0,1,5,4],[1,3,7,5]]){ctx.beginPath();face.forEach((i,j)=>j?ctx.lineTo(...v[i]):ctx.moveTo(...v[i]));ctx.closePath();ctx.fill()}
 ctx.beginPath();for(let i=0;i<8;i++)for(let j of [1,2,4])if(!(i&j)){ctx.moveTo(...v[i]);ctx.lineTo(...v[i+j])}
 ctx.stroke()
}
function draw(){
 if(!selected)return;
 const stage=$('stage'),dpr=Math.min(window.devicePixelRatio||1,2.5);W=stage.clientWidth;H=stage.clientHeight;
 for(const c of [canvas,$('gl')]){
  if(c.width!==Math.round(W*dpr))c.width=Math.round(W*dpr);
  if(c.height!==Math.round(H*dpr))c.height=Math.round(H*dpr)
 }
 ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,W,H);
 const [u,v]=plane(),height=Math.max(span/1.46, (dims[2]*.91+.42*Math.hypot(dims[0],dims[1]))/.86);
 scale=zoom*(mode==='line'?Math.min(.87*W/dims[u],.77*H/dims[v]):Math.min(.96*W/span,H/height));
 const q=hit();$('gl').style.display=mode==='line'?'none':'block';
 if(mode==='line')slice(q);else paintGL(q);
 if(mode!=='solid'){
  for(const r of rows)if(r!==selected&&(!r.board||r.board===(selected.board||'A')))outlineBox(r,q,false);
  outlineBox(selected,q,true);
  if(selected.witness_mm){
   let [x,y]=screen(q);ctx.beginPath();ctx.arc(x,y,7.5,0,Math.PI*2);
   ctx.strokeStyle='#fff';ctx.lineWidth=3;ctx.stroke();ctx.fillStyle=selected.state==='clear'?'#00786f':selected.state==='hit'||selected.state==='inside'?'#c62e40':'#ac6200';ctx.fill();
   ctx.beginPath();ctx.arc(x,y,2.5,0,Math.PI*2);ctx.fillStyle='white';ctx.fill()
  }
 }
 $('chip').textContent=(mode==='solid'?'整壳外观':('XYZ'[k]+' = '+fmt(q[k],3)+' mm　·　'+label(selected)))+'　'+fmt(zoom,1)+'×';
 $('legend').textContent=mode==='line'?'剖线示意 · 虚线为预留范围 · 滚轮缩放':mode==='solid'?'左键旋转 · 滚轮缩放':'包络叠加 · 左键旋转 · 滚轮缩放';
}
"""
