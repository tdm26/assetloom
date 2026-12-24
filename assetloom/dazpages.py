"""Product pages of DAZ's own characters and morph sets in the DAZ store, by name.

Only addresses that were seen, on DAZ's own lists of core figures (forum threads "Genesis 8 Core Figure
List" and "List of G9 Core Figures") or in the store itself. They can't be made from the name: it is
victoria-8-1 but kiko-81, leona-9 but michael-9-hd."""
from __future__ import annotations

import re

_G8 = """
juan-carlos topsy drutherson niko millawa kjaer freja khemsit twosret sukai holt tara honni celani kwan kayo
scar ashan angharad daisy underbelly sahira aubrey valentino alawa dasan josephene jonathan nida leroy dain cj
tristan rynne darcy robyn jenni leisa yuzuru teen-raven silas babina diego gabriela kanade teen-jane ellithia
elios kala sanjay tika mr-woo mrs-chow bridget landon tasha sydney christian nix eva lee mei-lin vladimir gia
the-brute latonya toon-dwayne zelara mabel teen-kaylee the-girl floyd mika edie penny ollie aiko edward
alexandra karyssa owen sakura charlotte darius monique lucas stephanie teen-josie michael olympia victoria
""".split()
_G9 = """
josie pixie ally calypso kara sophia john hanako cheyenne neanderthal harlow zahara tabitha lianna wagner
wukong thomas kaede toshi vicky mikey lycan ashley mateo sylvia astaroth lucas elena cecelia charlie willow
chloe lyna xiao julian centaur lauryn ava brianna calum madison asha bishop audrey carter kayla valenia jaewon
haerin leona
""".split()
_G9_HD = """
victoria michael minerva nikolai ivar freja angela thimor joan genghis-khan xiu-lin julia lawrence kiri nathan
kala olympia olivia van-helsing julius mira amelia karmen zack dain death wang maryam chert-the-troll
gren-the-troll snow-queen jennie walter xola tara kai koa
""".split()
_OTHER = ("victoria-8-1", "kiko-81", "genesis-8-female-body-morphs", "genesis-8-female-head-morphs",
          "genesis-8-male-body-morphs", "genesis-8-male-head-morphs") + tuple("touchable-" + n for n in (
              "lynna pina adeline kinley savanna heidi reine nomi lana skyla nyo lyall alma cutie wild-wind "
              "wind-warrior short-hair classic-long classic-long-curly").split())


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


_PAGES = {_key(s): s for s in [n + "-8" for n in _G8] + [n + "-9" for n in _G9] + list(_OTHER)}
_PAGES.update({_key(n) + "9": n + "-9-hd" for n in _G9_HD})
_PAGES.update({_key(s[4:]): s for s in list(_PAGES.values()) if s.startswith("the-")})     # folder "Girl8"


def page(name: str) -> str:
    """The store page of 'Victoria 8.1', 'MeiLin8' or 'Michael9 HD', or '' when it isn't known."""
    key = _key(name)
    slug = _PAGES.get(key) or _PAGES.get(re.sub(r"(?<=9)hd$", "", key))
    return "https://www.daz3d.com/" + slug if slug else ""
