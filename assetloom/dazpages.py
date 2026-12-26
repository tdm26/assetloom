"""Product pages of DAZ's own characters and morph sets in the DAZ store, by name.

Only addresses that were seen, on DAZ's own lists of core figures (forum threads "Genesis 8 Core Figure
List", "List of G8.1 Core Figures" and "List of G9 Core Figures") or in the store itself. They can't be made from the name: it is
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
_G81 = """
white-priestess cleopatra august jacqueline jazz jada fred kiko kota catty zale wolfgang coral jinx-jones bonnie
alex-capital noska kayden pablo rosa-maria ebenezer clara hans senator-greaves teen-kola kola leanne kento merlin
arcadia necromancer hailey noa arianna assassin torian crow
""".split()
_OTHER = ("victoria-7", "victoria-8-1", "michael-8-1", "torment-8-1", "brooke-8-1", "genesis-3-female-body-morphs", "genesis-8-female-body-morphs", "genesis-8-female-head-morphs",
          "genesis-8-male-body-morphs", "genesis-8-male-head-morphs") + tuple("touchable-" + n for n in (
              "lynna pina adeline kinley savanna heidi reine nomi lana skyla nyo lyall alma cutie wild-wind "
              "wind-warrior short-hair classic-long classic-long-curly").split()) + (
              # outfits that add-ons are made for
              "dforce-front-cut-bodysuit-for-genesis-9", "dforce-su-simple-slip-dress-for-genesis-9",
              "m8-dforce-ready-to-respawn-jumpsuit-for-genesis-9", "dforce-bardot-outfit-for-genesis-8-female-s")


# Products that add-ons are made for, by the number of their page. An add-on's own data names its base product but not
# its number. Checked against the store's or DAZ's documentation pages (2026-12-24).
_SKUS = """
112188 NG Cotton Bras Base Collection Volume 1 for Genesis 9
115775 dForce Winterclad for Genesis 9
82237 dForce Koharu Kimono for Genesis 8 Female
110602 dForce Late Swim Bikini for Genesis 9
114427 Invicta Couture Black Rose for Genesis 9
104461 AH dForce Mei Chen Outfit for Genesis 9, 8 and 8.1 Female
115533 dForce Strand-Based FE Low Ponytail Base Hair for Genesis 9,8 and 8.1
115721 AH dForce Throne Tease Outfit For Genesis 9
93229 dForce Solar Seduction Outfit for Genesis 9
104941 dForce Tensai School Uniform for Genesis 9 Toons
113569 Winter Spice Hair
113951 dForce Obsidian Veil for Genesis 9 and 8 Female
107540 dForce Pyjamalicious for Genesis 9 and 8 Female
45541 T-Shirt Dress Outfit for Genesis 8 Female(s)
112223 AH Dark Temptation Set For Genesis 9, 8 and 8.1 Female
105110 Office Professional Suit Toon for Genesis 9
89846 AJC Delta Force Outfit for Genesis 9
107739 dForce SU Striped Swimsuit for Genesis 9, 8.1, and 8 Female
106190 dForce Commercial Pilot Outfit for Genesis 9
111997 dForce Distant Memory Outfit for Genesis 9
101021 dForce Mid Date Outfit for Genesis 9
53173 dForce My Guy Jeans and Shirt for Genesis 8 Male
100031 dForce Bloom Swimwear for Genesis 9
112172 dForce SU Sunscreen Clothing for Genesis 9
101471 dForce SU Sexy Swimwear for Genesis 9, 8.1, and 8 Female
110196 Mistral Fantasy Outfit for Genesis 9
117451 dForce SU Evening Dress for Genesis 9
99773 Slingshot Leotard Outfit for Genesis 9
98156 dForce Niuu Outfit for Genesis 9
104367 Synthesis Bodysuit for Genesis 9
91507 Fantasy Crowns for Genesis 9
114427 Invicta Couture Black Rose
92447 Medium Long Curly Style Hair for Genesis 9
33443 TerraDome 3 Iray
"""


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


_PAGES = {_key(s): s for s in [n + "-8" for n in _G8] + [n + "-9" for n in _G9] + list(_OTHER)}
_PAGES.update({_key(n) + "9": n + "-9-hd" for n in _G9_HD})
_PAGES.update({_key(n) + "81": n + ("-81-hd" if n == "white-priestess" else "-81") for n in _G81})
_PAGES.update({_key("Summertide Swimwear for Genesis 9"): "summertide-swimwear-outfit-for-genesis-9",    # sold under
               _key("dForce SU Spicy Girl Dress for Genesis 9"): "dforce-su-spicy-girl-outfit-for-genesis-9"})  # these names
_PAGES.update({_key(s[4:]): s for s in list(_PAGES.values()) if s.startswith("the-")})     # folder "Girl8"


_BY_NAME = {_key(name): sku for sku, name in (x.split(" ", 1) for x in _SKUS.strip().splitlines())}


def sku(name: str) -> str:
    """The number of a DAZ store product, when it is one of the checked ones."""
    return _BY_NAME.get(_key(name), "")


def page(name: str) -> str:
    """The store page of 'Victoria 8.1', 'MeiLin8' or 'Michael9 HD', or '' when it isn't known."""
    key = _key(name)
    slug = _PAGES.get(key) or _PAGES.get(re.sub(r"(?<=9)hd$", "", key))
    return "https://www.daz3d.com/" + slug if slug else ""


