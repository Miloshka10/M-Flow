import {advance} from './engine-motion.mjs';

const $=id=>document.getElementById(id);
const root=$('engine-entry'),canvas=$('engine-model'),form=root.querySelector('form');
const user=$('auth-username'),pass=$('auth-password'),lock=$('lock'),errorBox=$('engine-error');
const media=matchMedia('(prefers-reduced-motion: reduce)');
const weak=(navigator.hardwareConcurrency||8)<=4||(navigator.deviceMemory||8)<=2;
const still=()=>media.matches||document.documentElement.dataset.animations==='off';
const read=k=>{try{return localStorage.getItem('engine-'+k)}catch{return null}};
function save(k,v){try{localStorage.setItem('engine-'+k,v)}catch{}}
let audio=null,bank=null,audible=read('sound')!=='off',unlocked=false,cut=false;
let rpm=0,state='off',position=0;
function silence(){
 if(!bank)return;
 for(const osc of bank.osc)osc.stop();
 bank.master.disconnect();bank=null;
}
function activateAudio(){
 if(!unlocked||!audible||document.hidden)return;
 try{
   audio ||= new (window.AudioContext||window.webkitAudioContext)();
   audio.resume().catch(()=>{});
 }catch{}
}
function mix(){
 const running=['starter','catch','idle','stall'].includes(state)||state==='running';
 if(!audio||!unlocked||!audible||document.hidden||!running){silence();return}
 if(!bank){
   const master=audio.createGain(),filter=audio.createBiquadFilter();
   master.gain.value=.0001;filter.type='lowpass';filter.Q.value=.8;
   filter.connect(master);master.connect(audio.destination);
   // A short pressure rise and a decaying exhaust pulse per firing event.
   const real=new Float32Array(33),imag=new Float32Array(33);
   for(let n=1;n<imag.length;n++){real[n]=1/(1+(n*.32)**2);imag[n]=real[n]*n*.32}
   const exhaust=audio.createOscillator(),intake=audio.createOscillator(),whine=audio.createOscillator();
   exhaust.setPeriodicWave(audio.createPeriodicWave(real,imag));intake.type='triangle';whine.type='sine';
   const osc=[exhaust,intake,whine],gain=osc.map(o=>{const g=audio.createGain();g.gain.value=0;o.connect(g);g.connect(filter);o.start();return g});
   bank={master,filter,osc,gain};
 }
 const t=audio.currentTime,rev=Math.max(1,rpm/60),fire=rev*3/2,load=rpm/6000;
 const starterOn=state==='starter',misfire=state==='stall';
 const frequencies=[misfire?Math.max(24,fire):fire,rev*.5,rev*8],levels=[starterOn?.10:.8,starterOn?.15:.25,starterOn?.6:.025];
 bank.osc.forEach((o,i)=>{
   o.frequency.setTargetAtTime(frequencies[i],t,.014);
   bank.gain[i].gain.setTargetAtTime(levels[i],t,.022);
 });
 bank.filter.frequency.setTargetAtTime(starterOn?700:230+load*1350,t,.025);
 bank.master.gain.setTargetAtTime((cut?.003:misfire?.018:.040)*Math.min(1,rpm/160),t,.03);
}
const motor={rpm:0,angle:.65,throttle:0,brake:0,cut:false};
const view={x:0,y:0};
let model=null, frame=0,last=0,gas=false,brake=false,needle=0,sweep=-Infinity;
let drag=null,turnDrag=null,busy=false,destination='',skip=false,sequence=0,transition=0,animationDeadline=0;
const names=['Выкл','Питание','Зажигание','Стартер'],angles=[-75,-30,30,75];
const filled=()=>Boolean(user.value.trim()&&pass.value);
let wasFilled=false;
function refresh(){
 const complete=filled();
 root.classList.toggle("power-on",Boolean(user.value.trim()));
 if(complete&&!wasFilled&&!busy&&!still()){sweep=performance.now();wake()}
 wasFilled=complete;
 const ready=complete&&!busy&&!errorBox.textContent.trim();
 root.classList.toggle('key-ready',ready);
 $('hint').textContent=busy?(state==='starter'?'Стартер':'Входим…'):ready?'Поверни ключ':'';
}
function showPosition(n){
 position=n;
 $('key').style.transform='rotate('+angles[n]+'deg)';
 lock.setAttribute('aria-valuenow',n);
 lock.setAttribute('aria-valuetext',names[n]);
}
function setState(next){state=next;root.dataset.engine=next;wake()}
function soundButton(){
 $('sound').textContent=audible?'Звук вкл':'Звук выкл';
 $('sound').setAttribute('aria-pressed',String(audible));
}
function tick(time){
 frame=0;if(document.hidden)return;
 if(last && time-last<1000/(weak?18:30)){wake();return}
 // Substep elapsed time so controls and the limiter behave alike at different frame rates.
 const elapsed=last?(time-last)/1000:1/60;
 last=time;
 const steps=Math.max(1,Math.min(120,Math.ceil(elapsed*90)));
 for(let i=0;i<steps;i++)advance(motor,state,gas,brake,elapsed/steps,time/1000-elapsed*(1-(i+1)/steps));
 rpm=motor.rpm;cut=motor.cut;
 if(!drag){
   const decay=Math.exp(-elapsed*9);
   view.x*=decay;view.y*=decay;
   if(Math.abs(view.x)+Math.abs(view.y)<.001)view.x=view.y=0;
 }
 const quiet=still(),sweepTime=time-sweep;
 const pointer=quiet?rpm:sweepTime<600?Math.max(rpm,6000*Math.sin(Math.PI*sweepTime/600)**2):rpm;
 needle=quiet||sweepTime<600?pointer:needle+(pointer-needle)*-Math.expm1(-elapsed*12);
 const flutter=quiet?0:Math.min(1,rpm/900)*12*Math.sin(motor.angle*1.5);
 $('tachNeedle').setAttribute('transform','rotate('+(-130+260*(needle+flutter)/6000)+' 65 58)');
 $('tach').setAttribute('aria-valuenow',Math.round(rpm));
 if(model&&!quiet)model.draw({...motor,state,staticFrame:false},view);
 mix();
 if(state!=='off'||rpm||sweepTime<640||Math.abs(needle-rpm)>2||view.x||view.y||motor.throttle||motor.brake)wake();
 else last=0;
}
function wake(){if(!frame&&!document.hidden)frame=requestAnimationFrame(tick)}
function redraw(){
 if(model&&!document.hidden){
   model.resize();model.draw({...motor,state,staticFrame:still()},view);
 }
}
function stopPedals(){
 gas=brake=false;
 for(const id of ['gas','brake'])$(id).dataset.down='false';
}
for(const id of ['gas','brake']){
 const control=$(id);
 const press=down=>{
   if(id==='gas'){
     gas=down;
     if(down&&position===2&&!busy)setState('running');
   }else brake=down;
   control.dataset.down=String(down);wake();
 };
 control.onpointerdown=e=>{if(e.button===0){control.setPointerCapture(e.pointerId);press(true)}};
 control.onpointerup=control.onpointercancel=control.onlostpointercapture=control.onblur=()=>press(false);
 control.onkeydown=e=>{if(['Enter',' '].includes(e.key)){e.preventDefault();press(true)}};
 control.onkeyup=e=>{if(['Enter',' '].includes(e.key)){e.preventDefault();press(false)}};
}
$('sound').onclick=()=>{audible=!audible;save('sound',audible?'on':'off');soundButton();if(audible)activateAudio();mix()};
function turn(n){
 if(busy)return;
 n=Math.min(3,Math.max(0,n));
 if(n>1&&!filled()){showPosition(1);form.reportValidity();return}
 if(n>0){unlocked=true;activateAudio()}
 if(n>=2&&position<2&&!still())sweep=performance.now();
 if(n===3){form.requestSubmit();return}
 showPosition(n);setState('off');refresh();
}
function keyAngle(e){
 const center=new DOMPoint(90,83).matrixTransform(lock.getScreenCTM());
 return Math.atan2(e.clientX-center.x,center.y-e.clientY)*180/Math.PI;
}
lock.onpointerdown=e=>{
 if(busy||e.button!==0||!e.isPrimary)return;
 lock.focus();lock.setPointerCapture(e.pointerId);
 turnDrag={id:e.pointerId,last:keyAngle(e),value:angles[position],travel:0};
};
lock.onpointermove=e=>{
 if(!turnDrag||turnDrag.id!==e.pointerId)return;
 const angle=keyAngle(e),delta=(angle-turnDrag.last+540)%360-180;
 turnDrag.last=angle;turnDrag.travel+=Math.abs(delta);
 turnDrag.value=Math.max(-75,Math.min(filled()?75:-30,turnDrag.value+delta));
 const next=turnDrag.value<-52?0:turnDrag.value<0?1:turnDrag.value<54?2:3;
 if(next!==position)turn(next);
 if(busy){turnDrag=null;return}
 $('key').style.transform='rotate('+turnDrag.value+'deg)';
};
lock.onpointerup=e=>{
 if(turnDrag?.id!==e.pointerId)return;
 const tap=turnDrag.travel<4;turnDrag=null;
 if(tap)turn(filled()?3:position+1);else showPosition(position);
};
lock.onlostpointercapture=()=>{turnDrag=null;showPosition(position)};
lock.onkeydown=e=>{
 const keys=['ArrowRight','ArrowUp','ArrowLeft','ArrowDown','Enter',' '];
 if(!keys.includes(e.key))return;
 e.preventDefault();
 if(!e.repeat)turn(['Enter',' '].includes(e.key)?3:position+(['ArrowLeft','ArrowDown'].includes(e.key)?-1:1));
};
const parts=['Выбор темы','Работа над проектом — 1','Работа над проектом — 2','Работа над проектом — 3','Документация'];
const caption=$('part-caption');
let selected=-1;
function describe(index){
 if(index===selected)return;
 selected=index;caption.hidden=index<0;caption.textContent=parts[index]||'';
}
function pickPart(e){
 const rect=canvas.getBoundingClientRect();
 return model?.pick(e.clientX-rect.left,e.clientY-rect.top)??-1;
}
canvas.onkeydown=e=>{
 if(e.key==='Escape'){describe(-1);return}
 if(!['ArrowLeft','ArrowRight','Enter',' '].includes(e.key))return;
 e.preventDefault();
 describe(selected<0?0:(selected+(e.key==='ArrowLeft'?-1:1)+parts.length)%parts.length);
};
canvas.onblur=()=>describe(-1);
document.addEventListener('pointerdown',e=>{if(e.target!==canvas)describe(-1)},true);
canvas.onpointerdown=e=>{
 if(e.button!==0||!e.isPrimary||!model)return;
 drag={id:e.pointerId,x:e.clientX,y:e.clientY,startX:view.x,startY:view.y,active:false};
};
canvas.onpointermove=e=>{
 if(!drag){if(e.pointerType==='mouse')describe(pickPart(e));return}
 if(drag.id!==e.pointerId)return;
 const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
 if(!drag.active){
   if(Math.max(Math.abs(dx),Math.abs(dy))<5)return;
   describe(-1);
   if(e.pointerType==='touch'&&Math.abs(dy)>Math.abs(dx)){drag=null;return}
   drag.active=true;canvas.setPointerCapture(e.pointerId);
 }
 if(still())return;
 view.x=Math.max(-.70,Math.min(.70,drag.startX+dx*.006));
 view.y=Math.max(-.16,Math.min(.16,drag.startY+dy*.003));wake();
};
function releaseView(){drag=null;wake()}
canvas.onpointerup=e=>{
 if(drag?.id===e.pointerId&&!drag.active)describe(pickPart(e));
 releaseView();
};
canvas.onpointercancel=canvas.onlostpointercapture=releaseView;
canvas.onpointerleave=e=>{if(!drag?.active){releaseView();if(e.pointerType==='mouse')describe(-1)}};
function navigate(){
 if(!destination)return;
 save('visited','yes');location.assign(destination);
}
function skipAnimation(){
 skip=true;showPosition(2);stopPedals();
 motor.rpm=0;motor.throttle=0;motor.brake=0;needle=0;sweep=-Infinity;
 setState('off');silence();refresh();
 if(destination)navigate();
}
function skipStart(e){
 if(!busy||e.repeat)return;
 if(e.type==='keydown'&&!['Enter',' ','Escape'].includes(e.key))return;
 e.preventDefault();e.stopImmediatePropagation();skipAnimation();
}
document.addEventListener('pointerdown',skipStart,true);
document.addEventListener('keydown',skipStart,true);
function resetPending(){
 busy=false;destination='';skip=false;
 clearTimeout(animationDeadline);clearTimeout(transition);form.removeAttribute('aria-busy');
 user.readOnly=pass.readOnly=false;refresh();
}
function failure(message){
 resetPending();showPosition(2);motor.rpm=Math.max(motor.rpm,210);setState('stall');
 errorBox.textContent=message;errorBox.setAttribute('role','alert');refresh();
 pass.setAttribute('aria-describedby','engine-error');pass.setAttribute('aria-invalid','true');
 pass.focus();pass.select();
 transition=setTimeout(()=>{if(state==='stall')setState('off')},350);
}
form.addEventListener('submit',async e=>{
 e.preventDefault();if(busy||!form.reportValidity())return;
 const attempt=++sequence,started=performance.now(),repeat=read('visited')==='yes';
 clearTimeout(transition);busy=true;skip=false;errorBox.replaceChildren();
 unlocked=true;activateAudio();showPosition(3);setState('starter');refresh();
 form.setAttribute('aria-busy','true');user.readOnly=pass.readOnly=true;
 transition=setTimeout(()=>showPosition(2),180);
 animationDeadline=setTimeout(skipAnimation,repeat?460:1480);
 try{
   // The ordinary form POST carries the server-rendered CSRF field. Only a real
   // redirect into a role's cabinet confirms that the session was established.
   const response=await fetch(form.action,{method:'POST',body:new FormData(form),credentials:'same-origin',cache:'no-store'});
   if(attempt!==sequence)return;
   const url=new URL(response.url);
   if(response.redirected&&response.ok&&url.origin===location.origin&&['/','/teacher'].includes(url.pathname)){
     destination=url.href;clearTimeout(animationDeadline);refresh();
     if(skip||still()){navigate();return}
     clearTimeout(transition);showPosition(2);setState('catch');
     const remaining=Math.max(0,(repeat?460:1480)-(performance.now()-started));
     transition=setTimeout(()=>{setState('idle');transition=setTimeout(navigate,Math.max(0,remaining-160))},Math.min(160,remaining));
     return;
   }
   const html=new DOMParser().parseFromString(await response.text(),'text/html');
   if(attempt!==sequence)return;
   const detail=html.querySelector('#engine-error .auth-error p');
   failure(detail?.textContent || (response.status===400?'Обновите страницу и повторите вход.':'Не удалось проверить вход. Попробуйте ещё раз.'));
 }catch{if(attempt===sequence)failure('Нет связи с сервером. Повторите вход.')}
},true);
for(const input of [user,pass]){
 input.addEventListener('input',()=>{
   errorBox.replaceChildren();pass.removeAttribute('aria-invalid');pass.removeAttribute('aria-describedby');
   if(!filled()&&position>1){showPosition(1);setState('off')}refresh();
 });
 input.addEventListener('change',refresh);input.addEventListener('focus',refresh);
}
document.addEventListener('visibilitychange',()=>{
 stopPedals();last=0;
 if(document.hidden){cancelAnimationFrame(frame);frame=0;silence();audio?.suspend().catch(()=>{})}
 else{activateAudio();redraw();refresh();wake()}
});
window.addEventListener('blur',()=>{stopPedals();releaseView()});
window.addEventListener('pagehide',()=>{sequence++;resetPending();stopPedals();showPosition(0);setState('off');silence();audio?.suspend().catch(()=>{})});
window.addEventListener('pageshow',refresh);
media.addEventListener('change',()=>{drag=null;view.x=view.y=0;redraw();wake()});
soundButton();showPosition(0);refresh();
root.querySelector('.engine-ignition').hidden=false;
root.querySelector('.engine-panel').hidden=false;
root.classList.add('engine-enhanced');
import('./engine-model.js?v=2').then(({createEngine})=>{
 model=createEngine(canvas,weak);
 canvas.tabIndex=0;
 canvas.setAttribute('aria-label','Детали двигателя и этапы проекта. Выбор стрелками влево и вправо.');
 canvas.setAttribute('aria-describedby','part-caption');
 new ResizeObserver(redraw).observe(canvas);redraw();
}).catch(()=>{canvas.hidden=true});
