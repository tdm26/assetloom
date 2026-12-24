"""DAZ compatibility & Blender transfer panel.

Pick a figure, character, clothing or hair item: the panel lists every installed morph,
material, pose, outfit and other modification that was *verified* to fit it (see
assetloom/compat.py), sorted into categories with counts, searchable, with a status beside
each option, a details pane, and an Apply button that sends the choice to DAZ Studio or,
through Diffeomorphic, to Blender. Checks inside DAZ Studio and Blender, program
detection and setup live under "Advanced".
"""
from __future__ import annotations

import html
import os
import time

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QCompleter, QDialog, QFrame,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton,
                               QSlider, QSplitter, QTextBrowser, QToolButton, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from .. import compat, compat_jobs, config, hostenv
from ..compat_store import CompatStore
from .media import fitted

STATUS_STYLE = {
    "compatible": ("\u2714 Fully compatible", "#6fcf7f"),
    "needs_dependency": ("\u2795 Needs another product", "#f0a04b"),
    "partial": ("\u25d0 Partly supported", "#e6d25a"),
    "not_transferable": ("\u2716 Can't transfer to Blender", "#9aa0a6"),
    "incompatible": ("\u2716 Not compatible", "#e06c6c"),
}
TRANSFER_TEXT = {"full": "Transfers", "partial": "Partly", "none": "DAZ only"}
EVIDENCE_TEXT = {"file": "File check", "daz": "DAZ Studio", "blender": "Blender"}
SHOW_SETS = [
    ("Ready and usable", ("compatible", "needs_dependency", "partial", "not_transferable")),
    ("Fully compatible only", ("compatible",)),
    ("Works in Blender (full or partial)", ("compatible", "partial", "needs_dependency")),
    ("Needs other products", ("needs_dependency",)),
]


class _Sig(QObject):
    done = Signal(object, object)


class _Job(QRunnable):
    def __init__(self, fn, sig, token):
        super().__init__()
        self.fn, self.sig, self.token = fn, sig, token

    def run(self):
        try:
            res = self.fn()
        except Exception as e:          # shown in the panel, never crashes the app
            import traceback
            traceback.print_exc()
            res = e
        try:
            self.sig.done.emit(self.token, res)
        except RuntimeError:
            pass                        # panel closed meanwhile


