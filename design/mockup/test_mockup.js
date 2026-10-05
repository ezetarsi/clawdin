// Test headless del mockup: corre cada gesto en los dos estilos y verifica que no tire errores
// y que nada se dibuje más allá de 10.6 celdas del centro (la pantalla es redonda).
// Uso: node design/mockup/test_mockup.js   (se puede correr desde cualquier carpeta)
const fs=require('fs'),path=require('path');
const WIDGET=path.join(__dirname,'clawd_face_v2.widget.html'),INDEX=path.join(__dirname,'index.html');
const html=fs.readFileSync(WIDGET,'utf8');
const src=html.match(/<script>([\s\S]*)<\/script>/)[1];
let rects=[],errors=[];
const ctx={fillRect(x,y,w,h){rects.push({x,y,w,h,a:ctx.globalAlpha,fs:ctx.fillStyle})},globalAlpha:1,fillStyle:'#000'};
const el=()=>({getContext:()=>ctx,addEventListener(){},style:{},appendChild(){},setAttribute(){},getBoundingClientRect:()=>({left:0,top:0,width:466,height:466}),set textContent(v){},set onclick(v){this._oc=v}});
const els={};
global.document={getElementById:id=>(els[id]=els[id]||el()),createElement:()=>el()};
let NOW=0;global.performance={now:()=>NOW};
global.requestAnimationFrame=()=>{};
const origErr=console.error;console.error=(...a)=>errors.push(a.map(String).join(' '));
// expose internals
const wrapped=src+'\n;module.exports={GL,GM,frame,setBase:(id,t)=>{base=id;baseT=t;shot=null},setShot:(id,t)=>{shot=id;shotT=t},setSty:v=>{sty=v},getState:()=>({base,shot})};';
const m={exports:{}};new Function('module','exports','require',wrapped)(m,m.exports,require);
const {GL,frame,setBase,setShot,setSty}=m.exports;
const R=466/24, CX=233, report=[];
for(const sty of [0,1]){setSty(sty);
for(const o of GL){
  rects=[];errors=[];
  const t0=100000;
  const dur=o.dur||12;
  if(o.dur){setBase('reposo',t0);setShot(o.id,t0)}else setBase(o.id,t0);
  let maxR=0,frames=0,draws=0;
  for(let ms=0;ms<=dur*1000;ms+=16){NOW=t0+ms;rects=[];frame(NOW);frames++;
    // skip background (first fill) and dim overlay full-canvas
    for(const r of rects){ if(r.w>=466&&r.h>=466)continue; draws++;
      for(const [px,py] of [[r.x,r.y],[r.x+r.w,r.y],[r.x,r.y+r.h],[r.x+r.w,r.y+r.h]]){const d=Math.hypot(px-CX,py-CX)/R;if(d>maxR)maxR=d}}
  }
  report.push({sty,id:o.id,frames,draws,maxR:+maxR.toFixed(2),errors:errors.length,firstErr:errors[0]||''});
}}
console.error=origErr;
const bad=report.filter(r=>r.errors||r.maxR>10.6||r.draws===0);
console.log('gestures',GL.length,'checked',report.length);
console.log('max radius overall',Math.max(...report.map(r=>r.maxR)));
console.log(JSON.stringify(bad,null,1));
console.log(report.filter(r=>r.sty===0).map(r=>`${r.id}:${r.maxR}`).join('  '));
// index.html tiene que llevar adentro exactamente el fragmento actual del widget (se regenera con make_index.js)
let indexOk=true;
if(fs.existsSync(INDEX)){indexOk=fs.readFileSync(INDEX,'utf8').includes(html.trim());console.log('index.html en sync con el widget:',indexOk?'sí':'NO (correr node design/mockup/make_index.js)')}
else{indexOk=false;console.log('falta index.html (correr node design/mockup/make_index.js)')}
const ok=bad.length===0&&indexOk;
console.log(ok?'OK':'FALLÓ');
process.exitCode=ok?0:1;
