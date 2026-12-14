"""Self-contained local STL inspection. Actual output triangles, no network or display driver dependency."""
from base64 import b64encode


def mesh_view(directory):
    # Only the binary STLs created and re-opened by this invocation are embedded.
    def encoded(name):
        return b64encode((directory/name).read_bytes()).decode("ascii")

    return """<div class="viewer"><div class="bar"><strong>已回读的 STL</strong>
<div class="buttons"><button data-model="part" aria-pressed="true">前窗试件</button>
<button data-model="tray" aria-pressed="false">共用下壳</button><button id="front">正视</button><button id="inside">内侧</button><button id="home">复位</button></div></div>
<canvas id="mesh" aria-label="实际输出网格，拖动旋转，方向键调整视角" tabindex="0"></canvas>
<div class="bar note"><span id="meshinfo"></span><span>拖动或用方向键旋转 · 滚轮缩放</span></div>
<div class="note" id="orientation" aria-label="视角指示"></div>
<noscript>模型预览需要本地脚本，仍可单独打开下方的 STL。</noscript>
</div>""" + "<script>const solids={part:'"+encoded("front-coupon.stl")+"',tray:'"+encoded("revised-tray.stl")+"'};\n"+RENDERER+"</script>"


RENDERER = r"""
(()=>{
const area=document.getElementById('mesh'),ctx=area.getContext('2d'),note=document.getElementById('meshinfo');
let data,mouse,scale,yaw,tilt,diameter,queued=false,active;
function load(kind) {
 const raw=Uint8Array.from(atob(solids[kind]),s=>s.charCodeAt(0)),v=new DataView(raw.buffer);
 const n=v.getUint32(80,true),lo=[Infinity,Infinity,Infinity],hi=[-Infinity,-Infinity,-Infinity];
 active=kind;data=[];
 for(let i=0;i<n;i++){
  let facet=[];
  for(let k=0;k<3;k++){
   let p=[0,1,2].map(j=>v.getFloat32(96+i*50+12*k+4*j,true));
   p.forEach((u,j)=>{lo[j]=Math.min(lo[j],u);hi[j]=Math.max(hi[j],u)});
   facet.push(p);
  }
  data.push(facet);
 }
 const size=hi.map((v,j)=>v-lo[j]);
 diameter=Math.max(1e-9,Math.hypot(...size));
 for (const facet of data) for(const p of facet) for(let j=0;j<3;j++)p[j]-=lo[j]+size[j]/2;
 note.textContent=size.map(v=>+v.toFixed(3)).join(' × ')+' mm　·　'+n+' 个三角面';
 document.querySelectorAll('[data-model]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.model===kind)));
 reset();
}
function look(a,b){mouse=null;yaw=a;tilt=b;request()}
function reset(){scale=1;if(active==='part')look(Math.PI-.38,.62);else look(-.42,.84)}
function request(){if(!queued){queued=true;requestAnimationFrame(()=>{queued=false;draw()})}}
function draw(){
 if(!area.clientWidth)return;
 const d=Math.min(1.65,devicePixelRatio||1,1250/area.clientWidth);
 const w=area.width=Math.max(2,Math.floor(area.clientWidth*d)),h=area.height=Math.max(2,Math.floor(area.clientHeight*d));
 const C=Math.cos(yaw),S=Math.sin(yaw),T=Math.sin(tilt),F=Math.cos(tilt);
 const side=C*F>.08?'前壁外侧':C*F<-.08?'前壁内侧':'沿壁面观察';
 const xdirection=C>.08?'向右':C<-.08?'向左':'近乎侧视';
 document.getElementById('orientation').textContent=side+'　·　+X 投影'+xdirection+'　·　缩放 '+Math.round(scale*100)+'%　·　量取窗边请以正视图为准';
 const tris=data.map(t=>t.map(([x,y,z])=>{
  const u=x*C-y*S,v=x*S+y*C,q=-v*T-z*F,depth=-v*F+z*T;
  return [u,q,depth];
 }));
 const f=.94*scale*Math.min(w,h)/diameter,img=ctx.createImageData(w,h),pix=img.data;
 const zbuf=new Float32Array(w*h).fill(-Infinity);
 for(let i=0;i<pix.length;i+=4){pix[i]=242;pix[i+1]=247;pix[i+2]=251;pix[i+3]=255}
 for(const tri of tris){
  const [[x,y,z],[u,v,q],[l,m,r]]=tri;
  const nx=(v-y)*(r-z)-(q-z)*(m-y),ny=(q-z)*(l-x)-(u-x)*(r-z),nz=(u-x)*(m-y)-(v-y)*(l-x);
  const n=Math.hypot(nx,ny,nz);
  if(nz>=-1e-9)continue;
  const shade=.32+.62*Math.max(0,(.33*nx+.65*ny-.68*nz)/n);
  const [[ax,ay],[bx,by],[cx,cy]]=tri.map(([x,y])=>[x*f+w/2,y*f+h/2]);
  const det=(by-cy)*(ax-cx)+(cx-bx)*(ay-cy);
  const ex=Math.min(w-1,Math.ceil(Math.max(ax,bx,cx))),ey=Math.min(h-1,Math.ceil(Math.max(ay,by,cy)));
  const sx=Math.max(0,Math.floor(Math.min(ax,bx,cx))),sy=Math.max(0,Math.floor(Math.min(ay,by,cy)));
  for(let j=sy;j<=ey;j++)for(let i=sx;i<=ex;i++){
   const a=((by-cy)*(i+.5-cx)+(cx-bx)*(j+.5-cy))/det;
   const b=((cy-ay)*(i+.5-cx)+(ax-cx)*(j+.5-cy))/det;
   if(a< -1e-7||b< -1e-7||a+b>1.0000001)continue;
   const o=j*w+i,k=a*z+b*q+(1-a-b)*r;
   if(k<=zbuf[o])continue;
   zbuf[o]=k;pix[o*4]=45+93*shade;pix[o*4+1]=81+111*shade;pix[o*4+2]=113+125*shade;
  }
 }
 ctx.putImageData(img,0,0);
}
document.querySelectorAll('[data-model]').forEach(b=>b.onclick=()=>load(b.dataset.model));
document.getElementById('home').onclick=reset;
document.getElementById('front').onclick=()=>look(0,0);
document.getElementById('inside').onclick=()=>look(Math.PI,.83);
area.onpointerdown=e=>{if(e.button!==0||mouse)return;mouse=[e.clientX,e.clientY,yaw,tilt,e.pointerId];area.setPointerCapture(e.pointerId)};
area.onpointermove=e=>{if(!mouse||e.pointerId!==mouse[4])return;
 const dx=e.clientX-mouse[0],dy=e.clientY-mouse[1];
 yaw=mouse[2]+(Math.abs(dx)<=3&&Math.abs(dy)>3?0:dx)*Math.PI/400;
 tilt=Math.max(-Math.PI/2,Math.min(Math.PI/2,mouse[3]+(Math.abs(dy)<=3&&Math.abs(dx)>3?0:dy)*Math.PI/400));
 request()};
area.onlostpointercapture=area.onpointercancel=area.onpointerup=()=>mouse=null;
area.onwheel=e=>{e.preventDefault();if(mouse)return;scale=Math.max(.4,Math.min(4,scale*Math.exp(-e.deltaY*.0015)));request()};
area.onkeydown=e=>{switch(e.key){case 'ArrowUp':tilt-=.12;break;case 'ArrowDown':tilt+=.12;break;case 'ArrowRight':yaw+=.12;break;case 'ArrowLeft':yaw-=.12;break;default:return}e.preventDefault();request()};
load('part');new ResizeObserver(request).observe(area);window.addEventListener('beforeprint',draw);
})();
"""