class CompatPanel(QDialog):
    def __init__(self, index, settings: dict, resource_dir: str, parent=None, row=None, preview_for=None):
        super().__init__(parent)
        self.setWindowTitle("DAZ compatibility and Blender transfer")
        self.setWindowFlag(Qt.Window, True)
        self.resize(1180, 760)
        self.index = index
        self.settings = settings
        self.resource_dir = resource_dir
        self.preview_for = preview_for          # path -> thumbnail path (from the main window)
        self.store = CompatStore()
        self.roots = compat.content_roots(index)
        self.env = {}
        self.results: list[dict] = []
        self.targets: list[dict] = []
        self.target_path = ""
        self.selected_facts = {}
        self.procs = {}                         # "daz"/"blender" -> (Popen, job)
        self.sig = _Sig()
        self.sig.done.connect(self._job_done)
        self.pool = QThreadPool.globalInstance()
        self._build()
        self.timer = QTimer(self, interval=2000, timeout=self._tick)
        self.timer.start()
        self._detect_env()
        self._fill_targets(row)
        self._maybe_index()

    # ------------------------------------------------------------ layout
    def _build(self):
        v = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("<b>Selected:</b>"))
        self.target_box = QComboBox()
        self.target_box.setEditable(True)
        self.target_box.setInsertPolicy(QComboBox.NoInsert)
        self.target_box.setMinimumWidth(420)
        self.target_box.setToolTip("A figure, character, clothing or hair item. Type to search.")
        comp = self.target_box.completer()
        comp.setFilterMode(Qt.MatchContains)
        comp.setCompletionMode(QCompleter.PopupCompletion)
        self.target_box.activated.connect(self._target_chosen)
        top.addWidget(self.target_box, 1)
        self.target_info = QLabel("")
        self.target_info.setStyleSheet("color:#aab")
        top.addWidget(self.target_info, 1)
        v.addLayout(top)

        bar = QHBoxLayout()
        self.search = QLineEdit(placeholderText="Search options (name, category, reason)...")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._fill_tree)
        bar.addWidget(self.search, 2)
        bar.addWidget(QLabel("Show:"))
        self.show_box = QComboBox()
        for label, _s in SHOW_SETS:
            self.show_box.addItem(label)
        self.show_box.currentIndexChanged.connect(self._fill_tree)
        bar.addWidget(self.show_box)
        self.index_label = QLabel("")
        self.index_label.setStyleSheet("color:#aab")
        bar.addWidget(self.index_label, 1)
        v.addLayout(bar)

        split = QSplitter(Qt.Horizontal)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(["Option", "Status", "Blender", "Checked by"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        for c in (1, 2, 3):
            self.tree.header().setSectionResizeMode(c, QHeaderView.ResizeToContents)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setUniformRowHeights(True)
        self.tree.currentItemChanged.connect(self._show_details)
        self.tree.itemDoubleClicked.connect(lambda it, _c: self._apply() if it.data(0, Qt.UserRole) else None)
        split.addWidget(self.tree)
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(6, 0, 0, 0)
        self.preview = QLabel()
        self.preview.setFixedHeight(220)
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setStyleSheet("background:#1c1d20;border-radius:6px")
        rv.addWidget(self.preview)
        self.details = QTextBrowser()
        self.details.setOpenLinks(False)
        self.details.anchorClicked.connect(self._link)
        rv.addWidget(self.details, 1)
        ap = QHBoxLayout()
        self.value_label = QLabel("Amount 100%")
        self.value = QSlider(Qt.Horizontal, minimum=0, maximum=100, value=100)
        self.value.valueChanged.connect(lambda x: self.value_label.setText("Amount %d%%" % x))
        ap.addWidget(self.value_label)
        ap.addWidget(self.value, 1)
        rv.addLayout(ap)
        ap2 = QHBoxLayout()
        ap2.addWidget(QLabel("Apply in:"))
        self.dest = QComboBox()
        self.dest.addItem("DAZ Studio", "daz")
        self.dest.addItem("Blender (Diffeomorphic)", "blender")
        self.dest.setCurrentIndex(max(0, self.dest.findData(self.settings.get("compat_apply_to", "daz"))))
        ap2.addWidget(self.dest, 1)
        self.apply_btn = QPushButton("Apply")
        self.apply_btn.setDefault(True)
        self.apply_btn.setMinimumHeight(34)
        self.apply_btn.setStyleSheet("font-weight:bold;padding:4px 22px")
        self.apply_btn.clicked.connect(self._apply)
        self.apply_btn.setEnabled(False)
        ap2.addWidget(self.apply_btn)
        rv.addLayout(ap2)
        split.addWidget(right)
        split.setSizes([700, 460])
        v.addWidget(split, 1)

        # ---- advanced, folded away
        self.adv_btn = QToolButton(text="Advanced", checkable=True)
        self.adv_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.adv_btn.setArrowType(Qt.RightArrow)
        self.adv_btn.toggled.connect(self._toggle_adv)
        v.addWidget(self.adv_btn)
        self.adv = QFrame()
        self.adv.setFrameShape(QFrame.StyledPanel)
        av = QVBoxLayout(self.adv)
        self.env_view = QLabel("Looking for DAZ Studio, Blender and Diffeomorphic...")
        self.env_view.setWordWrap(True)
        self.env_view.setTextFormat(Qt.RichText)
        av.addWidget(self.env_view)
        row1 = QHBoxLayout()
        b = QPushButton("Check in DAZ Studio (background)")
        b.setToolTip("Starts DAZ Studio without a window, loads the figure, lists the morphs DAZ attaches "
                     "and applies the options shown here, then closes.")
        b.clicked.connect(self._verify_daz)
        row1.addWidget(b)
        self.daz_btn = b
        b = QPushButton("Check transfer to Blender (background)")
        b.setToolTip("Starts a hidden Blender that imports the figure with Diffeomorphic and checks each "
                     "option really arrives (sliders move vertices, poses rotate bones, textures load).")
        b.clicked.connect(self._verify_blender)
        row1.addWidget(b)
        self.blender_btn = b
        b = QPushButton("Rescan library for compatibility")
        b.clicked.connect(lambda: self._start_index(force=True))
        row1.addWidget(b)
        b = QPushButton("Recheck")
        b.setToolTip("Recompute the verdicts for the selected item now.")
        b.clicked.connect(lambda: self._evaluate(use_cache=False))
        row1.addWidget(b)
        av.addLayout(row1)
        row2 = QHBoxLayout()
        self.add_dirs_btn = QPushButton("Add my DAZ libraries to Diffeomorphic")
        self.add_dirs_btn.clicked.connect(self._add_dirs)
        row2.addWidget(self.add_dirs_btn)
        b = QPushButton("Look again for programs")
        b.clicked.connect(self._detect_env)
        row2.addWidget(b)
        self.show_hidden = QCheckBox("Show automatic corrective morphs")
        self.show_hidden.toggled.connect(self._fill_tree)
        row2.addWidget(self.show_hidden)
        self.show_bad = QCheckBox("Also list what doesn't fit (with the reason)")
        self.show_bad.toggled.connect(self._fill_tree)
        row2.addWidget(self.show_bad)
        self.headless = QCheckBox("DAZ check without a window")
        self.headless.setChecked(bool(self.settings.get("compat_daz_headless", True)))
        self.headless.setToolTip("Uses DAZ Studio's -headless mode. Turn off if the background check never finishes.")
        row2.addWidget(self.headless)
        row2.addStretch(1)
        av.addLayout(row2)
        self.job_log = QLabel("")
        self.job_log.setWordWrap(True)
        self.job_log.setStyleSheet("color:#aab")
        av.addWidget(self.job_log)
        self.adv.setVisible(False)
        v.addWidget(self.adv)

    def _toggle_adv(self, on):
        self.adv.setVisible(on)
        self.adv_btn.setArrowType(Qt.DownArrow if on else Qt.RightArrow)

    # ------------------------------------------------------------ background helpers
    def _run(self, token, fn):
        self.pool.start(_Job(fn, self.sig, token))

    def _removed_paths(self) -> set:
        """Files of the items the user took out of their view."""
        return {os.path.normcase(r[0]) for r in self.index.conn.execute(
            "SELECT primary_path FROM assets WHERE id IN (SELECT asset_id FROM user_data WHERE hidden = 1)")}

    def _job_done(self, token, res):
        if isinstance(res, Exception):
            self.job_log.setText("Problem: %s" % res)
            if token == "eval":
                self.details.setHtml("<p>Could not check this item: %s</p>" % html.escape(str(res)))
            return
        if token == "env":
            self.env = res
            self._show_env()
        elif token == "targets":
            self._set_target_items(res)
        elif token == "eval":
            self.targets, self.selected_facts, msg, results = res
            off = self._removed_paths()
            self.results = [r for r in results if os.path.normcase(r["path"]) not in off]
            self._show_target_info(msg)
            self._fill_tree()

    # ------------------------------------------------------------ environment
    def _detect_env(self):
        roots = list(self.roots)
        settings = dict(self.settings)
        self._run("env", lambda: hostenv.detect(settings, roots))

    def _show_env(self):
        e = self.env
        if e.get("diffeo_export_script"):       # for DAZ's "Send to Blender" (.dbz fitting file)
            try:
                import json
                with open(os.path.join(config.HOME, "diffeo.json"), "w", encoding="utf-8") as fh:
                    json.dump({"export_script": e["diffeo_export_script"].replace("\\", "/"),
                               "version": e.get("diffeo_version", "")}, fh)
            except OSError:
                pass
        lines = ["<b>Programs</b>"]
        for x in e.get("ok", []):
            lines.append("<span style='color:#6fcf7f'>\u2714</span> %s" % html.escape(x))
        for x in e.get("issues", []):
            lines.append("<span style='color:#f0a04b'>\u26a0</span> %s" % html.escape(x))
        if e.get("diffeo_export_script"):
            lines.append("<span style='color:#6fcf7f'>\u2714</span> Diffeomorphic's DAZ export script found "
                         "(Send to Blender writes the .dbz fitting file with it).")
        self.env_view.setText("<br>".join(lines))
        self.add_dirs_btn.setEnabled(bool(e.get("diffeo_dir")) and bool(e.get("diffeo_missing_dirs")))
        self.daz_btn.setEnabled(bool(e.get("daz_exe")))
        self.blender_btn.setEnabled(bool(e.get("blender_exe") and e.get("diffeo_dir")))
        if e.get("issues") and not self.adv_btn.isChecked() and any("Diffeomorphic" in i for i in e["issues"]):
            self.adv_btn.setText("Advanced  \u26a0 %d setup issue(s)" % len(e["issues"]))

    def _stamp(self) -> str:
        return hostenv.env_stamp(self.env) if self.env else ""

    def _add_dirs(self):
        dirs = self.env.get("diffeo_missing_dirs") or self.roots
        if QMessageBox.question(self, "Diffeomorphic", "Add these DAZ libraries to Diffeomorphic's content "
                                "folders?\n\n%s\n\nA backup of its settings file is kept. Restart Blender afterwards."
                                % "\n".join(dirs)) != QMessageBox.Yes:
            return
        try:
            added = hostenv.add_dirs_to_diffeo(dirs)
        except OSError as e:
            QMessageBox.warning(self, "Diffeomorphic", "Could not write Diffeomorphic's settings: %s" % e)
            return
        self.job_log.setText("Added %d folder(s) to Diffeomorphic. Restart Blender to use them." % len(added))
        self._detect_env()

    # ------------------------------------------------------------ index
    def _maybe_index(self):
        last = self.store.get_env("index_stamp", 0) or 0
        if not compat_jobs.index_running(self.store) and (not self.store.count() or time.time() - last > 1800):
            self._start_index()
        self._tick()

    def _start_index(self, force=False):
        if compat_jobs.index_running(self.store):
            return
        if not self.roots:
            self.index_label.setText("No DAZ libraries found (add your DAZ library folder first).")
            return
        self.procs["index"] = (compat_jobs.start_index(self.roots, self.resource_dir), None)
        self.index_label.setText("Reading DAZ files for compatibility...")

    def _tick(self):
        prog = self.store.get_env("progress", {}) or {}
        running = compat_jobs.index_running(self.store)
        if running and prog.get("phase") in ("listing", "reading"):
            if prog.get("total"):
                self.index_label.setText("Checking new DAZ files: %d of %d" % (prog.get("done", 0), prog["total"]))
            else:
                self.index_label.setText("Listing DAZ files...")
        elif prog.get("phase") == "done":
            n = self.store.count()
            self.index_label.setText("%s DAZ files checked%s" % (
                format(n, ","), (", %d new" % prog.get("read", 0)) if prog.get("read") else ""))
            p = self.procs.pop("index", None)
            if p and self.targets:
                self._evaluate(use_cache=False)      # new files: show them
        for host in ("daz", "blender"):
            pj = self.procs.get(host)
            if pj and pj[0].poll() is not None:
                self.procs.pop(host)
                proc, job = pj
                if host == "daz":
                    r = compat_jobs.ingest_daz(self.store, job, self._engine().stamp, self._engine())
                else:
                    r = compat_jobs.ingest_blender(self.store, job, self._engine().stamp)
                self.job_log.setText(r["message"])
                self._evaluate()
            elif pj:
                self.job_log.setText("%s check running (%ds)..." % (
                    "DAZ Studio" if host == "daz" else "Blender", time.time() - pj[1]["started"]))
        if compat_jobs.ingest_apply_results(self.store, self._engine().stamp):
            self._evaluate()

    # ------------------------------------------------------------ targets
    def _fill_targets(self, row):
        self.target_box.clear()
        if row is not None and getattr(row, "primary_path", ""):
            self.target_box.addItem(row.name, row.primary_path)
        self.target_box.addItem("Loading figures...", "")
        store_path = self.store.path

        def work():
            st = CompatStore(store_path)
            try:
                out = []
                seen = set()
                for f in st.files_by_kind("figure", "character", "wearable"):
                    nodes = f.get("nodes") or []
                    if not nodes:
                        continue
                    if f["kind"] == "figure":
                        gen = ""
                        for g in st.files_by_url(nodes[0]["file"]):
                            gen = g.get("generation") or ""
                        tag = gen or "figure"
                    else:
                        tag = {"character": "character", "wearable": "clothing/hair"}[f["kind"]]
                    name = os.path.splitext(os.path.basename(f["path"]))[0]
                    key = (name.lower(), tag)
                    if key in seen:
                        continue
                    seen.add(key)
                    out.append(("%s  \u2014 %s" % (name, tag), f["path"], 0 if f["kind"] == "figure" else 1))
                out.sort(key=lambda t: (t[2], t[0].lower()))
                return out
            finally:
                st.close()
        self._run("targets", work)
        if row is not None and getattr(row, "primary_path", ""):
            self.target_box.setCurrentIndex(0)
            self._set_target(row.primary_path)

    def _set_target_items(self, items):
        keep = self.target_box.itemData(0) if self.target_box.count() and self.target_box.itemData(0) else None
        keep_text = self.target_box.itemText(0) if keep else None
        self.target_box.blockSignals(True)
        self.target_box.clear()
        if keep:
            self.target_box.addItem(keep_text, keep)
        for label, path, _k in items:
            if path != keep:
                self.target_box.addItem(label, path)
        self.target_box.setCurrentIndex(0 if self.target_box.count() else -1)
        self.target_box.blockSignals(False)
        if not keep and self.target_box.count() and not self.target_path:
            self.target_info.setText("Choose a figure, character, clothing or hair item above.")

    def _target_chosen(self, i):
        path = self.target_box.itemData(i)
        if path:
            self._set_target(path)

    def set_row(self, row):
        """Called by the main window when its selection changes while the panel is open."""
        if row is None or not getattr(row, "primary_path", ""):
            return
        if not row.primary_path.lower().endswith((".duf", ".dsf")):
            return
        if self.target_box.findData(row.primary_path) < 0:
            self.target_box.insertItem(0, row.name, row.primary_path)
        self.target_box.setCurrentIndex(self.target_box.findData(row.primary_path))
        self._set_target(row.primary_path)

    def _set_target(self, path):
        self.target_path = path
        self.tree.clear()
        self.details.setHtml("<p>Checking what fits...</p>")
        self._evaluate()

    def _engine(self):
        return compat.CompatEngine(self.store, self.roots, self._stamp())

    def _evaluate(self, use_cache=True):
        if not self.target_path:
            return
        path, roots, stamp, store_path = self.target_path, list(self.roots), self._stamp(), self.store.path

        def work():
            st = CompatStore(store_path)
            try:
                eng = compat.CompatEngine(st, roots, stamp)
                targets, facts, msg = eng.targets_for(path)
                res = eng.evaluate(targets, facts, use_cache=use_cache) if targets else []
                return targets, facts, msg, res
            finally:
                st.close()
        self._run("eval", work)

    def _show_target_info(self, msg):
        if not self.targets:
            self.target_info.setText(msg or "Nothing to show.")
            self.details.setHtml("<p>%s</p>" % html.escape(msg or ""))
            return
        t = self.targets[0]
        extra = ""
        if len(self.targets) > 1:
            extra = " + %s" % ", ".join(x.get("generation") or x.get("label", "") for x in self.targets[1:])
        kind = "worn item" if t.get("is_follower") else (t.get("generation") or "figure")
        parts = [t.get("label", "")] + ([kind] if kind != t.get("label") else [])
        self.target_info.setText("%s \u00b7 %s vertices%s" % (
            " \u00b7 ".join(parts), format(t.get("vertex_count", 0), ","), extra))

    # ------------------------------------------------------------ the list
    def _include(self):
        inc = set(SHOW_SETS[max(0, self.show_box.currentIndex())][1])
        if self.show_bad.isChecked():
            inc.add("incompatible")
        return inc

    def _fill_tree(self, *_a):
        self.tree.clear()
        if not self.results:
            if self.targets:
                self.details.setHtml("<p>No verified options yet for this item.%s</p>" % (
                    " The library is still being read; options appear as it goes." if
                    compat_jobs.index_running(self.store) else ""))
            return
        inc = self._include()
        words = [w for w in self.search.text().lower().split() if w]
        tree = compat.summarize(self.results, include=inc, show_hidden=self.show_hidden.isChecked())
        bold = QFont()
        bold.setBold(True)
        total = 0
        for group, subs in tree.items():
            g_items, g_count = [], 0
            for sub, rows in subs.items():
                if words:
                    rows = [r for r in rows if all(w in (r["label"] + " " + sub + " " + group + " " +
                                                         " ".join(r["reasons"])).lower() for w in words)]
                if not rows:
                    continue
                s = QTreeWidgetItem(["%s (%d)" % (sub, len(rows))])
                for r in rows:
                    text, col = STATUS_STYLE[r["status"]]
                    it = QTreeWidgetItem([r["label"], text, TRANSFER_TEXT.get(r["transfer"], ""),
                                          EVIDENCE_TEXT.get(r["evidence"], r["evidence"])])
                    it.setForeground(1, QBrush(QColor(col)))
                    it.setData(0, Qt.UserRole, r)
                    it.setToolTip(0, r["path"])
                    s.addChild(it)
                g_items.append(s)
                g_count += len(rows)
            if not g_items:
                continue
            g = QTreeWidgetItem(["%s (%d)" % (group, g_count)])
            g.setFont(0, bold)
            g.addChildren(g_items)
            self.tree.addTopLevelItem(g)
            g.setExpanded(bool(words) or g_count <= 40)
            for s in g_items:
                s.setExpanded(bool(words) or s.childCount() <= 12)
            total += g_count
        if not total:
            self.details.setHtml("<p>No options match.</p>")
        else:
            self.details.setHtml("<p><b>%d verified options</b> for %s. Pick one to see why it fits, "
                                 "then Apply.</p>%s" % (total, html.escape(self.targets[0].get("label", "")),
                                                         self._summary_html()))

    def _summary_html(self) -> str:
        counts = {}
        for r in self.results:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        parts = ["<li><span style='color:%s'>%s</span>: %d</li>" % (STATUS_STYLE[k][1], STATUS_STYLE[k][0], v)
                 for k, v in sorted(counts.items(), key=lambda kv: list(STATUS_STYLE).index(kv[0]))]
        return "<ul>%s</ul><p style='color:#889'>Statuses come from what the files say (their figure, vertex " \
               "count, surfaces, bones and the files they need), not from names. 'Checked by DAZ Studio' or " \
               "'Blender' means that program really loaded it (Advanced).</p>" % "".join(parts)

    # ------------------------------------------------------------ details and apply
    def _current(self):
        it = self.tree.currentItem()
        return it.data(0, Qt.UserRole) if it else None

    def _show_details(self, *_a):
        r = self._current()
        self.apply_btn.setEnabled(bool(r) and r["status"] != "incompatible")
        if not r:
            return
        is_morph = r.get("kind") in ("morph", "dial")
        self.value.setEnabled(is_morph)
        self.value_label.setEnabled(is_morph)
        text, col = STATUS_STYLE[r["status"]]
        h = ["<h3>%s</h3>" % html.escape(r["label"]),
             "<p><span style='color:%s'><b>%s</b></span> &nbsp; %s &nbsp; <span style='color:#99a'>%s \u203a %s</span></p>"
             % (col, text, html.escape(compat.TRANSFER_LABELS.get(r["transfer"], "")), html.escape(r["group"]),
                html.escape(r["sub"]))]
        h.append("<p><b>Why:</b></p><ul>%s</ul>" % "".join("<li>%s</li>" % html.escape(x) for x in r["reasons"]))
        if r.get("deps"):
            h.append("<p><b>Missing files</b> (install the product that has them):</p><ul>%s</ul>" %
                     "".join("<li><code>%s</code></li>" % html.escape(d) for d in r["deps"][:12]))
        h.append("<p style='color:#889'>%s<br><a href='reveal'>Show in Explorer</a></p>" % html.escape(r["path"]))
        self.details.setHtml("".join(h))
        pm = None
        if self.preview_for:
            p = self.preview_for(r["path"])
            if p and os.path.exists(p):
                pm = QPixmap(p)
        if pm is None:
            for ext in (".png", ".jpg", ".tip.png"):
                cand = os.path.splitext(r["path"])[0] + ext
                if os.path.exists(cand):
                    pm = QPixmap(cand)
                    break
        if pm is not None and not pm.isNull():
            self.preview.setPixmap(fitted(pm, QSize(self.preview.width(), 216), self.devicePixelRatioF(), grow=True))
        else:
            self.preview.setText("No picture")

    def _link(self, url):
        r = self._current()
        if r and url.toString() == "reveal":
            from .. import bridge
            bridge.reveal(r["path"])

    def _apply(self):
        r = self._current()
        if not r or not self.targets:
            return
        host = self.dest.currentData()
        self.settings["compat_apply_to"] = host
        try:
            config.save(self.settings)
        except OSError:
            pass
        if r["status"] == "not_transferable" and host == "blender":
            QMessageBox.information(self, "Blender", "%s works only inside DAZ Studio; Diffeomorphic can't "
                                    "bring it into Blender." % r["label"])
            return
        if r["status"] == "needs_dependency":
            if QMessageBox.question(self, "Missing files", "%s needs files that aren't installed:\n\n%s\n\n"
                                    "Apply anyway? It may load only partly." % (r["label"], "\n".join(r["deps"][:6]))) \
                    != QMessageBox.Yes:
                return
        value = self.value.value() / 100.0 if r.get("kind") in ("morph", "dial") else None
        compat_jobs.queue_apply(host, r, self.targets[0], value=value, content_dirs=self.roots,
                                figure_label=self.targets[0].get("label", ""))
        where = "DAZ Studio (run 'AssetLoom Import Queue' there, or keep the AssetLoom Listener running)" \
            if host == "daz" else "Blender (the AssetLoom add-on applies it through Diffeomorphic and reports back)"
        self.job_log.setText("Sent %s to %s." % (r["label"], where))
        par = self.parent()
        if par is not None and hasattr(par, "statusBar"):
            par.statusBar().showMessage("Sent %s to %s" % (r["label"], "DAZ Studio" if host == "daz" else "Blender"), 6000)

    # ------------------------------------------------------------ verification runs
    def _visible_results(self, limit):
        inc = {"compatible", "needs_dependency", "partial"}
        rows = [r for r in self.results if r["status"] in inc and not r.get("hidden")]
        cur = self._current()
        if cur:
            rows.sort(key=lambda r: 0 if r is cur or r["path"] == cur["path"] else 1)
        return rows[:limit]

    def _verify_daz(self):
        if not self.targets or "daz" in self.procs:
            return
        exe = self.env.get("daz_exe")
        if not exe:
            return
        self.settings["compat_daz_headless"] = self.headless.isChecked()
        rows = self._visible_results(60)
        proc, job = compat_jobs.start_daz_probe(self._engine(), self.targets[0], rows, exe, self.resource_dir,
                                                self.target_path, headless=self.headless.isChecked())
        self.procs["daz"] = (proc, job)
        self.job_log.setText("DAZ Studio is checking %d options in the background..." % len(job["items"]))

    def _verify_blender(self):
        if not self.targets or "blender" in self.procs:
            return
        exe = self.env.get("blender_exe")
        if not exe:
            return
        rows = self._visible_results(40)
        proc, job = compat_jobs.start_blender_verify(self._engine(), self.targets[0], rows, exe, self.resource_dir,
                                                     self.target_path)
        self.procs["blender"] = (proc, job)
        self.job_log.setText("Blender is importing the figure with Diffeomorphic and checking %d options..." %
                             len(job["items"]))

    def closeEvent(self, ev):
        self.timer.stop()
        super().closeEvent(ev)
