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
// ---- an item with its styles in one job
{
  const cm = App.getContentMgr;
  const files = {};       // file -> nodes it adds
  App.getContentMgr = () => ({ openFile: (p) => { M.opened.push(p); applied.push([p, M.scene.sel && M.scene.sel.name, M.scene.sel]);
    if (p.indexOf('gone') >= 0) return false;
    (files[p] || []).forEach(n => { const x = new M.Node(n); x.kind = 'DzFigure'; x.follow = M.scene.sel; x.setLabel = l => x.label = l;
      x.setVisible = v => x.hidden = !v; M.scene.nodes.push(x); }); return true; }, findFile: () => '' });
  Scene.selectAllNodes = () => {};
  let applied = [];
  files['/l/Pants.duf'] = ['Pants_6076'];
  const g9 = new M.Node('Genesis9'); g9.kind = 'DzFigure';
  const mat = (n) => ({ asset: { type: 'daz', name: n, primary: '/l/' + n + '.duf' }, nodes: ['Pants_6076'] });
  const set = (looks, o) => Object.assign({ bases: [{ type: 'daz', subtype: 'Wardrobe', name: 'Pants', primary: '/l/Pants.duf' }],
    nodes: ['Pants_6076'], dirs: ['/data/v/p/pants'], figure: false, looks: looks }, o || {});
  // not in the scene: loaded first, on the figure, then the colour goes on it
  M.scene.nodes = [g9]; M.scene.sel = null;
  let m = alLoadSet(set([[mat('Red'), mat('Opacity')]])); console.log(m);
  assert.deepEqual(applied.map(a => a.slice(0, 2)), [['/l/Pants.duf', 'Genesis9'], ['/l/Red.duf', 'Pants_6076'], ['/l/Opacity.duf', 'Pants_6076']]);
  assert(/^Loaded Pants; applied Red, Opacity\./.test(m));
  // there already: not loaded again, even when the figure is what is selected
  applied = []; M.scene.sel = g9; m = alLoadSet(set([[mat('Blue')]])); console.log(m);
  assert.deepEqual(applied.map(a => a.slice(0, 2)), [['/l/Blue.duf', 'Pants_6076']]); assert.equal(M.scene.nodes.length, 2);
  // a pair: both are loaded and coloured; when one is worn already, that one changes and nothing is added
  files['/l/EarL.duf'] = ['Ear_L']; files['/l/EarR.duf'] = ['Ear_R'];
  const pair = set([[Object.assign(mat('Gold'), { nodes: ['Ear_L', 'Ear_R'] })]], { any: true, nodes: ['Ear_L', 'Ear_R'], dirs: [],
    bases: ['EarL', 'EarR'].map(n => ({ type: 'daz', subtype: 'Wardrobe', name: n, primary: '/l/' + n + '.duf' })) });
  M.scene.nodes = [g9]; M.scene.sel = null; applied = []; m = alLoadSet(pair); console.log(m);
  assert.deepEqual(applied.map(a => a[0]), ['/l/EarL.duf', '/l/EarR.duf', '/l/Gold.duf']); assert.equal(M.scene.nodes.length, 3);
  M.scene.nodes = [g9, M.scene.nodes[2]]; M.scene.sel = null; applied = []; alLoadSet(pair);
  assert.deepEqual(applied.map(a => a.slice(0, 2)), [['/l/Gold.duf', 'Ear_R']]);
  M.scene.nodes = [g9]; M.scene.sel = null;
  // colours of a part that is joined to the person: the part is loaded, the colour goes on the person
  M.scene.nodes = [g9]; M.scene.sel = null; applied = [];
  alLoadSet(set([[Object.assign(mat('Pale'), { root: true, nodes: [], surfaces: ['Pants_Skin'] })]]));
  assert.deepEqual(applied.map(a => a.slice(0, 2)), [['/l/Pants.duf', 'Genesis9'], ['/l/Pale.duf', 'Genesis9']]);
  M.scene.sel = g9;
  // an item of the same name from another product is not it
  M.scene.nodes[1].getAssetUri = () => '/data/other/x/pants/p.dsf#a';
  applied = []; alLoadSet(set([[mat('Blue')]])); assert.equal(applied[0][0], '/l/Pants.duf');
  // a copy for each colour; copies after the first are hidden
  M.scene.nodes = [g9]; M.scene.sel = g9; applied = [];
  m = alLoadSet(set([[mat('Red')], [mat('Blue')]])); console.log(m);
  assert.equal(M.scene.nodes.length, 3); assert(!M.scene.nodes[1].hidden && M.scene.nodes[2].hidden);
  assert.equal(M.scene.nodes[2].label, 'Pants_6076 - Blue'); assert.equal(applied[3][2], M.scene.nodes[2]);
  assert.equal(applied[2][1], 'Genesis9', 'the second copy is fitted to the figure too');
  // the item can't be loaded: its colour is not applied to anything else
  M.scene.nodes = [g9]; M.scene.sel = g9; applied = [];
  m = alLoadSet(set([[mat('Red')]], { bases: [{ type: 'daz', name: 'Pants', primary: '/l/gone.duf' }] })); console.log(m);
  assert.equal(applied.length, 1); assert(/Could not load Pants/.test(m));
  // item not known: only what is in the scene by name, or selected by the user
  M.scene.sel = null; applied = []; m = alLoadSet({ bases: [], nodes: [], dirs: [], looks: [[mat('Red')]] }); console.log(m);
  assert.equal(applied.length, 0); assert(/^Not applied/.test(m));
  // skin: the figure in the scene is used, another generation is not
  const skin = (n) => ({ bases: [{ type: 'daz', subtype: 'Figure', name: n, primary: '/l/fig.duf' }], nodes: [n], dirs: [], figure: true,
    looks: [[{ asset: { name: 'Skin', primary: '/l/Skin.duf' }, nodes: [n] }]] });
  files['/l/fig.duf'] = ['Genesis8Female'];
  M.scene.sel = null; applied = []; alLoadSet(skin('Genesis9')); assert.deepEqual(applied.map(a => a.slice(0, 2)), [['/l/Skin.duf', 'Genesis9']]);
  applied = []; alLoadSet(skin('Genesis8Female')); assert.deepEqual(applied.map(a => a.slice(0, 2)), [['/l/fig.duf', null], ['/l/Skin.duf', 'Genesis8Female']]);
  // Genesis 9 pants whose style still names the Genesis 8 ones: found by product and surfaces
  const p9 = new M.Node('Pants G9_34', [new M.Mat('Metal'), new M.Mat('Fabric')]); p9.kind = 'DzFigure'; p9.follow = g9;
  p9.getAssetUri = () => '/data/V/P/Pants%20G9/p.dsf#a';
  const coat = new M.Node('Coat', [new M.Mat('Metal')]); coat.kind = 'DzFigure'; coat.follow = g9;
  const style = [[{ asset: { type: 'daz', name: 'Style03', primary: '/l/Style03.duf' }, nodes: ['Pants_6076'], surfaces: ['Fabric', 'Metal'] }]];
  M.scene.nodes = [g9, coat, p9]; M.scene.sel = g9; applied = [];
  m = alLoadSet(set(style)); console.log(m);
  assert.deepEqual(applied.map(a => a.slice(0, 2)), [['/l/Style03.duf', 'Pants G9_34']]); assert.equal(M.scene.sel, g9, 'your selection is kept');
  // the preset did nothing: that is said, not hidden behind "applied"
  assert(/Nothing changed for Style03/.test(m), m);
  // a pose changes no surface: nothing to say about that
  const posed = JSON.parse(JSON.stringify(style)); posed[0][0].pose = true;
  assert(!/Nothing changed/.test(alLoadSet(set(posed))));
  // TDM, 2026-12-22: the pants were added again, so two pairs sit on the figure; every click must show
  const p10 = new M.Node('Pants G9_34', [new M.Mat('Metal'), new M.Mat('Fabric')]); p10.kind = 'DzFigure'; p10.follow = p9; p10.getAssetUri = p9.getAssetUri;
  const g9set = (n) => set([[{ asset: { type: 'daz', name: n, primary: n }, nodes: ['Pants G9_34'], surfaces: ['Fabric', 'Metal'] }]], { nodes: ['Pants G9_34'], dirs: ['/data/v/p/pants g9'] });
  App.getContentMgr = () => ({ openFile: (p) => { M.scene.sel.mats[1].props['Base Color'].setValue(p); return true; }, findFile: () => '' });
  M.scene.nodes = [g9, coat, p9, p10];
  const look = (n) => n.mats[1].props['Base Color'].v;
  for (const [style, chosen] of [['S2', g9], ['S3', p9], ['S2', p10], ['S3', null], ['S1', coat]]) {
    M.scene.sel = chosen; m = alLoadSet(g9set(style));
    assert.equal(look(p9), style); assert.equal(look(p10), style); assert(/2 times, all changed/.test(m), m); assert(!/Nothing changed/.test(m), m);
  }
  // a hidden copy is left alone, unless it is the one selected
  p10.isVisible = () => false; M.scene.sel = g9; alLoadSet(g9set('S5')); assert.equal(look(p9), 'S5'); assert.notEqual(look(p10), 'S5');
  M.scene.sel = p10; alLoadSet(g9set('S6')); assert.equal(look(p9), 'S5'); assert.equal(look(p10), 'S6');
  // two of the same thing that nobody wears: only the selected one
  const t1 = new M.Node('Pants G9_34', p9.mats.map(x => new M.Mat(x.name))), t2 = new M.Node('Pants G9_34', p9.mats.map(x => new M.Mat(x.name)));
  t1.getAssetUri = t2.getAssetUri = p9.getAssetUri; M.scene.nodes = [t1, t2]; M.scene.sel = t2; alLoadSet(g9set('S7')); assert.equal(look(t1), null); assert.equal(look(t2), 'S7');
  // clothing added while the pants are selected is fitted to the person, not to the pants
  let onto = null; App.getContentMgr = () => ({ openFile: () => { onto = M.scene.sel; return true; }, findFile: () => '' });
  M.scene.nodes = [g9, p9]; M.scene.sel = p9; alApply({ type: 'daz', subtype: 'Wardrobe', name: 'Coat', primary: '/l/Coat.duf' }, {}); assert.equal(onto, g9);
  // no person in the scene: hair is not fitted to the earrings, whether they are selected or not
  const ring = new M.Node('Hoops'); ring.kind = 'DzFigure'; M.scene.nodes = [ring];
  const hair = { type: 'daz', subtype: 'Hair', name: 'Gabri', primary: '/l/Gabri.duf', figure: 'Genesis 9' };
  for (const chosen of [ring, null]) {
    onto = 1; M.scene.sel = chosen; m = alApply(hair, {}); assert.equal(onto, null); assert(/no person/.test(m), m);
    onto = 1; M.scene.sel = chosen; alLoadSet(set([[]], { bases: [hair], nodes: ['Gabri'] })); assert.equal(onto, null);
  }
  M.scene.nodes = [ring, g9]; M.scene.sel = ring; alApply(hair, {}); assert.equal(onto, g9);
  // clothing made for another figure (TDM, 2026-12-25): DAZ Studio would ask which one and wait. It is loaded on its
  // own, then fitted with that figure's clone shape already chosen
  {
    const cl = (names) => ({ getNumModifiers: () => names.length, getModifier: i => ({ name: names[i] }) });
    const eva = new M.Node('Genesis 9'); eva.kind = 'DzFigure'; eva.getObject = () => cl(['Other', 'CloneGenesis2Female', 'CloneGenesis8Male', 'CloneGenesis8Female']);
    const calls = []; let worn = [], made = [], works = true;
    global.DzTransferUtility = function () {
      for (const k of ['Source', 'SourceBaseMorph', 'Target', 'TransferBinding', 'AdjustTargetBase', 'FitToFigure', 'ParentToFigure', 'AddSmoothModifier']) this['set' + k] = v => { this[k] = v; };
      this.doTransfer = () => { calls.push(this); if (works) this.Target.follow = this.Source; return works; };
    };
    Scene.removeNode = n => { M.scene.nodes = M.scene.nodes.filter(x => x != n); };
    App.getContentMgr = () => ({ openFile: () => { worn.push(M.scene.sel); for (const k of made) { const x = new M.Node('Top'); x.kind = k; if (k == 'DzFigure') x.getObject = () => ({}); M.scene.nodes.push(x); } return true; }, findFile: () => '' });
    const top = (figure, name) => ({ type: 'daz', subtype: 'Wardrobe', name: name || 'Hx Top', primary: '/l/Top.duf', figure });
    const go = (figure) => { worn = []; calls.length = 0; M.scene.nodes = [ring, eva]; M.scene.sel = eva; return alApply(top(figure), {}); };
    made = ['DzFigure', 'DzFigure'];
    m = go('Genesis 8 Female'); console.log(m); assert.deepEqual(worn, [null]); assert.equal(calls.length, 2);
    assert(calls.every(u => u.Source == eva && u.SourceBaseMorph.name == 'CloneGenesis8Female' && u.FitToFigure)); assert(/now fitted to Genesis 9/.test(m)); assert.equal(M.scene.sel, eva);
    go('Genesis 8.1 Male'); assert.equal(calls[0].SourceBaseMorph.name, 'CloneGenesis8Male');
    go('Genesis 8'); assert.equal(calls[0].SourceBaseMorph.name, 'CloneGenesis8Female');
    go('Genesis 9'); assert.deepEqual(worn, [eva]); assert.equal(calls.length, 0);                 // its own: as always
    m = go('Genesis 3 Male'); console.log(m); assert.equal(calls.length, 0); assert.deepEqual(worn, [null]); assert(/could not be fitted/.test(m));
    works = false; m = go('Genesis 8 Female'); assert(/could not be fitted/.test(m), m); works = true;
    made = ['DzNode']; m = go('Genesis 8 Female'); console.log(m); assert.deepEqual(worn, [null, eva]); assert.equal(M.scene.nodes.length, 3);   // a hat hangs on the head
    // sent together with a color: the same way, and the color goes on it
    made = ['DzFigure']; worn = []; calls.length = 0; M.scene.nodes = [eva]; M.scene.sel = eva;
    m = alLoadSet(set([[{ asset: { type: 'daz', name: 'Red', primary: '/l/Red.duf' }, nodes: ['Top'], surfaces: [] }]], { bases: [top('Genesis 8 Female')], nodes: ['Top'] }));
    console.log(m); assert.equal(calls.length, 1); assert.equal(worn[0], null); assert.equal(worn[1].name, 'Top');
  }
  M.scene.nodes = [g9, coat, p9]; M.scene.sel = g9;
  App.getContentMgr = () => ({ openFile: () => { M.scene.sel.mats[1].props['Base Color'].setValue('new'); return true; }, findFile: () => '' });
  m = alLoadSet(set(style)); assert(!/Nothing changed/.test(m), m);
  // the same pants on two people: only the selected person's change
  const eve = new M.Node('Genesis 9'); eve.kind = 'DzFigure'; const mk = (who) => { const x = new M.Node('Pants_6076', [new M.Mat('Metal'), new M.Mat('Fabric')]); x.kind = 'DzFigure'; x.follow = who; return x; };
  const pa = mk(g9), pb = mk(eve); M.scene.nodes = [g9, eve, pa, pb]; M.scene.sel = eve;
  alLoadSet(set(style)); assert.equal(pb.mats[1].props['Base Color'].v, 'new'); assert.equal(pa.mats[1].props['Base Color'].v, null);
  // a lighter copy in the scene gets the color with the smaller pictures, the original gets the color itself
  { const opened = [], was = App.getContentMgr; App.getContentMgr = () => ({ openFile: (p) => { opened.push(p); return true; }, findFile: () => '' });
    const lights = [[{ asset: { type: 'daz', name: 'Red', primary: '/l/Red.duf' }, nodes: ['Pants_6076'], light: { '2K': '/l/2K/Red.duf' } }]];
    const wear = (file) => { const x = mk(g9), c = x.mats[1].props['Base Color']; c.isMappable = () => true; c.getMapValue = () => ({ getFilename: () => file });
      M.scene.nodes = [g9, x]; M.scene.sel = g9; alLoadSet(set(lights)); return opened.pop(); };
    assert.equal(wear('E:/Lib/Runtime/Textures/AssetLoom/Lighter/2K/V/a.jpg'), '/l/2K/Red.duf');
    assert.equal(wear('E:/Lib/Runtime/Textures/AssetLoom/Lighter/1K/V/a.jpg'), '/l/Red.duf');
    assert.equal(wear('E:/Lib/Runtime/Textures/V/a.jpg'), '/l/Red.duf'); App.getContentMgr = was; }
  // a whole outfit beside someone who is there already: the new person is dressed, also after a chair was loaded
  { const was = App.getContentMgr, on = {}, old = new M.Node('Genesis 9'); old.kind = 'DzFigure'; M.scene.nodes = [old]; M.scene.sel = old;
    App.getContentMgr = () => ({ findFile: () => '', openFile: (p) => { const n = p.match(/(\w+)\.duf/)[1], x = new M.Node(n == 'Ann' ? 'Genesis 9' : n); on[n] = M.scene.sel;
      if (n == 'Ann') { const eyes = new M.Node('Genesis 9 Eyes'); eyes.kind = 'DzFigure'; eyes.follow = x; M.scene.nodes.push(eyes); }
      if (n != 'Chair') { x.kind = 'DzFigure'; } if (n != 'Ann' && n != 'Chair') { x.follow = M.scene.sel; } M.scene.nodes.push(x); return true; } });
    const q = alQueueDir(), send = (kinds) => { fs.mkdirSync(q, { recursive: true }); kinds.forEach(([sub, n], i) => fs.writeFileSync(q + '/' + i + '.json',
      JSON.stringify({ asset: { type: 'daz', subtype: sub, name: n, primary: '/l/' + n + '.duf', figure: 'Genesis 9' }, options: {} }))); alProcessQueue(); };
    send([['Character', 'Ann'], ['Hair', 'Bob'], ['Prop', 'Chair'], ['Wardrobe', 'Coat']]);
    const ann = M.scene.nodes.find(n => n.label == 'Genesis 9' && n != old); assert.equal(on.Bob, ann); assert.equal(on.Coat, ann);
    // a minute later, with only the chair selected, it is asked again who is meant
    alDressing.time -= 61000; M.scene.sel = M.scene.nodes.find(n => n.label == 'Chair'); send([['Wardrobe', 'Coat']]); assert.equal(on.Coat, null);
    App.getContentMgr = was; }
  // shells all have the same name: the label tells them apart
  const shell = (label) => { const x = new M.Node(label, [new M.Mat('Legs'), new M.Mat('Torso')]); x.name = 'Geometry Shell 1'; x.follow = g9; return x; };
  const b1 = shell('Bandage 01 Legs'), b2 = shell('Bandage 02 Legs (2)'); M.scene.nodes = [g9, b1, b2]; M.scene.sel = g9;
  m = alLoadSet({ bases: [{ type: 'daz', name: 'BA Bandage 02 Legs', primary: '/l/BA2.duf' }], nodes: ['Bandage 02 Legs'], dirs: [], figure: false,
    looks: [[{ asset: { name: 'L 05', primary: '/l/L05.duf' }, nodes: ['Bandage 02 Legs'], surfaces: ['Legs'] }]] }); console.log(m);
  assert.equal(M.scene.nodes.length, 3); assert.equal(b2.mats[1].props['Base Color'].v, 'new'); assert.equal(b1.mats[1].props['Base Color'].v, null);
  // a material on its own with the person selected goes on what they wear, or says why not
  const file = require('os').tmpdir() + '/al_style.duf'; fs.writeFileSync(file, JSON.stringify({ scene: { materials: [{ groups: ['Fabric'] }] } }));
  const body = new M.Node('Genesis9', [new M.Mat('Torso')]); body.kind = 'DzFigure'; pa.follow = body;
  M.scene.nodes = [body, pa]; M.scene.sel = body; const one = { type: 'daz', subtype: 'Material Preset', name: 'S', primary: file };
  m = alApply(one, {}); console.log(m); assert(/^Applied S on Pants_6076/.test(m)); assert.equal(pa.mats[1].props['Base Color'].v, 'new');
  M.scene.nodes = [body]; M.scene.sel = body; m = alApply(one, {}); console.log(m); assert(/^Not applied/.test(m)); assert.equal(body.mats[0].props['Base Color'].v, null);
  App.getContentMgr = cm;
}
// clothing with a shape for the very pose takes it, and gives it up when the next pose has none
{
  const dir = require('os').tmpdir() + '/al_drape_' + process.pid, was = App.getContentMgr, opened = []; fs.mkdirSync(dir, { recursive: true });
  for (const f of ['Sit.duf', 'RQ Sit.duf', 'RQ Sit.M.duf', 'Hand.duf', 'Walk.duf']) fs.writeFileSync(dir + '/' + f, '{}');
  let angle = 0; const turn = { getValue: () => angle }, zero = { getValue: () => 0 };
  const bone = { name: 'lThighBend', getXRotControl: () => turn, getYRotControl: () => zero, getZRotControl: () => zero };
  const uri = f => () => ({ toString: () => 'daz:' + encodeURI(f) });
  const p = new M.Node('Genesis 8 Female'); p.kind = 'DzFigure'; p.getNumBones = () => 1; p.getBone = () => bone;
  const dress = new M.Node('Dress'), hat = new M.Node('Hat'), v = { 'Sit.M': 0, 'Bend.M': 0 }; dress.follow = p; hat.follow = p; dress.getAssetUri = uri('/data/V/My Dress/Dress.dsf');
  const mods = Object.keys(v).map(k => ({ name: k, getValueChannel: () => ({ setValue: x => { v[k] = x; } }) }));
  dress.getObject = () => ({ getNumModifiers: () => 2, getModifier: i => mods[i] }); hat.getObject = () => null;
  App.getContentMgr = () => ({ findFile: () => '', openFile: f => { opened.push([f.split('/').pop(), M.scene.sel]);
    if (/M\.duf$/.test(f)) v['Sit.M'] = 1; else if (!/Hand/.test(f)) angle++; return true; } });
  const pose = n => alLoadDaz({ type: 'daz', subtype: 'Pose', name: n, primary: dir + '/' + n + '.duf', figure: 'Genesis 8 Female',
    ...(n == 'RQ Sit' ? { shape: { file: dir + '/RQ Sit.M.duf', on: ['/data/v/my dress/dress.dsf'] } } : {}) });
  M.scene.nodes = [p, hat, dress]; M.scene.sel = p;
  assert(!/shape/.test(pose('Sit'))); assert.equal(v['Sit.M'], 0);
  let said = pose('RQ Sit'); console.log(said); assert(/Dress took the shape/.test(said)); assert.deepEqual(opened.pop(), ['RQ Sit.M.duf', dress]); assert.equal(M.scene.sel, p);
  assert(!/shape/.test(pose('Hand'))); assert.equal(v['Sit.M'], 1);
  assert(/normal shape/.test(pose('Walk'))); assert.equal(v['Sit.M'], 0);
  dress.getAssetUri = uri('/data/V/Other/Dress.dsf'); assert(!/shape that/.test(pose('RQ Sit'))); assert.equal(v['Sit.M'], 0);     // another outfit
  App.getContentMgr = was; fs.rmSync(dir, { recursive: true });
}
// the view is nudged after a send, so DAZ Studio 6 draws the new look
{
  const cam = new M.Node('Perspective View'); cam.pos = { x: 5, y: 6, z: 7 }; const moves = []; let user = null;
  cam.setWSPos = p => { cam.pos = { x: p.x, y: p.y, z: p.z }; moves.push(p.x); };
  global.DzVec3 = function (x, y, z) { this.x = x; this.y = y; this.z = z; };
  global.MainWindow = { getViewportMgr: () => ({ getActiveViewport: () => ({ get3DViewport: () => ({ getCamera: () => cam }) }) }) };
  global.processEvents = () => { if (user) { cam.pos = user; user = null; } }; global.sleep = () => {}; let time = 0; Scene.getTime = () => time;
  assert.equal(alRefreshView(), true); assert.deepEqual(moves, [5.01, 5]); assert.deepEqual(cam.pos, { x: 5, y: 6, z: 7 });
  user = { x: 50, y: 6, z: 7 }; alRefreshView(); assert.equal(cam.pos.x, 50);       // you are turning the view: it is left alone
  const had = M.scene.nodes; M.scene.nodes = [cam]; time = 160; moves.length = 0;
  assert.equal(alRefreshView(), false); assert.equal(moves.length, 0);              // no key on an animated scene camera
  time = 0; assert.equal(alRefreshView(), true); M.scene.nodes = had; moves.length = 0; global.viewMoves = moves;
}
// queue
const q = alQueueDir(); fs.mkdirSync(q, {recursive:true});
fs.writeFileSync(q+'/0001.json', JSON.stringify({asset:{type:'daz', name:'Pose', primary:'/lib/Pose.duf'}, options:{}}));
fs.writeFileSync(q+'/0002.json', '{broken');
console.log('queue done:', alProcessQueue(), fs.readdirSync(q), fs.readdirSync(q+'/failed'));
assert.equal(viewMoves.length, 2);
// a job that made DAZ Studio hang goes to "failed" instead of being loaded again
fs.rmSync(q, {recursive:true}); fs.mkdirSync(q);
for (const f of ['1.json', '2.json']) fs.writeFileSync(q+'/'+f, JSON.stringify({asset:{type:'daz', name:f, primary:'/lib/'+f+'.duf'}, options:{}}));
fs.writeFileSync(q+'.working', '1.json'); M.opened.length = 0;
assert.equal(alProcessQueue(), 1); assert.deepEqual(M.opened, ['/lib/2.json.duf']);
assert.deepEqual(fs.readdirSync(q+'/failed'), ['1.json']); assert(!fs.existsSync(q+'.working'));
console.log('ALL DAZ MOCK CHECKS PASSED');
