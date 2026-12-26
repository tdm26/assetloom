"""A search while another part of AssetLoom adds an index to the database."""
import sqlite3
import threading
import time

from assetloom.db import Index


def test_a_search_survives_a_new_index(tmp_path):
    p = str(tmp_path / "l.sqlite")
    Index(p).conn.close()
    stop, wrong, n = threading.Event(), [], 0

    def change():
        c = sqlite3.connect(p, timeout=30)
        while not stop.is_set():
            c.execute("CREATE INDEX IF NOT EXISTS zz ON assets(name)")
            c.commit()
            c.execute("DROP INDEX zz")
            c.commit()
            time.sleep(.0005)
        c.close()
    t = threading.Thread(target=change)
    t.start()
    try:
        end = time.time() + 3
        ix = Index(p)
        while time.time() < end:
            try:            # the table of words is opened again after every change
                ix.conn.execute("SELECT id FROM assets_fts WHERE assets_fts MATCH 'gala'").fetchall()
                n += 1
            except sqlite3.OperationalError as exc:
                wrong.append(str(exc))
    finally:
        stop.set()
        t.join()
    assert not wrong and n > 100
