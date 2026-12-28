"""What the texts of the app call a menu is what the menu is called."""
import os
import pathlib
import re

import assetloom

ROOT = pathlib.Path(assetloom.__file__).parent


def test_texts_name_menus_that_exist(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    _app = QApplication.instance() or QApplication([])
    from assetloom import config
    from assetloom.ui import main_window as M
    monkeypatch.setattr(config, "HOME", str(tmp_path))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "library.sqlite"))
    monkeypatch.setattr(M.MainWindow, "first_run", lambda self: None)
    w = M.MainWindow()
    names = []

    def look(menu, path):
        for a in menu.actions():
            if a.isSeparator():
                continue
            here = path + [re.sub(r" \(.*\)", "", a.text().replace("&", "")).rstrip(".").lower()]
            names.append(" > ".join(here))
            if a.menu():
                look(a.menu(), here)
    look(w.menuBar(), [])
    texts = {}
    for f in ROOT.rglob("*.py"):
        text = re.sub(r'"\s*\n\s*"', "", f.read_text(encoding="utf-8")).replace("&gt;", ">")
        for m in re.finditer(r"\b(File|Tools|Create|Online|Help) > ([^\"'<\n]+)", text):
            texts[m.group(0).lower()] = f.name
    assert len(texts) > 10
    wrong = {}
    for t, f in texts.items():
        if t.startswith("file > import;"):                      # DAZ Studio's own menu
            continue
        if not any(t.startswith(n) or n.startswith(t.rstrip(" .)")) for n in names if n.count(" > ")):
            wrong[t] = f
    assert not wrong, wrong
    w.close()
