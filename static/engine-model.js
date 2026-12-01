// Procedural geometry built only for the login illustration.
export function createEngine(canvas, weak) {
const ctx=canvas.getContext('2d');
let rpm=0,state='off',staticFrame=false;
// Coordinate system: X follows the crankshaft, Y is up, Z points out of the cutaway.
const TAU=2*Math.PI, throwRadius=11, rodLength=30, camHeight=66;
const cylinders=[-32,0,32].map((x,i)=>({x,stage:2+i,firing:i*TAU*2/3}));
const steel=[167,173,162], machined=[206,202,180], iron=[63,65,57], oil=[50,45,35];
const green=[43,86,70], darkGreen=[35,65,53], brass=[181,143,77], copper=[135,88,62];
const rubber=[47,45,41], red=[133,55,45], ceramic=[228,218,187];
const meshes=[],vertices=[],objects=[];
function body(pose){
 const i=meshes.length; meshes.push([]); vertices.push([]); objects.push(pose); return i;
}
const frame=body(null);
const delta=(a,b)=>a.map((v,i)=>v-b[i]);
const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
const norm=a=>{const l=Math.hypot(...a)||1;return a.map(v=>v/l)};
function vertex(obj,p){return vertices[obj].push(p)-1}
function face(obj,ids,color){
 const [a,b,c]=ids.map(i=>vertices[obj][i]);
 const normal=norm(cross(delta(b,a),delta(c,a)));
 meshes[obj].push({points:ids,normal,color});
}
// Loft circular or polygonal sections around any axis. The terminal profiles close the ends.
function lathe(obj,start,axis,profile,color,n=24){
 if(weak)return;
 const w=norm(axis),u=norm(cross(Math.abs(w[1])>.9?[1,0,0]:[0,1,0],w)),v=cross(w,u);
 let previous;
 for(const [h,r] of profile){
  const loop=Array.from({length:n},(_,j)=>{
   const a=j*TAU/n,rad=typeof r==='function'?r(a):r;
   return vertex(obj,start.map((x,k)=>x+w[k]*h+rad*(u[k]*Math.cos(a)+v[k]*Math.sin(a))));
  });
  if(previous)for(let j=0;j<n;j++){const k=(j+1)%n;face(obj,[previous[j],previous[k],loop[k],loop[j]],color)}
  previous=loop;
 }
}
const X=[1,0,0],Y=[0,1,0],Z=[0,0,1];
function shaft(o,start,axis,length,r,color,n=24){
 const bevel=Math.min(.42,r*.18,length*.2);
 lathe(o,start,axis,[[0,.001],[0,r-bevel],[bevel,r],[length-bevel,r],[length,r-bevel],[length,.001]],color,n);
}
// Rounded rectangles with a sloping cast parting line and a machined lip.
function casting(o,x,y,z,w,h,d,c,bev=1){
 if(weak)return;
 const radius=Math.min(3,w*.15,d*.18),levels=[[0,bev],[bev,0],[h-bev,0],[h,bev]];
 let prev;
 for(const [dy,inset] of levels){
  const loop=[];
  for(let k=0;k<4;k++)for(let j=0;j<4;j++){
   const a=k*Math.PI/2+j*Math.PI/6,corner=(k+.5)*Math.PI/2;
   loop.push(vertex(o,[x+Math.sign(Math.cos(corner))*(w/2-radius-inset)+radius*Math.cos(a),
    y+dy,z+Math.sign(Math.sin(corner))*(d/2-radius-inset)+radius*Math.sin(a)]));
  }
  if(prev)for(let j=0;j<16;j++)face(o,[prev[j],loop[j],loop[(j+1)%16],prev[(j+1)%16]],c);
  if(dy===0||dy===h){
   const center=vertex(o,[x,y+dy,z]);
   for(let j=0;j<16;j++){
    const k=(j+1)%16;face(o,dy===0?[center,loop[j],loop[k],center]:[center,loop[k],loop[j],center],c);
   }
  }
  prev=loop;
 }
}
function pipe(o,points,r,c,n=10){
 if(weak)return;
 // Parallel section rings prevent visible seams at bends in small pipes and plug leads.
 let prev;
 points.forEach((p,i)=>{
  const t=norm(delta(points[Math.min(i+1,points.length-1)],points[Math.max(i-1,0)]));
  const ref=Math.abs(t[2])>.94?Y:Z,u=norm(cross(t,ref)),v=cross(t,u);
  const loop=Array.from({length:n},(_,j)=>vertex(o,p.map((a,k)=>a+r*(u[k]*Math.cos(j*TAU/n)+v[k]*Math.sin(j*TAU/n)))));
  if(prev)for(let j=0;j<n;j++)face(o,[prev[j],prev[(j+1)%n],loop[(j+1)%n],loop[j]],c);
  prev=loop;
 });
}
function bolt(x,y,z,r=1.4){
 shaft(frame,[x,y,z],Y,.5,r*1.35,steel,12);shaft(frame,[x,y+.45,z],Y,1.2,r,machined,6);
}
function pose(x,y,z,a=0){return [x,y,z,a]}
let crankAngle=.65;
const crank=body(()=>pose(0,0,0,crankAngle));
const cam=body(()=>pose(0,camHeight,0,crankAngle/2));
const starter=body(()=>pose(-60+(state==='starter'?0:7.5),-8,32,state==='starter'?-crankAngle*8:0));
// Project stages 1 and 5 correspond to the starter and flywheel.
// Lower crankcase, oil pan, cork gasket and isolated rubber mounts.
casting(frame,0,-25,0,89,9,30,darkGreen,2);
casting(frame,0,-17,0,100,3,37,green,.8);
casting(frame,0,-14.1,0,99,.8,36,oil,.15);
casting(frame,0,-13.3,0,99,3,37,green,.6);
for(const x of [-37,37])for(const z of [-15,15]){
 casting(frame,x,-28,z,14,4,10,iron,.6);shaft(frame,[x,-25,z],Y,4,4,rubber);
}
for(let x=-42;x<=42;x+=12){bolt(x,-10.3,16);casting(frame,x,-23,14.5,2.4,7,2.6,green,.5)}
shaft(frame,[35,-23,13],Z,2,2.3,brass,6);
// Cast sump bowl tapers between the wide flange and the drain well.
casting(frame,-2,-27,1,78,7,27,darkGreen,2.6);
for(let x=-36;x<=36;x+=8)casting(frame,x,-25.5,14.2,1.65,8,2.7,darkGreen,.5);
for(const x of [-40,40]){
 casting(frame,x,-15,13,12,5,14,darkGreen,1.2);
 bolt(x,-10.2,18);
}
// Rear wall and front webs leave the machined section open to the viewer.
casting(frame,0,-11,-11,98,58,13,green,1.8);
for(const x of [-48,-16,16,48]){
 casting(frame,x,-11,2,4.6,58,28,green,.8);
 casting(frame,x,-9,15.3,3.2,54,1.3,machined,.35);
 shaft(frame,[x-2.7,0,0],X,5.4,6.5,iron);
}
// The section plane passes through the near half of the casting. Profiled windows
// retain the full head rail, tapered webs, bearing saddles and front sump flange.
function webSection(x,halfWidth,profile){
 const rings=profile.map(([y,extra])=>{
  const w=halfWidth+extra;
  return [[-w,-5],[w,-5],[w,14],[w-.6,15],[-w+.6,15],[-w,14]].map(([dx,z])=>vertex(frame,[x+dx,y,z]));
 });
 for(let j=1;j<rings.length;j++)for(let k=0;k<6;k++){
  const n=(k+1)%6;
  face(frame,[rings[j-1][k],rings[j][k],rings[j][n],rings[j-1][n]],k===3?machined:green);
 }
}
for(const x of [-16,16])webSection(x,1.3,[[-10,4],[-7,2],[2,.6],[29,.4],[39,1],[43,3],[46,5]]);
for(const x of [-47,47])webSection(x,2.8,[[-10,1],[0,0],[31,0],[41,1],[46,2]]);
casting(frame,0,43.8,5,98,2.5,20,green,.55);
casting(frame,0,-11.5,7,99,2.8,19,green,.65);
for(const cyl of cylinders){
 const {x,firing}=cyl;
 const a=()=>crankAngle-firing;
 const pin=()=>[throwRadius*Math.cos(a()),throwRadius*Math.sin(a())];
 const wrist=()=>{const [y,z]=pin();return y+Math.sqrt(rodLength**2-z*z)};
 const rod=body(()=>{const [py,pz]=pin();return pose(x,py,pz,Math.atan2(-pz,wrist()-py))});
 const piston=body(()=>pose(x,wrist(),0));
 cyl.piston=piston;
 // Sectioned iron liner, rear semicircle, with its bright sawn lips.
 for(let j=0;j<16;j++){
  const lo=Math.PI+j*Math.PI/16,hi=lo+Math.PI/16;
  const wall=[lo,hi].flatMap(t=>[15,46].map(y=>vertex(frame,[x+12.9*Math.cos(t),y,12.9*Math.sin(t)])));
  face(frame,[wall[0],wall[1],wall[3],wall[2]],oil);
 }
 for(const side of [-1,1])casting(frame,x+side*13.5,14,0,1.6,33,2.6,machined,.25);
 shaft(piston,[0,-4.8,0],Y,10.2,12.4,steel,36);
 for(const y of [1.6,3.15,4.5])shaft(piston,[0,y,0],Y,.56,12.47,oil,36);
 shaft(piston,[-12.5,0,0],X,25,2.2,iron);
 // Forged rod with raised I-beam web, capped big end and paired fasteners.
 shaft(rod,[-3.4,0,0],X,6.8,5.25,steel);
 casting(rod,0,1,0,4.3,27,4.9,machined,.75);
 casting(rod,0,5,2.25,2.1,19,.85,iron,.24);
 shaft(rod,[-2.9,30,0],X,5.8,3.6,brass);
 for(const z of [-3.6,3.6])shaft(rod,[0,-4,z],Y,3,1.05,iron,6);
 // Offset crankpin with opposed counterweights, cheek and main journal.
 const py=throwRadius*Math.cos(-firing),pz=throwRadius*Math.sin(-firing);
 shaft(crank,[x-5,py,pz],X,10,3.6,machined);
 for(const side of [-1,1]){
  const xx=x+side*6;
  shaft(crank,[xx-1.8,0,0],X,3.6,6.6,iron);
  pipe(crank,[[xx,py,pz],[xx,0,0],[xx,-py*.57,-pz*.57]],3.7,iron);
  shaft(crank,[xx-1.9,-py*.56,-pz*.56],X,3.8,6.8,iron);
 }
}
for(const [x,length] of [[-63,25],[-26,20],[6,20],[38,20]])shaft(crank,[x,0,0],X,length,3.9,machined);
// Head, gasket and rear half of the rocker cover. The front half is sectioned.
casting(frame,0,46,-1,101,1.2,32,oil,.2);
casting(frame,0,47,-1,102,8.7,33,green,1.2);
casting(frame,0,55.6,-2,101,1.1,32,machined,.22);
casting(frame,0,56.5,-11,99,7,13,green,1.1);
casting(frame,0,63,-13,96,4,9,darkGreen,1.1);
// Longitudinal section through a domed valve cover. Its back shell and filler
// remain on the head while the open front exposes all six lobes and tappets.
const coverSections=[];
for(const [x,r] of [[-49,8],[-47,11.4],[-43,12.4],[43,12.4],[47,11.4],[49,8]]){
 const shell=[];
 for(let j=0;j<=12;j++){
  const a=j*Math.PI/24;
  shell.push(vertex(frame,[x,63+r*Math.sin(a),-3-r*Math.cos(a)]));
 }
 coverSections.push(shell);
}
for(let j=1;j<coverSections.length;j++)for(let k=0;k<12;k++){
 const a=coverSections[j-1],b=coverSections[j];
 face(frame,[a[k],a[k+1],b[k+1],b[k]],green);
}
pipe(frame,[[-49,71,-3],[-47,74.4,-3],[-43,75.4,-3],[43,75.4,-3],[47,74.4,-3],[49,71,-3]],.65,machined);
shaft(frame,[-27,73,-7],Y,2.7,5.2,iron);
lathe(frame,[-27,75,-7],Y,[[0,.01],[0,5.4],[.65,6],[2,6],[2.7,5.1],[2.7,.01]],brass,28);
casting(frame,-27,77.65,-7,6,.65,2.2,iron,.22);
for(const x of [-40,-11,19,40])bolt(x,73.6,-9.4,.98);
for(const x of [-46,-17,16,45]){bolt(x,56.7,11);bolt(x,56.7,-15)}
shaft(cam,[-52,0,0],X,111,2.25,steel,24);
for(const x of [-46,-16,16,46]){
 casting(frame,x,56.5,0,3.2,9,6,green,.6);
 shaft(frame,[x-1.9,camHeight,0],X,3.8,3.6,brass);
}
for(const {x,firing} of cylinders){
 // Each eccentric reaches the bucket on its own intake or exhaust stroke.
 for(const [offset,peak] of [[-5,1.5*Math.PI],[5,2.5*Math.PI]]){
  const camPeak=(firing+peak)/2;
  const lift=()=>2.5*Math.max(0,Math.cos(crankAngle/2-camPeak))**7;
  const valve=body(()=>pose(x+offset,0-lift(),0));
  shaft(valve,[0,48.7,0],Y,12,1,steel);
  shaft(valve,[0,48,0],Y,1.5,3.4,iron);
  shaft(valve,[0,60.8,0],Y,1.7,2.5,steel);
  const spring=[];
  for(let j=0;j<=46;j++){const t=j/46;spring.push([2*Math.cos(t*TAU*4),56.8+4*t,2*Math.sin(t*TAU*4)])}
  pipe(valve,spring,.36,iron,5);
  const lobe=a=>3.5+2.5*Math.max(0,Math.cos(a-(1.5*Math.PI-camPeak)))**7;
  // For an X spindle the lathe radial zero points along -Z, quarter turn along +Y.
  const profile=lobe;
  lathe(cam,[x+offset-1.6,0,0],X,[[0,.001],[0,profile],[3.2,profile],[3.2,.001]],machined,48);
 }
 // Spark plug, ceramic ribs, boot and lead to the distributor at the rear of the head.
 shaft(frame,[x,56,-7],Y,2.8,2.6,brass,6);shaft(frame,[x,58,-7],Y,6.5,1.6,ceramic);
 for(let j=0;j<4;j++)shaft(frame,[x,59+j,-7],Y,.55,1.9,ceramic,12);
 shaft(frame,[x,64,-7],Y,2,1.9,rubber);
 pipe(frame,[[x,65,-7],[x,70,-8],[x-1.5,72,-12],[x-4,71,-18],[x-7,65,-22],[-42,58,-22]],.83,rubber);
 // Cast intake runners at the back, heat-darkened exhaust branches at the front.
 pipe(frame,[[x,52,-14],[x,52,-19],[x+1,49,-24],[x+5,44,-26]],3.1,iron,16);
 pipe(frame,[[x,51,14],[x,51,18],[x+1,49.5,21],[x+3,45,23],[x+6,43,23]],2.7,copper,18);
 for(const side of [-1,1])shaft(frame,[x+side*4.3,51,15],Z,2,1.1,steel,6);
}
shaft(frame,[-39,44,-26],X,84,4,iron);
shaft(frame,[-27,43,23],X,74,3.4,copper);shaft(frame,[44,43,23],X,2.7,5.1,iron);
shaft(frame,[-45,58,-22],Y,4,4.8,rubber);
// Shrunk-on steel ring gear around the painted web of the rear flywheel.
function pulley(o,x,y,r,teeth,metal,width){
 const tooth=a=>r+.55*Math.tanh(2.2*Math.cos(a*teeth));
 lathe(o,[x,y,0],X,[[0,r-2.8],[0,tooth],[width,tooth],[width,r-2.8],[0,r-2.8]],metal,teeth*6);
}
lathe(crank,[-60,0,0],X,[[0,4],[0,9],[1,12],[2,24],[0,25],[0,29],[7,29],[7,24],[5,23],[5,9],[7,7],[7,4],[0,4]],red,72);
pulley(crank,-60,0,30,80,steel,6);
for(let i=0;i<8;i++){const a=i*TAU/8;shaft(crank,[-54.8,19*Math.cos(a),19*Math.sin(a)],X,1.2,1.6,iron,6)}
// Starter nose and retractable pinion beside the flywheel ring.
shaft(frame,[-52,-8,32],X,22,5.6,iron);shaft(frame,[-53,-8,32],X,3,5.9,steel);
shaft(frame,[-50,-1,32],X,15,2.8,iron);shaft(frame,[-36,-1,32],X,2,1.8,brass);
pulley(starter,0,0,3.45,10,steel,3);
pipe(frame,[[-35,-1,32],[-28,0,32],[-25,-4,25],[-26,-10,18]],.85,rubber);
// Open synchronous belt. Tangency points derive from the two pitch radii.
const small=7.5,large=15,timingX=55;
pulley(crank,timingX,0,small,18,machined,5);
pulley(cam,timingX,0,large,36,machined,5);
for(const [o,r] of [[crank,small],[cam,large]]){
 lathe(o,[timingX+.6,0,0],X,[[0,2],[0,r-2],[3.8,r-2],[3.8,2],[0,2]],iron,40);
 for(let i=0;i<5;i++){const a=i*TAU/5;shaft(o,[timingX+4.4,r*.61*Math.cos(a),r*.61*Math.sin(a)],X,.6,1.2,steel,6)}
}
const beta=Math.asin((large-small)/camHeight);
const beltEdge=(y,r,a)=>[y+r*Math.cos(a),r*Math.sin(a)];
const right=Math.PI/2+beta,left=TAU-right;
const start=beltEdge(0,small,right),end=beltEdge(camHeight,large,right);
const beltRoute=Array.from({length:13},(_,i)=>{
 const t=i/12;
 return [start[0]+(end[0]-start[0])*t,start[1]+(end[1]-start[1])*t+1.05*Math.sin(t*Math.PI)];
});
for(let j=1;j<=32;j++)beltRoute.push(beltEdge(camHeight,large,right-2*right*j/32));
beltRoute.push(beltEdge(0,small,left));
for(let j=1;j<=24;j++)beltRoute.push(beltEdge(0,small,left-(left-right)*j/24));
const lengths=[0];
for(let i=1;i<beltRoute.length;i++){
 const [y,z]=beltRoute[i], [py,pz]=beltRoute[i-1];lengths.push(lengths[i-1]+Math.hypot(y-py,z-pz));
 const edge=(xx,yy,zz)=>vertex(frame,[xx,yy,zz]);
 face(frame,[edge(timingX-.3,py,pz),edge(timingX+5.3,py,pz),edge(timingX+5.3,y,z),edge(timingX-.3,y,z)],rubber);
}
function beltMarker(distance){
 const total=lengths[lengths.length-1],d=((distance%total)+total)%total;
 const i=lengths.findIndex(l=>l>d);
 const t=(d-lengths[i-1])/(lengths[i]-lengths[i-1]);
 return beltRoute[i].map((p,k)=>p*t+beltRoute[i-1][k]*(1-t));
}
// Tooth faces share a single GPU buffer. Only their rigid poses change.
const totalBelt=lengths.at(-1), toothCount=Math.round(totalBelt/(TAU*small/18));
const beltTooth=body(null);
casting(beltTooth,2.5,-.55,-.46,4.8,1.1,1.15,rubber,.18);
const seam=body(()=>{const [y,z]=beltMarker(-crankAngle*small);return pose(timingX,y,z)});
shaft(seam,[0,0,0],X,5.2,.48,brass,8);
// End casting ties the upper bearing, oil gallery and crank nose into the block.
for(const y of [4,26,41]){
 shaft(frame,[48,y,4],X,2.2,3.6,darkGreen);
 shaft(frame,[50,y,4],X,1.35,1.7,machined,6);
}
casting(frame,-44,-10,22,12,5,15,darkGreen,1);
shaft(frame,[-47.5,-8,32],X,2,5.85,steel);
shaft(frame,[-32,-8,32],X,1.5,5.8,darkGreen);
for(const z of [27,36])shaft(frame,[-34,-8,z],X,4,1.2,brass,6);
// Bent dipstick with a brass finger loop and oil-darkened ferrule.
pipe(frame,[[42,-12,13],[44,0,17],[46,16,19],[45,24,19]],.75,brass);
lathe(frame,[45,27,18.3],Z,[[0,2.5],[0,3.7],[1.5,3.7],[1.5,2.5],[0,2.5]],brass,24);
for(const x of [-44,44])for(const y of [-7,40])shaft(frame,[x,y,16],Z,1.6,1.55,steel,6);
let width=0,height=0,scale=1,section=false;
let yaw=.49,pitch=.21;
function camera(x,y,z){
 const depth=x*Math.sin(yaw)+z*Math.cos(yaw);
 return [x*Math.cos(yaw)-z*Math.sin(yaw),depth*Math.sin(pitch)-y*Math.cos(pitch),depth*Math.cos(pitch)+y*Math.sin(pitch)];
}
function finish(c){
 if(c===steel||c===machined)return 1;
 if(c===brass||c===copper)return 2;
 if(c===green||c===darkGreen||c===red)return 3;
 return c===rubber?4:0;
}
const studio=weak||!ctx?null:createStudio(meshes,vertices,finish);
function render(time){
 if(!ctx||!width||!height)return;
 const mid=width*.5, baseline=height*.685;
 ctx.clearRect(0,0,width,height);
 const vibration=staticFrame?0:Math.min(1,rpm/780)*(.13+rpm/9500);
 const shake=Math.sin(crankAngle*1.5)*vibration;
 ctx.save();ctx.translate(mid,baseline+29.5*scale);ctx.scale(70*scale,9.6*scale);
 const shadow=ctx.createRadialGradient(0,0,.06,0,0,1);
 shadow.addColorStop(0,'#20271e79');shadow.addColorStop(.64,'#3841373c');shadow.addColorStop(1,'#464b3800');
 ctx.fillStyle=shadow;ctx.fillRect(-1,-1,2,2);ctx.restore();
 section=!studio||!studio.begin(canvas.width,canvas.height,width,height,scale,mid,baseline);
 if(section){
   drawSection(mid,baseline,shake);return;
 }
 for(let i=0;i<objects.length;i++){
   if(i===beltTooth){
     for(let j=0;j<toothCount;j++){
       const d=totalBelt*j/toothCount-small*crankAngle;
       const [y,z]=beltMarker(d),[yy,zz]=beltMarker(d+.1);
       const a=Math.atan2(zz-z,yy-y),c=Math.cos(a),s=Math.sin(a);
       studio.part(i,[...camera(1,0,0),...camera(0,c,s),...camera(0,-s,c)],camera(timingX,y+shake,z));
     }
     continue;
   }
   const [x,y,z,a]=objects[i]?objects[i]():[0,0,0,0];
   const c=Math.cos(a),s=Math.sin(a);
   studio.part(i,[...camera(1,0,0),...camera(0,c,s),...camera(0,-s,c)],camera(x,y+shake,z));
 }
 studio.finishFrame();ctx.drawImage(studio.surface,0,0,width,height);
}
// On low-memory devices the same crank angles drive a section elevation.
function drawSection(mid,base,shake){
 const c=ctx;
 c.save();c.translate(mid,base-shake*scale);c.scale(scale*Math.cos((yaw-.49)*.65),-scale);c.transform(1,(pitch-.21)*.55,(yaw-.49)*.16,1,0,0);
 function box(x,y,w,h,color){c.fillStyle=color;c.fillRect(x,y,w,h)}
 function disk(x,y,rx,ry,color){c.fillStyle=color;c.beginPath();c.ellipse(x,y,rx,ry,0,0,TAU);c.fill()}
 function line(x,y,xx,yy,color,w){c.strokeStyle=color;c.lineWidth=w;c.beginPath();c.moveTo(x,y);c.lineTo(xx,yy);c.stroke()}
 box(-45,-23,90,11,'#384e40');box(-50,-15,101,3,'#aaa58d');
 box(-49,-12,98,61,'#455c4c');box(-47,-9,94,55,'#2d342c');
 disk(-53,0,8,30,'#888a7d');disk(-51,0,7,28,'#914e42');
 for(let j=0;j<8;j++){const a=crankAngle+j*TAU/8;disk(-51+Math.sin(a)*4.2,Math.cos(a)*22,1,1.7,'#563c32')}
 line(-51,0,54,0,'#9d9a85',4);
 const crown=c.createLinearGradient(0,67,0,77);crown.addColorStop(0,'#354e40');crown.addColorStop(1,'#708071');
 c.fillStyle=crown;c.beginPath();c.moveTo(-48,66);c.quadraticCurveTo(-48,73,-43,74);
 c.lineTo(42,74);c.quadraticCurveTo(48,73,49,66);c.closePath();c.fill();
 box(-32,74,10,2.3,'#ad9660');
 for(const {x,firing} of cylinders){
   const a=crankAngle-firing,z=throwRadius*Math.sin(a),y=throwRadius*Math.cos(a),w=y+Math.sqrt(rodLength**2-z*z);
   box(x-13,14,1.7,33,'#b2b09d');box(x+11.5,14,1.7,33,'#b2b09d');
   line(x,0,x+z*.43,y,'#665f50',5);line(x+z*.43,y,x,w,'#b0aa97',3.7);
   disk(x+z*.43,y,3.3,3.3,'#827966');disk(x+z*.43,y,1.6,1.6,'#b7af96');
   box(x-10,w-4,20,9,'#a8a998');for(let j=0;j<3;j++)box(x-10,w+j*1.4,20,.55,'#575950');
   for(const [dx,peak] of [[-5,1.5*Math.PI],[5,2.5*Math.PI]]){
     const lift=2.5*Math.max(0,Math.cos((crankAngle-firing-peak)*.5))**7;
     box(x+dx-1,55-lift,2,8,'#aaa68f');disk(x+dx,65,2.4,3.2,'#827969');
   }
   line(x,58,x-1,70,'#d8d3b9',2.3);line(x-1,70,x-9,69,'#393933',1.5);
 }
 for(const x of [-49,-16,16,48])box(x-1,-10,2.5,55,'#6e8370');
 box(-51,46,102,1.5,'#333a31');box(-51,47.5,102,8.5,'#426953');
 line(-50,66,58,66,'#7e8170',2);
 for(const {x} of cylinders)line(x,52,x+6,42,'#966c52',3);
 line(-27,42,46,42,'#966c52',3.2);
 for(const [y,r] of [[0,7.5],[66,15]]){
   disk(55,y,r*.39,r,'#5d6051');disk(55,y,r*.28,r*.76,'#a5a18c');
   const a=y?crankAngle/2:crankAngle;line(55,y,55+Math.sin(a)*r*.26,y+Math.cos(a)*r*.72,'#54594d',1.4);
 }
 line(52,-1,49.2,65,'#363832',1.8);line(58,-1,60.8,65,'#363832',1.8);
 box(-58,-11,21,8,'#42483e');box(-38,-11,3,8,'#a2a490');
 line(43,-11,46,24,'#b79852',1.1);disk(46,26,2,2,'#bd9b52');disk(46,26,1.1,1.1,'#495b49');
 c.restore();
}
  function createStudio(meshes,vertices,finish){
    const surface=document.createElement('canvas');
    const gl=surface.getContext('webgl',{alpha:true,antialias:true,depth:true});
    if(!gl) return null;
    const program=gl.createProgram();
    function shader(type,source){
      const unit=gl.createShader(type);
      gl.shaderSource(unit,source);
      gl.compileShader(unit);
      gl.attachShader(program,unit);
      gl.deleteShader(unit);
    }
    shader(gl.VERTEX_SHADER,`
      attribute vec3 pos, normal, color;
      attribute float material;
      uniform mat3 basis;
      uniform vec3 origin;
      uniform bool shadowPass;
      varying vec3 lightUV;
      uniform vec4 projection;
      varying vec3 P,N,C;
      varying float M;
      void main(){
        vec3 q=basis*pos+origin;
        vec3 sun=normalize(vec3(-.6,-.8,.85));
        vec3 right=normalize(cross(vec3(0.,1.,0.),sun));
        vec3 up=cross(sun,right);
        vec3 shadow=vec3(dot(q,right)/114.,dot(q,up)/114.,-dot(q,sun)/235.);
        lightUV=shadow*.5+.5;
        gl_Position=shadowPass ? vec4(shadow,1.) : vec4(q.xy*projection.xy+projection.zw,-q.z/420.,1.);
        P=pos; N=basis*normal; C=color; M=material;
      }`);
    shader(gl.FRAGMENT_SHADER,`
      precision highp float;
      varying vec3 P,N,C;
      varying float M;
      varying vec3 lightUV;
      uniform bool shadowPass;
      uniform sampler2D shadowMap;
      float hash(vec3 p){
        p=fract(p*.1031);p+=dot(p,p.yzx+33.33);
        return fract((p.x+p.y)*p.z);
      }
      float noise(vec3 p){
        vec3 i=floor(p), f=fract(p);f=f*f*(3.-2.*f);
        return mix(mix(mix(hash(i),hash(i+vec3(1,0,0)),f.x),
                       mix(hash(i+vec3(0,1,0)),hash(i+vec3(1,1,0)),f.x),f.y),
                   mix(mix(hash(i+vec3(0,0,1)),hash(i+vec3(1,0,1)),f.x),
                       mix(hash(i+vec3(0,1,1)),hash(i+1.),f.x),f.y),f.z);
      }
      void main(){
        if(shadowPass){
          float depth=gl_FragCoord.z*255.;
          gl_FragColor=vec4(floor(depth)/255.,fract(depth),0.,1.);
          return;
        }
        float visible=0.;
        for(int x=-1;x<=1;x++) for(int y=-1;y<=1;y++){
          vec2 stored=texture2D(shadowMap,lightUV.xy+vec2(float(x),float(y))*.0014).rg;
          visible+=step(lightUV.z-.0016,stored.x+stored.y/255.)/9.;
        }
        bool metal=M>.5 && M<2.5;
        float grain=noise(P*2.2)-.5, patina=noise(P*.14)-.5;
        vec3 n=normalize(N);
        // Concentric tool marks around the spindle; irregular pores on paint and hide.
        float r=length(P.xz), groove=sin(7.8*r+.24*noise(P*.8));
        vec2 radial=P.xz/max(r,1.);
        n.xy+=metal ? radial*(.014*groove+.024*grain) : vec2(grain,noise(P*2.8+7.)-.5)*.09;
        n=normalize(n);
        vec3 v=vec3(0,0,1), refl=reflect(-v,n);
        float key=max(dot(n,normalize(vec3(-.55,-.72,.64))),0.);
        // Broad studio windows and a dark horizon reflected in polished faces.
        vec3 ray=normalize(refl+vec3(.003*P.x,.0025*P.z,0));
        float windowA=smoothstep(.58,.97,dot(ray,normalize(vec3(-.72,-.28,.67))));
        float windowB=smoothstep(.81,.99,dot(ray,normalize(vec3(.66,-.27,.72))));
        float horizon=smoothstep(-.23,.06,-ray.y);
        float fres=pow(1.-max(n.z,0.),3.);
        vec3 base=C*(1.+.13*patina+.045*grain);
        vec3 lit=base*(.43+.64*key+.14*max(-n.y,0.));
        if(metal){
          float brushed=.5+.5*cos(atan(P.z,P.x)*2.+1.1);
          vec3 tint=M>1.5 ? vec3(1.,.83,.58) : vec3(.87,.94,1.);
          lit=base*(.34+.44*key+.22*horizon+.15*brushed+.014*groove)
            +tint*(.29*windowA+.18*windowB+.095*fres);
        }else if(M>2.5 && M<3.5){
          lit+=vec3(.10*windowA+.06*windowB+.09*fres);
          lit*=.94+.10*noise(P*1.6);
          lit=mix(lit,vec3(.42,.38,.27),smoothstep(.70,.88,noise(P*.38))*.42);
        }else if(M>3.5){
          lit=lit*(.93+.09*grain)+vec3(.065*windowA);
        }
        float grime=smoothstep(.50,.83,noise(P*.31+vec3(8.,1.,0.)));
        float seamOil=exp(-abs(P.y-46.4)*1.8)+exp(-abs(P.y+13.)*.9);
        float wear=smoothstep(.64,.89,noise(P*.55)) * smoothstep(.6,1.,abs(N.y));
        if(M>2.5 && M<3.5)lit=mix(lit,vec3(.46,.44,.34),wear*.40);
        lit=lit*(1.-.17*grime-.26*min(seamOil,1.)*grime)+C*.045;
        lit*=mix(.58,1.,visible);
        gl_FragColor=vec4(clamp(lit,0.,1.),1.);
      }`);
    gl.linkProgram(program);
    if(!gl.getProgramParameter(program,gl.LINK_STATUS)){gl.deleteProgram(program);return null;}
    gl.useProgram(program);
    const attrs=['pos','normal','color','material'].map(name=>gl.getAttribLocation(program,name));
    const loc=name=>gl.getUniformLocation(program,name);
    const basis=loc('basis'), origin=loc('origin'), projection=loc('projection');
    const shadowPass=loc('shadowPass');
    const shadow=gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D,shadow);
    gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,1024,1024,0,gl.RGBA,gl.UNSIGNED_BYTE,null);
    for(const param of [gl.TEXTURE_MAG_FILTER,gl.TEXTURE_MIN_FILTER]) gl.texParameteri(gl.TEXTURE_2D,param,gl.NEAREST);
    for(const param of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D,param,gl.CLAMP_TO_EDGE);
    const depth=gl.createRenderbuffer();
    gl.bindRenderbuffer(gl.RENDERBUFFER,depth);
    gl.renderbufferStorage(gl.RENDERBUFFER,gl.DEPTH_COMPONENT16,1024,1024);
    const target=gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER,target);
    gl.framebufferTexture2D(gl.FRAMEBUFFER,gl.COLOR_ATTACHMENT0,gl.TEXTURE_2D,shadow,0);
    gl.framebufferRenderbuffer(gl.FRAMEBUFFER,gl.DEPTH_ATTACHMENT,gl.RENDERBUFFER,depth);
    if(gl.checkFramebufferStatus(gl.FRAMEBUFFER)!==gl.FRAMEBUFFER_COMPLETE) return null;
    gl.bindFramebuffer(gl.FRAMEBUFFER,null);
    const poses=[];
    const stride=10;
    const batches=meshes.map((faces,part)=>{
      const neighbours=vertices[part].map(()=>[]);
      for(const face of faces) for(const id of face.points) neighbours[id].push(face.normal);
      const data=new Float32Array(faces.length*6*stride);
      let cursor=0;
      for(const face of faces){
        for(const k of [0,1,2,0,2,3]){
          const id=face.points[k], normal=[0,0,0];
          for(const n of neighbours[id]){
            if(n[0]*face.normal[0]+n[1]*face.normal[1]+n[2]*face.normal[2]>.89){
              for(let j=0;j<3;j++) normal[j]+=n[j];
            }
          }
          const length=Math.hypot(...normal)||1;
          data.set(vertices[part][id],cursor);
          data.set(normal.map(v=>v/length),cursor+3);
          data.set(face.color.map(v=>v/255),cursor+6);
          data[cursor+9]=finish(face.color);
          cursor+=stride;
        }
      }
      const buffer=gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER,buffer);
      gl.bufferData(gl.ARRAY_BUFFER,data,gl.STATIC_DRAW);
      return {buffer,count:data.length/stride};
    });
    for(const attr of attrs) gl.enableVertexAttribArray(attr);
    gl.enable(gl.DEPTH_TEST);
    return {surface,
      begin(w,h,cssW,cssH,unit,middle,ground){
        if(gl.isContextLost()) return false;
        if(surface.width!==w || surface.height!==h){surface.width=w;surface.height=h;}
        poses.length=0;
        gl.bindTexture(gl.TEXTURE_2D,null);
        gl.bindFramebuffer(gl.FRAMEBUFFER,target);
        gl.uniform1i(shadowPass,1);
        gl.viewport(0,0,1024,1024);
        gl.clearColor(1,1,1,1);
        gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
        gl.uniform4f(projection,2*unit/cssW,-2*unit/cssH,2*middle/cssW-1,1-2*ground/cssH);
        return true;
      },
      finishFrame(){
        gl.bindFramebuffer(gl.FRAMEBUFFER,null);
        gl.uniform1i(shadowPass,0);
        gl.viewport(0,0,surface.width,surface.height);
        gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
        gl.bindTexture(gl.TEXTURE_2D,shadow);
        for(const pose of poses) this.draw(...pose,false);
      },
      part(part,matrix,shift){
        poses.push([part,matrix,shift]);
        this.draw(part,matrix,shift,true);
      },
      draw(part,matrix,shift,update){
        const {buffer,count}=batches[part];
        gl.bindBuffer(gl.ARRAY_BUFFER,buffer);
        for(let i=0;i<4;i++) gl.vertexAttribPointer(attrs[i],i===3?1:3,gl.FLOAT,false,stride*4,i*12);
        gl.uniformMatrix3fv(basis,false,matrix);
        gl.uniform3fv(origin,shift);
        gl.drawArrays(gl.TRIANGLES,0,count);
      }
    };
  }