# Products known only by the names of their folders in data/: maker | product folder(s) | page. Only pages of the
# store that sells them, found by the product's full name and maker (2026-12-24).
_R = "https://www.renderosity.com/marketplace/products/"
_D = "https://www.daz3d.com/"
_FOLDERS = (
    ("Akhelloos", "AlekaHair", _D + "alo-aleka-hair-for-genesis-9-8-and-81-female"),
    ("Chaosqueens-World", "CW_Olivia_G9", _R + "164736/cw-olivia-for-genesis-9"),
    ("devianttuna13", "HighLegOnePieceSwimsuit", _R + "164410/dforce-high-leg-one-piece-swimsuit-for-g8f-and-g9"),
    ("devianttuna13", "PointedToeAnkleBooties", _D + "pointed-toe-ankle-booties-for-g8f-and-g9"),
    ("Sparkman", "dForce Scarlett Cocktail Dress",
     "https://www.renderhub.com/sparkman/dforce-scarlett-cocktail-dress-for-genesis-8-females"),
    ("RainbowLight", "dForce Bra & Panties(G8F)|dForce Bra & Panties",
     _R + "155528/dforce-bra-panties-for-genesis-8-and-81-females"),
    ("RainbowLight", "dForce Bra & Shorts", _R + "171870/dforce-bra-shorts-for-genesis-8-81-females"),
    ("RainbowLight", "dForce Shirt Dress(G8F)|dForce Shirt Dress", _R + "143430/dforce-shirt-dress-for-genesis-8-females"),
    ("Deva3D", "TDT-Marie", _R + "163635/tdt-marie-for-genesis-9"),
    ("Deva3D", "TDT-Alia", _R + "127177/tdt-alia-for-genesis-8-female"),
    ("Lilflame", "Disclosed II", _R + "112342/disclosed-ii-for-genesis-3-female-s-"),
    ("SASE", "Serina", _R + "136704/sase-serina-for-genesis-8"),
    ("Sveva", "dForceCapriSleepwear|dForce CS G8F|dForce CS G9", _R + "169401/dforce-capri-sleepwear-g8fg81-g9"),
    ("RuDy Studio", "SS09", _R + "144327/secret-style-09"),
    ("xtrart-3d", "Fashion_Relax Time", _R + "149318/x-fashion-dforce-relax-time-set-genesis-8-females"),
    ("xtrart-3d", "X-Fashion_BikiniStars_Set", _D + "x-fashion-bikini-stars-set-for-genesis-8-81-and-genesis-9"),
    ("Sue Yee", "SU Halter Sheath Dress|SU Halter Sheath Dress G9", _D + "dforce-su-halter-sheath-for-genesis-9-81-and-8-female"),
    ("Sonada", "dForce Styling Milly Hair", _R + "154338/dforce-styling-milly-hair-for-genesis-8-and-81"),
    ("RPublishing", "Fads Summer Romper", _R + "121727/fads-summer-romper-for-the-g3-and-g8-females"),
    ("Rhiannon", "CruX Rogue RavenG8", _D + "crux-rogue-raven-bodysuit-with-dforce"),
    ("Rhiannon", "Mercy Poet Shirt G8", _R + "143395/mercy-poet-shirt-for-g3-and-g8-females"),
    ("RainbowLight", "dForce Sunkissed(G8F)|dForce Sunkissed", _R + "144644/dforce-sunkissed-for-genesis-8-females"),
    ("Lilflame", "Joy Underwear", _D + "joy-underwear-for-genesis-8-females"),
    ("Avatar Haven", "AH Dark Temptation Set For G8|AH Dark Temptation Set For G9",
     _D + "ah-dark-temptation-set-for-genesis-9-8-and-81-female"),
    ("LilFlameV", "LF_SideCut_Swimsuit", _R + "171746/vision-addon-side-cut-swimsuit-g8-81f-g9"),
    ("Color Galeria", "0522 Lilybell Dress", _R + "154782/dforce--lilybell-dress-for-genesis-8-and-8-1-females"),
    ("Tim82", "Elegant Kitchen", _R + "160614/elegant-kitchen"),
    ("Sprite", "SPR Line Bikini G9", _D + "spr-line-bikini-for-genesis-9"),
    ("Chevybabe25", "Beautiful Brows II", _D + "beautiful-brows-ii-merchant-resource-for-genesis-8-and-genesis-81-females"),
    ("RPublishing", "G2Corset", _R + "108667/g2-corset-lingerie-set"),
    ("DAZ 3D", "Alchemy Chasm", _D + "the-alchemy-chasm"),
    ("DAZ 3D", "Aikanaro", _D + "aikanaro"),
    ("KrashWerks", "Olivia", _R + "145705/krashwerks-olivia-for-genesis-8-female"),
    ("LilFlameV", "LF_LightLeather_Dress", _R + "171675/dforce-light-leather-dress-genesis8-81f-g9"),
    ("Rhiannon", "NyX AnnabelleG8", _R + "136950/nyx-dforce-annabelle-dress"),
    ("vyktohria", "VYKSeparatesBatwingShirt", _R + "149511/vyk-separates-batwing-shirt"),
    ("BioGearz", "BG Teofila", "https://www.renderhub.com/biogearz3d/bg3d-teofila-g9-2-in-1"),
    ("Sveva", "dForce Pixie Top|dForcePixieTop", _R + "172058/dforce-pixie-top-g8fg81f-g9"),
    ("Herschel Hoffmeyer", "Invicta Couture", _D + "invicta-couture-lingerie-set-for-genesis-9"),    # its "Plunge Bra V"
    ("RainbowLight", "T-shirt(G8F)", _R + "124310/t-shirt-for-genesis-8-females"),
    ("Lilflame", "Outline", _D + "outline-for-genesis-3-female-s"),
    ("Lilflame", "Reaction Dress", _D + "dforce-reaction-dress-for-genesis-8-females"),
    ("SquarePeg3D", "LazyAfternoonDelight", "https://www.renderhub.com/squarepeg3d/lazy-afternoon-delight-clothing-pack-for-g8f"),
    ("Moyra", "Nixiebelle", _R + "137896/nixiebelle-for-nyx-dforce-annabelle"),
    ("Kujira", "KuJ Fashion Cute Suit for Genesis 9", _D + "kuj-fashion-cute-suit-for-genesis-9"),
    ("After Choices", "AC Upside Down Tears",
     "https://www.renderhub.com/after-choices/ac-upside-down-tears-for-genesis-8-8-1-female-and-genesis-9"),
    ("BKC-TEX", "BKCBFshirt", "https://www.renderosity.com/rr/mod/bcs/boyfriend-shirt-megapack/113797"),
    ("Sveva", "dForce Midnight Angel", _R + "167152/dforce-midnight-angel-g8g81f"),
    ("kaleya", "TShirtG3F", _D + "t-shirt-g3f"),
    ("Pawngame", "Advanced Natural Anatomy Layer for G8F",
     "https://www.renderhub.com/pawngame/a-n-a-l-advanced-natural-anatomy-layer-for-g8f"),
    ("Elena_Shvets", "Long_Sleeve_Top", "https://www.renderhub.com/elena-sh/long-sleeve-top-g8-female"),
    ("powerage", "DieselPunk World", _R + "170993/dieselpunk-world-set-2-for-daz-studio"),
    ("FeSoul", "FE Modern Long Hair", _D + "catalog/product/view/id/92732"),
    ("Lully", "OmniSuitG8F", _D + "omni-suit-for-genesis-8-and-81-females"),
    ("Lully", "OmniSuitG9", _D + "dforce-omnisuit-for-g9"),
    ("Nelmi", "Dolly Dress", _D + "dforce-dolly-dress-for-genesis-9"),
    ("Mada", "TensaiOutfit", _D + "dforce-tensai-school-uniform-for-genesis-9-toons"),
    ("Rarestone", "Genesis 8.1 Female Skin Merchant Resrouce Vol01", _D + "catalog/product/view/id/82033"),
)

