const M = require('./mock.js'); const fs=require('fs');
eval(fs.readFileSync(process.argv[2],'utf8'));   // the core, home filled in
const assert = require('assert');
// material on selected surfaces, 4K, displacement, tiles
const fig = new M.Node('Genesis 9', [new M.Mat('Torso', true), new M.Mat('Face', false)]);
M.scene.nodes.push(fig); M.scene.sel = fig;
const asset = {type:'material', name:'Bricks', maps:{basecolor:'b2.jpg', normal:'n2.png', roughness:'r2.jpg', height:'h2.png'},
  res_maps:{'2K':{basecolor:'b2.jpg'}, '4K':{basecolor:'b4.jpg', normal:'n4.png', roughness:'r4.jpg', height:'h4.png', metallic:'m4.jpg'}}};
let msg = alApply(asset, {resolution:'4K', height:'displacement', tiles:3});
console.log(msg);
const torso = fig.mats[0], face = fig.mats[1];
assert.equal(torso.props['Base Color'].map.tex, 'b4.jpg');
assert.equal(torso.props['Metallic Weight'].map.tex, 'm4.jpg');
assert.equal(torso.props['Displacement Strength'].map.tex, 'h4.png');
assert.equal(torso.props['Bump Strength'].map, null);
assert.equal(torso.props['Horizontal Tiles'].v, 3);
assert.equal(face.props['Base Color'].map, null, 'unselected surface untouched');
assert(M.opened.some(p=>p.includes('!Iray Uber Base.duf')), 'uber preset applied');
assert.equal(torso.sel, true); assert.equal(face.sel, false);   // selection restored
// all surfaces, bump
msg = alApply(asset, {target:'all', height:'bump', convertUber:false}); console.log(msg);
assert.equal(face.props['Bump Strength'].map.tex, 'h2.png');
// nothing selected
M.scene.sel = null; console.log(alApply(asset, {}));
// obj model with units + placement at selection
const prop = new M.Node('Table', [new M.Mat('Wood')]); prop.pos={x:5,y:0,z:2}; M.scene.nodes.push(prop); M.scene.sel = prop;
msg = alApply({type:'model', name:'Chair', primary:'/a/chair.glb', files:['/a/chair.glb','/a/chair.obj'], maps:{basecolor:'c.jpg'}}, {units:'m', placeAtSelection:true});
console.log(msg, M.imported.slice(-1)[0]);
const objNode = M.scene.nodes[M.scene.nodes.length-1];
assert.deepEqual(objNode.pos, {x:5,y:0,z:2});
assert(M.imported.slice(-1)[0].includes('"Scale":100'));
assert.equal(objNode.mats[0].props['Base Color'].map.tex, 'c.jpg');
// glb only -> helpful message
console.log(alApply({type:'model', name:'X', primary:'/a/x.glb', files:['/a/x.glb']}, {}));
// hdri with an environment node
const env = new M.Node('Environment Options'); env.props['Environment Map']=new (require('./mock.js').Mat)('x').props['Base Color']; env.props['Environment Map'].n='Environment Map';
M.scene.nodes.push(env); console.log(alApply({type:'hdri', name:'Sky', primary:'/a/sky.hdr'}, {}));
assert.equal(env.props['Environment Map'].v.tex, '/a/sky.hdr');
// duf
console.log(alApply({type:'daz', name:'Hero', primary:'/lib/People/Hero.duf'}, {}));
// presets need something to land on
M.scene.sel = null;
let n0 = M.opened.length;
msg = alApply({type:'daz', subtype:'Pose', name:'Sit', primary:'/lib/Sit.duf', figure:'Genesis 8 Female'}, {});
console.log(msg); assert(/Select a figure/.test(msg)); assert.equal(M.opened.length, n0, 'nothing loaded without a target');
// one figure in the scene: it is picked, and a wrong generation is mentioned
fig.kind = 'DzFigure';
msg = alApply({type:'daz', subtype:'Pose', name:'Sit', primary:'/lib/Sit.duf', figure:'Genesis 8 Female'}, {});
console.log(msg); assert.equal(M.scene.sel, fig); assert(/Applied Sit on Genesis 9/.test(msg)); assert(/made for Genesis 8 Female/.test(msg));
msg = alApply({type:'daz', subtype:'Pose', name:'Stand', primary:'/lib/Stand.duf', figure:'Genesis 9'}, {});
assert(!/Note/.test(msg), msg);
// a material preset made for one item goes on that item
const dress = new M.Node('Summer Dress', [new M.Mat('Cloth')]); dress.kind='DzFigure'; dress.follow=fig; M.scene.nodes.push(dress);
msg = alApply({type:'daz', subtype:'Material Preset', name:'Red', primary:'/lib/Red.duf', made_for:'Summer Dress', figure:'Genesis 8 Female'}, {});
console.log(msg); assert.equal(M.scene.sel, dress); assert(/on Summer Dress/.test(msg)); assert(!/Note/.test(msg));
// clothing loads even with nothing selected and two figures
const fig2 = new M.Node('Genesis 8 Female'); fig2.kind='DzFigure'; M.scene.nodes.push(fig2); M.scene.sel = null;
msg = alApply({type:'daz', subtype:'Wardrobe', name:'Coat', primary:'/lib/Coat.duf'}, {}); console.log(msg); assert(/^Loaded Coat/.test(msg));
M.scene.sel = fig;
// queue
const q = alQueueDir(); fs.mkdirSync(q, {recursive:true});
fs.writeFileSync(q+'/0001.json', JSON.stringify({asset:{type:'daz', name:'Pose', primary:'/lib/Pose.duf'}, options:{}}));
fs.writeFileSync(q+'/0002.json', '{broken');
console.log('queue done:', alProcessQueue(), fs.readdirSync(q), fs.readdirSync(q+'/failed'));
console.log('ALL DAZ MOCK CHECKS PASSED');
