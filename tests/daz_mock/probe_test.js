// Runs "AssetLoom Compatibility Probe.dsa" (core pasted in) against stand-ins for DAZ's figure API.
const M = require('./mock.js'); const fs = require('fs'); const assert = require('assert');
const jobPath = process.argv[3], outPath = process.argv[4];
class Ctl { constructor(v){this.v=v||0} getValue(){return this.v} setValue(v){this.v=v} isVisible(){return true} }
class Morph { constructor(n,l,uri){this.name=n;this.l=l;this.uri=uri;this.c=new Ctl(0)} inherits(c){return c=='DzMorph'}
  getLabel(){return this.l} getValueChannel(){return this.c} getAssetUri(){return {toString:()=>this.uri}} }
class Bone { constructor(n){this.name=n;this.c=[0,0,0,0,0,0].map(()=>new Ctl(0))} inherits(c){return c=='DzBone'}
  getXRotControl(){return this.c[0]} getYRotControl(){return this.c[1]} getZRotControl(){return this.c[2]}
  getXPosControl(){return this.c[3]} getYPosControl(){return this.c[4]} getZPosControl(){return this.c[5]} }
class Prop { constructor(v){this.v=v;this.map=null} getValue(){return this.v} isMappable(){return true}
  getMapValue(){return this.map ? {getFilename:()=>this.map} : null} }
class Mat { constructor(n){this.name=n;this.props=[new Prop(1),new Prop(0.5)]} getNumProperties(){return this.props.length}
  getProperty(i){return this.props[i]} }
class Fig { constructor(name,label,morphs,bones,mats,follow){this.name=name;this.label=label;this.morphs=morphs||[];
    this.bones=(bones||[]).map(b=>new Bone(b));this.mats=(mats||[]).map(m=>new Mat(m));this.follow=follow||null}
  inherits(c){return c=='DzSkeleton'||c=='DzFigure'} getFollowTarget(){return this.follow} getLabel(){return this.label}
  getSkeleton(){return this} getNumBones(){return this.bones.length} getBone(i){return this.bones[i]}
  getObject(){const f=this; return {getNumModifiers:()=>f.morphs.length, getModifier:i=>f.morphs[i],
    findModifier:n=>f.morphs.find(m=>m.name==n)||null,
    getCurrentShape:()=>({getNumMaterials:()=>f.mats.length, getMaterial:i=>f.mats[i]})}} }
let nodes = [], sel = null, exited = false;
global.Scene = { clear:()=>{nodes=[];sel=null}, getNodeList:()=>nodes.slice(), getNumNodes:()=>nodes.length,
  getPrimarySelection:()=>sel, setPrimarySelection:n=>{sel=n} };
const opened = [];
global.App = { scriptArgs:[jobPath], statusLine:()=>{}, delayedExit:()=>{exited=true},
  getContentMgr:()=>({ openFile:(p,merge)=>{ opened.push(p);
    if (p.endsWith('Genesis 9.duf')) { nodes.push(new Fig('Genesis9','Genesis 9',
        [new Morph('body_bs_Muscular','Muscular','/data/DAZ%203D/Genesis%209/Base/Morphs/x.dsf#body_bs_Muscular'),
         new Morph('head_Long','Head Long','/data/v/hl.dsf#head_Long')], ['hip','head','l_upperarm'], ['Body','Head'])); return true; }
    if (p.endsWith('pose.duf')) { sel.bones[2].c[0].setValue(45); return true; }
    if (p.endsWith('skin.duf')) { sel.mats[0].props[0].map = '/Runtime/Textures/skin.jpg'; return true; }
    if (p.endsWith('dress.duf')) { nodes.push(new Fig('Dress','Summer Dress',[],['hip'],['Fabric'], sel)); return true; }
    if (p.endsWith('prop.duf')) { nodes.push(new Fig('Chair','Chair',[],[],['Wood'], null)); return true; }
    if (p.endsWith('nothing.duf')) { return true; }
    return false; } }),
  getDocumentsPath:()=>'/home/u/Documents' };
eval(fs.readFileSync(process.argv[2], 'utf8'));
const res = JSON.parse(fs.readFileSync(outPath, 'utf8'));
const by = {}; res.items.forEach(i => by[i.path] = i);
assert.equal(res.figure, 'Genesis 9');
assert.equal(res.morphs.length, 2);
assert(res.morphs[0].uri.includes('body_bs_Muscular'));
assert.equal(by['/m/x.dsf'].ok, true, JSON.stringify(by['/m/x.dsf']));
assert.equal(by['/m/missing.dsf'].ok, false);
assert(by['/m/missing.dsf'].message.includes('did not attach'));
assert.equal(by['/p/pose.duf'].ok, true); assert.equal(by['/p/pose.duf'].changed.bones, 1);
assert.equal(by['/p/skin.duf'].ok, true); assert.equal(by['/p/skin.duf'].changed.mats, 1);
assert.equal(by['/p/dress.duf'].ok, true, by['/p/dress.duf'].message);
assert.equal(by['/p/prop.duf'].ok, false); assert(by['/p/prop.duf'].message.includes('did not conform'));
assert.equal(by['/p/nothing.duf'].ok, false);
assert.equal(by['/p/bad.duf'].ok, false); assert(by['/p/bad.duf'].message.includes('refused'));
assert(exited, 'DAZ Studio is told to quit');
// figure reloaded after items that changed it: pose was not left on for the next item
assert(opened.filter(p => p.endsWith('Genesis 9.duf')).length >= 4);
// apply from the panel into a running DAZ Studio
Scene.clear(); App.getContentMgr().openFile('/People/Genesis 9.duf', false); sel = nodes[0];
let msg = alApplyMod({kind:'morph', id:'head_Long', label:'Head Long', value:0.6});
assert.equal(nodes[0].morphs[1].c.v, 0.6, msg);
msg = alApplyMod({kind:'morph', id:'nope', label:'Nope'}); assert(msg.includes("has no 'nope' dial"), msg);
msg = alApplyMod({kind:'pose', path:'/p/pose.duf', label:'Pose'}); assert(msg.includes('1 bones'), msg);
console.log('PROBE MOCK PASSED');
