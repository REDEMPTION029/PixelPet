// Offline UI logic acceptance with a DOM/canvas stub; no browser or network access.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const path = require('node:path');
const template = fs.readFileSync(path.join(__dirname, 'workbench_template.html'), 'utf8');
const scripts = [...template.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]);
const script = scripts.at(-1);
const sha = 'a'.repeat(64);
const frame = (name, ms) => ({name, ms, url:'data:image/png;base64,YQ==', anchor:[256,496], sha256:sha});
const assets = {format:'pixelpet-review-assets-v1',version:'test',revision:'r1',reference:'data:image/png;base64,Yg==',clips:[
  {action:'idle',label:'待机',frames:[frame('idle_01.png',100),frame('idle_02.png',200)]},
  {action:'peek',label:'探头',grip_x:160,frames:[frame('peek_01.png',100),frame('peek_02.png',100),frame('peek_03.png',100)]}
]};
const noop = () => {};
class Element {
  constructor(){this.value='0';this.children=[];this.style={};this.checked=false;this.textContent='';this.open=false;this.listeners={};}
  append(...items){this.children.push(...items);}
  replaceChildren(){this.children=[];}
  click(){this.onclick?.();}
  showModal(){this.open=true;}
  close(){this.open=false;}
  getBoundingClientRect(){return {top:50,left:50,width:400,height:300};}
  addEventListener(ev,fn){this.listeners[ev]=fn;}
  getContext(){return new Proxy({},{get:()=>noop,set:()=>true});}
}
const controls = new Map();
const el = id => {if(!controls.has(id))controls.set(id,new Element());return controls.get(id);};
el('speed').value='1';el('background').value='checker';el('foot').value='496';el('head').value='100';
el('guides').checked=true;el('footGuide').checked=true;el('anchorGuide').checked=true;
el('compareMode').checked=false;el('compareSource').value='reference';el('compareSplit').value='50';
el('type').value='镜框漂移';el('note').value='';
const schemeMeta = {content:'light dark'};
let raf, downloads=[], saved=new Map();
const sandbox = {
  console,
  performance:{now:()=>0},
  Image:class {constructor(){this.complete=true;this.naturalWidth=512;this.naturalHeight=512;}decode(){return Promise.resolve();}},
  HTMLDialogElement:class {},
  window:{matchMedia:()=>({matches:false}),addEventListener:noop},
  document:{
    getElementById:el,
    querySelector:sel=>sel.includes('color-scheme')?schemeMeta:null,
    createElement:()=>new Element(),
    querySelectorAll:()=>[new Element(),new Element(),new Element()],
    addEventListener:noop
  },
  localStorage:{getItem:k=>saved.get(k)??null,setItem:(k,v)=>saved.set(k,v),removeItem:k=>saved.delete(k)},
  URL:{createObjectURL:()=>'',revokeObjectURL:noop},
  Blob:class {constructor(parts){downloads.push(JSON.parse(parts[0]));}},
  requestAnimationFrame:fn=>raf=fn,
  setTimeout:noop,
  crypto:{},
  atob:s=>Buffer.from(s,'base64').toString('binary')
};
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
vm.runInContext(script.replace('__ASSET_DATA__',JSON.stringify(assets)),sandbox);
const run = code => vm.runInContext(code,sandbox);
assert.equal(el('action').children.length,2);
assert.match(el('counter').textContent,/1 \/ 2/);
el('next').click();assert.match(el('counter').textContent,/2 \/ 2/);
el('note').value='镜框偏高';el('mark').click();
assert.equal(run('issues.length'),1);assert.equal(run('issues[0].frame'),2);
el('note').value='修订说明';el('mark').click();assert.equal(run('issues.length'),1);assert.equal(run('issues[0].note'),'修订说明');
el('type').value='服装细节';el('mark').click();assert.equal(run('issues.length'),2);
el('export').click();assert.equal(downloads.at(-1).format,'pixelpet-review-issues-v1');assert.equal(downloads.at(-1).issues.length,2);
el('snapshot').click();assert.equal(downloads.at(-1).format,'pixelpet-review-assets-v1');assert.equal(downloads.at(-1).clips[0].frames[0].sha256,sha);
el('action').value='1';el('action').onchange();assert.match(el('counter').textContent,/1 \/ 3/);
el('play').click();raf(150);assert.match(el('counter').textContent,/2 \/ 3/);assert.equal(run('playing'),true);
el('mark').click();assert.equal(run('playing'),false);assert.equal(run('issues.at(-1).action'),'peek');
assert.equal(run('atTime(ASSETS.clips[0],350)'),0);
run('baseline=ASSETS;paint()');assert.match(el('beforeCaption').textContent,/test.*帧/);
el('clearBaseline').click();assert.equal(run('baseline'),null);
assert.throws(()=>run('validateSnapshot({})'),/格式/);
run('validateSnapshot(ASSETS)');
// Relative ../assets/ URLs are accepted; external/traversal URLs are rejected
run('validateSnapshot({...ASSETS,clips:[{action:"idle",frames:[{...ASSETS.clips[0].frames[0],url:"../assets/idle/idle_01.png"}]}]})');
assert.throws(()=>run('validateSnapshot({...ASSETS,clips:[{action:"bad",frames:[{...ASSETS.clips[0].frames[0],url:"https://example.com/x.png"}]}]})'),/帧数据/);
assert.throws(()=>run('validateSnapshot({...ASSETS,clips:[{action:"bad",frames:[{...ASSETS.clips[0].frames[0],url:"../secrets/x.png"}]}]})'),/帧数据/);
assert.throws(()=>run('validateSnapshot({...ASSETS,clips:[{action:"bad",frames:[{...ASSETS.clips[0].frames[0],ms:NaN}]}]})'),/帧数据/);
// Split compare slider & theme toggle & light-dismiss dialog
el('compareMode').checked=true;el('compareSplit').value='35';el('compareSplit').oninput();
el('themeToggle').click();assert.equal(schemeMeta.content,'dark');
el('themeToggle').click();assert.equal(schemeMeta.content,'light dark');
el('openHelp').click();assert.equal(el('helpDialog').open,true);
el('helpDialog').listeners.click({target:el('helpDialog'),clientX:10,clientY:10});
assert.equal(el('helpDialog').open,false);
(async()=>{
  const before=run('issues.length');
  await el('restore').onchange({target:{files:[{size:200,text:async()=>JSON.stringify({format:'pixelpet-review-issues-v1',revision:'wrong',issues:[]})}],value:'x'}});
  assert.equal(run('issues.length'),before);assert.match(el('status').textContent,/失败/);
  const report=downloads.find(d=>d.format==='pixelpet-review-issues-v1');
  await el('restore').onchange({target:{files:[{size:500,text:async()=>JSON.stringify(report)}],value:'x'}});
  assert.equal(run('issues.length'),before);assert.match(el('status').textContent,/已恢复/);
  await el('baseline').onchange({target:{files:[{size:500,text:async()=>JSON.stringify(assets)}],value:'x'}});
  assert.equal(run('baseline.version'),'test');assert.match(el('status').textContent,/已载入/);
  await el('baseline').onchange({target:{files:[{size:500,text:async()=>'{bad'}],value:'x'}});
  assert.equal(run('baseline.version'),'test');
  console.log('PASS workbench: frame stepping, shared timeline, split compare, theme toggle, help dialog light-dismiss, relative asset URLs, issue/snapshot export & restore.');
})().catch(error=>{console.error(error);process.exitCode=1;});
