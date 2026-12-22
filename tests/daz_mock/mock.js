// Minimal stand-ins for the DAZ Script objects the AssetLoom scripts use.
const fs = require('fs'); const path = require('path');
const log = []; global.print = (...a) => log.push(a.join(' '));
class Prop { constructor(n){this.n=n;this.map=null;this.v=null;} getValue(){return this.v} isMappable(){return false} getLabel(){return this.n}
  setMap(t){this.map=t} setValue(v){this.v=v} setColorValue(c){this.v=c} }
class Mat { constructor(n,sel){this.name=n;this.sel=!!sel;this.props={};
  ["Base Mixing","Base Color","Metallic Weight","Glossy Layered Weight","Glossy Roughness","Normal Map","Bump Strength","Displacement Strength","Minimum Displacement","Maximum Displacement","SubD Displacement Level","Cutout Opacity","Emission Color","Translucency Weight","Horizontal Tiles","Vertical Tiles","Glossy Reflectivity"].forEach(p=>this.props[p]=new Prop(p));}
  findProperty(n){return this.props[n]||null} getNumProperties(){return Object.keys(this.props).length} getProperty(i){return Object.values(this.props)[i]} isSelected(){return this.sel} select(b){this.sel=b} }
let idc=1;
class Node { constructor(label, mats, parent){this.label=label;this.elementID=idc++;this.mats=mats||[];this.parent=parent||null;this.pos={x:0,y:0,z:0};this.props={};this.name=label;this.kind='DzNode';this.follow=null}
  inherits(c){return c==this.kind||(c=='DzSkeleton'&&this.kind=='DzFigure')} getFollowTarget(){return this.follow} getSkeleton(){return this}
  getLabel(){return this.label} getNodeParent(){return this.parent}
  getObject(){ if(!this.mats.length) return null; const m=this.mats; return {getCurrentShape:()=>({getNumMaterials:()=>m.length,getMaterial:i=>m[i]})}; }
  getWSPos(){return this.pos} setWSPos(p){this.pos=p} findProperty(n){return this.props[n]||null} }
global.Color = function(r,g,b){this.r=r;this.g=g;this.b=b};
const scene = { nodes: [], sel: null };
global.Scene = { getPrimarySelection:()=>scene.sel, getNodeList:()=>scene.nodes.slice(), setPrimarySelection:n=>scene.sel=n };
const opened=[]; const imported=[];
global.App = {
  getImageMgr:()=>({getImage:p=>({tex:p})}),
  getContentMgr:()=>({ findFile:p=>"/lib/"+p, openFile:(p,m)=>{opened.push(p); if(p.endsWith('.duf') && !p.includes('Shader')) scene.nodes.push(new Node('Loaded')); return true;},
     importFile:p=>{imported.push(p); scene.nodes.push(new Node('Imported',[new Mat('Default')])); return true;} }),
  getImportMgr:()=>({findImporterByClassName:c=>({getDefaultOptions:s=>{}, readFile:(p,s)=>{imported.push(p+" "+JSON.stringify(s.v)); scene.nodes.push(new Node('OBJ',[new Mat('Default')])); return 0;}})}),
  getRenderMgr:()=>({getRenderElementObjects:()=>[]}),
  statusLine:()=>{}, getDocumentsPath:()=>"/home/u/Documents"
};
global.DzFileIOSettings = function(){this.v={}; this.setStringValue=(k,x)=>this.v[k]=x; this.setFloatValue=(k,x)=>this.v[k]=x; this.setIntValue=(k,x)=>this.v[k]=x;};
global.DzFile = function(p){this.p=p; this.writeLine=l=>fs.appendFileSync(p,l+'\n'); this.write=t=>fs.writeFileSync(p,t); this.exists=()=>fs.existsSync(p); this.open=(m)=>m? true : fs.existsSync(p); this.read=()=>fs.readFileSync(p,'utf8'); this.close=()=>{}};
DzFile.ReadOnly=0; DzFile.WriteOnly=2; DzFile.Append=4; DzFile.Truncate=8;
global.DzDir = function(p){this.p=p; this.mkpath=n=>fs.mkdirSync(path.join(p,n),{recursive:true}); this.exists=()=>fs.existsSync(p); this.mkpath=n=>fs.mkdirSync(path.join(p,n),{recursive:true});
  this.entryList=(f)=>fs.readdirSync(p).filter(n=>n.endsWith('.json')).sort();
  this.mkdir=n=>fs.mkdirSync(path.join(p,n),{recursive:true}); this.rename=(a,b)=>fs.renameSync(path.join(p,a),path.join(p,b)); this.remove=n=>fs.unlinkSync(path.join(p,n));};
DzDir.Files=1; DzDir.Name=1; DzDir.homePath=()=>"/home/u";
module.exports = { scene, Node, Mat, opened, imported, log };
