// The "stay running" listener: renews itself, never runs twice, and can be stopped.
const fs = require('fs'); const assert = require('assert'); const M = require('./mock.js');
const [file, home] = process.argv.slice(2); const q = home + '/queue/';
const boxes = []; global.MessageBox = { information: t => boxes.push(t) };
let time = 1.8e12, steps = 0, plan = () => {}, args = [];
global.Date = class { getTime() { return time; } toISOString() { return 'T' + time; } };
global.processEvents = () => { if (++steps > 200000) throw new Error('never ends'); plan(); };
global.sleep = ms => { time += ms; };
global.getScriptFileName = () => file; global.getArguments = () => args;
const run = (f, a) => { const had = args; args = a || []; try { (0, eval)('(function(){' + fs.readFileSync(f, 'utf8') + '\n})()'); } finally { args = had; } };
global.DzScript = function () { this.loadFromFile = f => { this.f = f; return true; }; this.execute = a => { run(this.f, a); return true; }; };
const logged = () => fs.readFileSync(home + '/logs/daz.log', 'utf8');
const src = fs.readFileSync(file, 'utf8'), as = v => src.replace(/AL_VERSION = "[^"]*"/, 'AL_VERSION = "' + v + '"');
const job = n => fs.writeFileSync(q + 'daz/' + n + '.json', JSON.stringify({ asset: { type: 'daz', name: n, primary: '/lib/' + n + '.duf' }, options: {} }));
const at = list => { const t0 = time; plan = () => { while (list.length && time - t0 >= list[0][0] * 1000) list.shift()[1](); }; };

// a new version is written: it takes over without a message, loads what is sent, and one run more stops everything
fs.writeFileSync(file, as('1.0.0'));
at([[5, () => job('a')], [30, () => fs.writeFileSync(file, as('2.0.0').slice(0, -40))], [60, () => assert(!/2\.0\.0/.test(logged()))],
  [61, () => fs.writeFileSync(file, as('2.0.0'))], [100, () => { assert(/2\.0\.0 started/.test(logged())); assert.equal(boxes.length, 1); job('b'); }], [110, () => run(file)]]);
run(file);
assert.deepEqual(M.opened, ['/lib/a.duf', '/lib/b.duf']);
assert.equal(boxes.length, 2); assert(/stopped listening/.test(boxes[1]));
assert(!fs.existsSync(q + 'daz.listening') && !fs.existsSync(q + 'daz.stop'));

// a new version that does not work: the old one goes on
fs.writeFileSync(file, as('2.0.0'));
at([[5, () => fs.writeFileSync(file, 'var AL_VERSION = "3.0.0"; throw new Error("broken"); (function () {})();')], [60, () => job('c')], [70, () => fs.writeFileSync(q + 'daz.stop', '1')]]);
run(file);
assert.equal(M.opened.pop(), '/lib/c.duf'); assert.equal(logged().match(/3\.0\.0 did not start/g).length, 1);

// blocked by a window for a while, a second one was started: only that one goes on
fs.writeFileSync(file, as('4.0.0')); let second = false; M.opened.length = 0;
at([[5, () => { time += 60000; second = true; at([[5, () => job('d')], [20, () => fs.writeFileSync(q + 'daz.stop', '1')]]); run(file); }]]);
run(file);
assert(second); assert.deepEqual(M.opened, ['/lib/d.duf']); assert(/a newer one took over/.test(logged()));
console.log('LISTENER MOCK PASSED');
