"""Check how well AssetLoom understands a DAZ library, without touching your AssetLoom index.

    python -m assetloom.dazreport "D:/My DAZ 3D Library" [more folders] [--html report.html]
    (or Tools > DAZ Studio > DAZ library report in the app)

Prints how many items were found, how many have product info (.dsx) and a known figure,
the category and figure breakdown, items with no thumbnail, and samples of items it
could not classify, so gaps can be fixed before you rely on the filters.
"""
from __future__ import annotations

import os
import random
import sys
import time
from collections import Counter

from assetloom.scanner import scan_root


def pct(a, b):
    return "%5.1f%%" % (100.0 * a / b) if b else "   - "


def report(roots):
    lines = []
    out = lines.append
    allx = []
    for root in roots:
        t = time.time()
        assets = scan_root(root)
        out("Scanned %s in %.1fs: %d assets" % (root, time.time() - t, len(assets)))
        allx += assets
    daz = [a for a in allx if a.type == "daz"]
    n = len(daz)
    out("")
    out("DAZ items (.duf):           %d" % n)
    out("  with product info (.dsx): %d  %s" % (sum(1 for a in daz if a.meta.get("product")), pct(sum(1 for a in daz if a.meta.get("product")), n)))
    out("  with a known figure:      %d  %s" % (sum(1 for a in daz if a.meta.get("figure")), pct(sum(1 for a in daz if a.meta.get("figure")), n)))
    out("  with a thumbnail:         %d  %s" % (sum(1 for a in daz if a.preview), pct(sum(1 for a in daz if a.preview), n)))
    for label, key in (("in Smart Content:        ", "smart"), ("made for one item:      ", "fits_item"),
                       ("with a preview clip:    ", "clip")):
        k = sum(1 for a in daz if a.meta.get(key))
        out("  %s  %d  %s" % (label, k, pct(k, n)))
    out("  with a large .tip.png:    %d  %s" % (sum(1 for a in daz if (a.preview or "").endswith(".tip.png")), pct(sum(1 for a in daz if (a.preview or "").endswith(".tip.png")), n)))
    out("  Daz Connect products:     %d" % sum(1 for a in daz if "Connect" in a.meta.get("store", "")))
    out("  products:                 %d" % len({a.meta.get("product") for a in daz if a.meta.get("product")}))
    out("")
    out("Categories:")
    for k, v in Counter(a.subtype or "?" for a in daz).most_common():
        out("  %-24s %6d" % (k, v))
    out("")
    out("Figures:")
    for k, v in Counter(a.meta.get("figure") or "(unknown)" for a in daz).most_common():
        out("  %-24s %6d" % (k, v))
    out("")
    out("Stores:")
    for k, v in Counter(a.meta.get("store") or "(no product info)" for a in daz).most_common(10):
        out("  %-24s %6d" % (k, v))
    other = Counter(a.type for a in allx if a.type != "daz")
    if other:
        out("")
        out("Other assets: " + ", ".join("%s %d" % kv for kv in other.most_common()))
    unk = [a for a in daz if a.subtype in ("DAZ Asset", "", None)]
    if unk:
        out("")
        out("Samples AssetLoom could not categorise (%d):" % len(unk))
        for a in random.sample(unk, min(15, len(unk))):
            out("  " + a.primary)
    nofig = [a for a in daz if not a.meta.get("figure") and a.subtype not in ("Prop", "Environment", "Light", "Camera", "Render Settings", "Scene")]
    if nofig:
        out("")
        out("Samples with no figure (%d, props and scenes left out):" % len(nofig))
        for a in random.sample(nofig, min(15, len(nofig))):
            out("  " + a.primary)
    return "\n".join(lines)


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        sys.exit(1)
    text = report(args)
    print(text)
    if "--html" in sys.argv:
        i = sys.argv.index("--html")
        dest = sys.argv[i + 1] if i + 1 < len(sys.argv) else "daz_report.html"
        import html
        with open(dest, "w", encoding="utf-8") as fh:
            fh.write("<pre>%s</pre>" % html.escape(text))
        print("\nWrote", dest)