return {
 // Select the nearest projected control point within a detail-sized touch target.
 pick(px,py){
   const parts=[[-43,-8,32],...cylinders.map(c=>[c.x,objects[c.piston]()[1],8]),[-57,14,23]];
   let selected=-1,nearest=Infinity;
   parts.forEach(([x,y,z],i)=>{
     let point;
     if(section){
       if(i===4){x=-53;y=17}
       point=[Math.cos((yaw-.49)*.65)*(x+(yaw-.49)*.16*y),-(y+(pitch-.21)*.55*x)];
     }else point=camera(x,y,z);
     const distance=Math.hypot(px-width*.5-point[0]*scale,py-height*.685-point[1]*scale);
     if(distance<Math.max(14,scale*(i===0?10:14)) && distance<nearest){
       selected=i;nearest=distance;
     }
   });
   return selected;
 },
 resize(){
   width=canvas.clientWidth;height=canvas.clientHeight;
   const dpr=Math.min(devicePixelRatio||1,weak?1:1.5);
   canvas.width=Math.round(width*dpr);canvas.height=Math.round(height*dpr);
   ctx?.setTransform(dpr,0,0,dpr,0,0);scale=Math.min(width/148,height/122);
 },
 draw(motor,view){
   rpm=motor.rpm;staticFrame=motor.staticFrame;state=motor.state;
   crankAngle=staticFrame?.65:motor.angle;yaw=.49+view.x;pitch=.21+view.y;
   render(performance.now());
 }
};
}
