const M = require('./mock.js');
const fs = require('fs');
const handlers = [];
global.connect = (obj, sig, fn) => handlers.push([obj, sig, fn]);
function W(){ this.items=[]; this.currentItem=0; this.text=""; this.checked=false; }
W.prototype.insertItem=function(t){ this.items.push(t); }; W.prototype.clear=function(){ this.items=[]; };
W.prototype.setAcceptButtonText=function(){}; W.prototype.showCancelButton=function(){};
W.prototype.addWidget=function(){}; W.prototype.setPixmap=function(){};
for (const n of ["DzHGroupBox","DzVGroupBox","DzLineEdit","DzComboBox","DzCheckBox","DzListBox","DzLabel","DzPushButton","DzSpinBox"]) global[n] = W;
global.DzWidget = { AlignCenter: 0 };
global.DzPixmap = global.Pixmap = function(){ this.isNull = () => true; this.scaled = () => this; this.width=0; this.height=0; };
global.DzAppSettings = function(){ this.getIntValue=(k,d)=>d; this.getBoolValue=(k,d)=>d; this.getStringValue=(k,d)=>d;
  this.setIntValue=()=>{}; this.setBoolValue=()=>{}; this.setStringValue=()=>{}; };
global.MessageBox = { information: (m) => { console.log("MSG", m); return 0; } };
let checks = 0, fails = 0;
function ok(c, m){ checks++; if(!c){ fails++; console.log("FAIL", m);} }
global.DzBasicDialog = function(){ W.call(this);
  this.exec = () => {
    const h = (o, s) => handlers.find(x => x[0] === o && x[1].startsWith(s))[2];
    const cat = this._cat, list = this._list;
    console.log("categories in combo:", cat.items.length, cat.items.slice(0, 8));
    const shoe = cat.items.findIndex(t => t.trim() === "Wardrobe / Shoe");
    ok(shoe > 0, "shoe category present");
    cat.currentItem = shoe; h(cat, "activated")(shoe);
    console.log("shoe items:", list.items.length, list.items.slice(0, 3));
    const data = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
    const idx = data.rows.map(r => ({ category: data.cats[r[6] || 0], subtype: data.subs[r[4] || 0],
      product: data.prods[r[7] || 0], name: r[0] }));
    const nShoe = idx.filter(a => a.category === "Wardrobe/Shoe").length;
    const nWard = idx.filter(a => a.subtype === "Wardrobe").length;
    ok(list.items.length === nShoe && nShoe > 0, "shoes " + list.items.length + " vs " + nShoe);
    const wd = cat.items.indexOf("Wardrobe"); cat.currentItem = wd; h(cat, "activated")(wd);
    ok(list.items.length === nWard, "wardrobe " + list.items.length + " vs " + nWard);
    cat.currentItem = 0; h(cat, "activated")(0);
    ok(list.items.length > nWard, "any category shows more");
    // typing a product word filters through the product table
    const search = this._search, prod = idx.find(a => a.product).product, word = prod.split(" ")[0].toLowerCase();
    search.text = word; h(search, "textChanged")(word);
    const want = idx.filter(a => (a.name + " " + a.product + " " + a.subtype).toLowerCase().indexOf(word) >= 0).length;
    ok(list.items.length >= Math.min(want, 500) && list.items.length > 0 && list.items.length < idx.length,
       "search '" + word + "' " + list.items.length + " vs >= " + want);
    // the highlighted item inflates to real paths
    h(list, "highlighted")(0);
    ok(/\.duf$|\.\w+$/.test(this._info.text.split("\n")[0] + ".x") && this._info.text.indexOf("/") >= 0, "info shows a folder: " + this._info.text);
    search.text = "zzzz-nothing"; h(search, "textChanged")("zzzz-nothing");
    ok(list.items.length === 0, "nonsense search is empty");
    console.log(fails ? "BROWSER MOCK FAILED" : "BROWSER MOCK PASSED (" + checks + " checks)");
  };
};
// capture the catBox and list instances by wrapping the combo constructor order
const origCombo = global.DzComboBox; let combos = [];
global.DzComboBox = function(){ W.call(this); combos.push(this); };
Object.setPrototypeOf(global.DzComboBox.prototype, W.prototype);
const origList = global.DzListBox; let lists = [];
global.DzListBox = function(){ W.call(this); lists.push(this); };
Object.setPrototypeOf(global.DzListBox.prototype, W.prototype);
let edits = [], labels = [];
global.DzLineEdit = function(){ W.call(this); edits.push(this); };
Object.setPrototypeOf(global.DzLineEdit.prototype, W.prototype);
global.DzLabel = function(){ W.call(this); labels.push(this); };
Object.setPrototypeOf(global.DzLabel.prototype, W.prototype);
const DB = global.DzBasicDialog;
global.DzBasicDialog = function(){ DB.call(this); const self = this;
  const ex = this.exec; this.exec = () => { self._cat = combos.find(c => c.items[0] === "Any category"); self._list = lists[0];
    self._search = edits[0]; self._info = labels[1]; ex(); }; };
global.DzBasicDialog.prototype = Object.create(W.prototype);
eval(fs.readFileSync(process.argv[2], 'utf8'));
