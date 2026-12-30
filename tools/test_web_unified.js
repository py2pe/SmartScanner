// Development-only DOM-free smoke test of the real form's data flow.
const fs=require('fs'),vm=require('vm'),assert=require('assert'),path=require('path');
const html=fs.readFileSync(path.join(__dirname,'../app/web/index.html'),'utf8');
assert(!html.includes('id="manageAuth"'));
const source=html.slice(html.indexOf('const protocols=['),html.indexOf('async function addReceiver()'));
class Element{
 constructor(tag,text='',cls=''){this.tag=tag;this.textContent=text;this.className=cls;this.children=[];this.value='';this.checked=false}
 append(...elements){this.children.push(...elements)}
 replaceChildren(...elements){this.children=[...elements]}
 setAttribute(){}
 addEventListener(){}
 showModal(){}
 close(){}
}
let context={Element,console};
vm.createContext(context);
vm.runInContext(`
 const el=(tag,text,cls)=>new Element(tag,text,cls);
 const document={body:el('body'),createTextNode:(s)=>s};
 const button=(text,fn)=>Object.assign(el('button',text),{onclick:fn});
 const $=s=>el('div');
 let last={config:{receivers:[],recording_enabled:false,digital_enabled:false},range_edit_revision:'revision1'};
 let sent=[];
`+source+`\nsubmitConfig=(d,p)=>sent.push(p);\nfunction nodes(root){return [root,...root.children.filter(x=>x instanceof Element).flatMap(nodes)]}\nfunction currentDialog(){return document.body.children.at(-1)}\nfunction findNode(tag,text){return nodes(currentDialog()).find(x=>x.tag===tag&&(text===undefined||x.textContent===text))}\n`,context);
const run=s=>vm.runInContext(s,context);
run(`let r={id:1,serial:'one',model:'Blog V4',protocols:['fm','dmr'],ranges:[{start_hz:144000000,stop_hz:148000000,protocols:['fm','dmr']},{start_hz:370000000,stop_hz:380000000,protocols:['dmr']}]};last.config.receivers=[r];editBands(r)`);
assert.equal(run("findNode('select').value"),'scan');
run("findNode('button','Gravar em todas as faixas').onclick()");
assert.equal(run("findNode('select').value"),'record');
run("findNode('button','Salvar faixas').onclick()");
assert.equal(run('sent.length'),0);
run("nodes(currentDialog()).find(x=>x.className==='consent-box').children[0].children[0].checked=true;findNode('button','Salvar faixas').onclick()");
assert.equal(run('sent.length'),1);
assert.equal(run('sent[0].confirm_authorized'),true);
assert.equal(run('sent[0].ranges.every(b=>b.recording_policy==="record")'),true);
assert.equal(run('sent[0].revision'),'revision1');
assert(!run('"automatic_fm_scopes" in sent[0]'));
run("last.config.recording_enabled=true;last.config.authorized_fm_hz=[146100000];editBands(r)");
assert.equal(run("findNode('select').value"),'legacy');
run("editBands(null,{serial:'new',model:'V4'});findNode('textarea').value='144-148,370-380';findNode('textarea').oninput()");
assert.equal(run("findNode('select').value"),'record');
run("findNode('button','Adicionar e reiniciar').onclick()");
assert.equal(run('sent.length'),1);
run("findNode('button','Somente varrer todas').onclick();findNode('button','Adicionar e reiniciar').onclick()");
assert.equal(run('sent.length'),2);
assert.equal(run('sent[1].ranges.every(b=>b.recording_policy==="scan")'),true);
assert.equal(run('sent[1].confirm_authorized'),false);
console.log('OK: single editor, consent required, combined request, legacy preservation, record/scan bulk selection and new USB setup.');