# Products an add-on names in full, without a number: (name, page).
_NAMED = (
    ("Casual Jeans and T-Shirt for Genesis Female", _D + "casual-jeans-and-t-shirt-for-genesis-2-female-s"),
    ("Faertara for Genesis 2 Female(s)", _D + "faertara-for-genesis-2-female-s"),
    ("MbM dForce Criss Cross Dress", _D + "mbm-dforce-criss-cross-dress"),
    ("dForce SU Sexy Nurse Uniform for Genesis 9", _D + "dforce-su-sexy-nurse-uniform-for-genesis-9"),
    ("dForce Dark Magik Outfit for Genesis 9 and Genesis 8 Female",
     _D + "dforce-dark-magik-outfit-for-genesis-9-and-genesis-8-female"),
    ("dForce Vulkhara", _D + "dforce-vulkhara-for-genesis-9-and-8-female"),
    ("Kimberly for Genesis Accessories", _D + "kimberly-for-genesis-accessories"),
    ("X-Fashion dForce Sheer Lace Babydoll", _D + "x-fashion-dforce-sheer-lace-babydoll-for-genesis-8-and-81-females"),
    ("X-Fashion Sleeveless Outfit Bottoms for Genesis 8 and 8.1 Females",
     _D + "x-fashion-sleeveless-outfit-bottoms-for-genesis-8-and-81-females"),
    ("X-Fashion Summer Fashion Outfit Bottoms for Genesis 8 and 8.1 Females",
     _D + "x-fashion-summer-fashion-outfit-bottoms-for-genesis-8-and-81-females"),
)


def _plain(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


_BY_FOLDER = {(_plain(maker), _plain(n)): url for maker, names, url in _FOLDERS for n in names.split("|")}


_FULL_NAMES = {_plain(name): url for name, url in _NAMED}


def named_page(name: str) -> str:
    """The page of a product known by its full name, or ''."""
    return _FULL_NAMES.get(_plain(name), "")


def folder_page(vendor: str, name: str) -> str:
    """The page of a product known by its folders data/<vendor>/<name>, or ''."""
    return _BY_FOLDER.get((_plain(vendor), _plain(name)), "") if vendor else ""
