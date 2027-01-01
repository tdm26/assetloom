"""The sentences that "Act it out" in the Animation tab can do, and how to find them while somebody types.

Every line of `_BOOK` is checked against the real reader by tests/test_animation_sentences.py: only what works is offered.
A line is `sentence | what it needs | more words to find it by`. A `*` in front: works as the whole sentence only, not as a
part of a longer one. Places that are filled in with what is in the scene:

{thing} {ball} {drink} {phone} {tool}   a thing that lies in the scene and can be picked up
{held}      what is in the hand now          {had}   the same, when a cue picked it up (so it can be let go)
{other}     another character                {seat}  something to sit on
{worn}      a piece that it wears            {off}   a piece that it took off              {it}  it or them, for that piece

Needs without a place to fill in: hand, other, table, door, stairs, a dial such as face.smile."""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
import math
import re

from .spelling import distance

_BOOK = {
    "Trip, slip and fall": """
trips on a rock | | stumble stone pebble accident
trips on a rock and almost falls | | stumble nearly catch
trips on a rock and falls down | | stumble ground accident
trips on a rock, looks around, then limps on | | hurt stumble injured
trips on a rock, catches themself for 3 seconds, looks around, then goes on | | stumble recover think run runner
trips on a rock, almost falls, looks down, then shakes the head | | stumble annoyed
trips on a rock, falls down, then limps on the right leg | | hurt injured
trips on a rock, then looks behind | | stumble back
trips badly on a rock | | hard stumble
slips on the ice | | slide slippery wet floor
slips on a banana | | slide slippery peel funny
slips and almost falls | | slide slippery
slips and falls down | | slide slippery wet floor
slips and falls down, then goes on dizzy | | slide head
falls down | | collapse drop ground faint
faints | | collapse pass out unconscious falls
collapses | | fall faint tired
is pushed from behind | | shove hit back
is pushed from the front | | shove hit
is pushed from the left | | shove hit side
is pushed from the right | | shove hit side
is pushed hard from behind and falls down | | shove hit
is hit from the left and almost falls | | punch bump
is pushed from behind, then looks behind angry | | shove turn mad
""",
    "Walk, run and turn": """
speeds up | | faster quick hurry sprint run
runs faster | | quick hurry sprint speed
hurries | | faster quick run late
slows down | | slower slow walk
walks slowly | | slower stroll
walks slowly, then speeds up | | slower faster
turns left | | go direction
turns right | | go direction
turns around | | back go direction
turns around, then goes 5 meters | | back return
turns left, then goes 3 meters | | walk
turns right, then goes 3 meters | | walk
goes 2 meters | | walk ahead forward straight steps
goes 5 meters | | walk ahead forward straight
goes 10 steps | | walk ahead forward straight
goes 5 meters, then turns around | | walk return
stops for 2 seconds | | wait pause stand
stops for 5 seconds, then goes on | | wait pause stand
stops, looks around, then goes on | | wait pause stand search
stops, looks left, looks right, then goes on | | wait street cross traffic road
stops and thinks | | wait pause wonder
stops and catches their breath | | wait pause rest tired breathe
waits for 3 seconds | | stop pause stand
stands still for 4 seconds | | stop wait pause freeze idle
after 2 seconds turns left | | later time
after 3 seconds stops | | later time
sneaks | | creep quiet stealth tiptoe thief
walks on tiptoe | | tiptoes sneak quiet creep
""",
    "Jump and duck": """
jumps | | hop leap
jumps high | | hop leap big
jumps over a rock | | hop leap stone obstacle
jumps over a rock, then waves | | hop leap hello
jumps, then jumps again | | hop twice two times
jumps, then cheers | | hop happy celebrate win
jumps, then falls down | | hop land
runs faster, then jumps | | hop leap sprint
after 2 seconds jumps | | hop later
ducks | | bend low dodge avoid
ducks, then looks up | | bend low dodge
ducks, then speeds up | | dodge run escape
crouches | | squat kneel low hide
crouches for 4 seconds | | squat kneel low hide
crouches, looks around, then sneaks on | | hide stealth
kneels down | | squat crouch knee
""",
    "Moods": """
walks on happy | | mood glad joy cheerful smile feel
walks on sad | | mood unhappy depressed upset feel
walks on angry | | mood mad furious feel
walks on scared | | mood afraid fear nervous feel
walks on tired | | mood exhausted sleepy weary feel
walks on proud | | mood confident brave feel model catwalk
is cold | | mood freeze shiver winter feel
is dizzy | | mood drunk sway stagger feel
walks like an old person | | mood elderly frail grandma grandpa
limps on the left leg | | mood hurt injured foot ankle knee pain
limps on the right leg | | mood hurt injured foot ankle knee pain
twists the ankle | | mood hurt limp injured foot pain
walks normally again | | mood recover better stop limping
feels better | | mood recover normal
is exhausted, stops for 3 seconds, then walks on slowly | | tired rest breath
looks behind, then runs faster scared | | afraid escape chase flee
covers the face, then walks on sad | | cry upset
cheers, then walks on happy | | win celebrate
limps, then after 4 seconds feels better | | hurt recover
""",
    "Gestures": """
waves | | hello hi goodbye bye greet hand
waves with the left hand | | hello hi goodbye bye greet
waves for 4 seconds | | hello hi goodbye bye greet
says hello | | wave hi greet
says goodbye | | wave bye leave
stops and waves | | hello hi greet
stops, waves, then goes on | | hello hi greet
turns around and waves | | goodbye bye back
looks left, then waves | | hello hi friend
points | | finger show direction
points with the left hand | | finger show direction
stops, points, then shakes the head | | no finger
cheers | | celebrate win happy arms hooray yes victory
raises both arms | | cheer celebrate hands up win
claps | | applaud hands bravo
claps for 5 seconds | | applaud hands bravo
claps, then bows | | applaud thanks
bows | | thanks respect greet bend
puts hands on hips | | pose stand attitude proud
shrugs | | unsure unknown shoulder idea
nods | | yes agree head
says yes | | nod agree head
shakes the head | | no disagree
says no | | shake head disagree
stops, shrugs, then goes on | | unsure
covers the face | | cry sad embarrassed hide facepalm
cries | | sad tears cover face
facepalms | | embarrassed cover face
makes a phone call | | phone talk ear
checks the time | | watch clock late hour
checks the time, then hurries | | watch clock late run
stops, checks the time, then hurries | | watch clock late run
""",
    "Look": """
looks around | | see search watch left right
looks left | | see watch head
looks right | | see watch head
looks behind | | see watch back shoulder
looks up | | see sky watch head
looks at the sky | | see up cloud star
looks down | | see ground floor feet head
looks at the ground | | see down floor feet
looks up for 3 seconds | | sky watch
looks left, then looks right | | see street road cross
looks around while walking slowly | | search see
looks behind, then speeds up | | chase escape run
looks around, then shrugs | | search lost
""",
    "Sit and rest": """
sits down | | seat rest chair
sits down for 4 seconds | | seat rest chair
sits down for 10 seconds | | seat rest chair long
sits down, then waves | | seat chair hello
sits on the ground | | floor rest grass
sits on the ground for 8 seconds | | floor rest grass long
sits on the ground, looks around, then goes on | | floor rest grass
stops, then sits on the ground tired | | floor rest exhausted
*sits on the {seat} | | seat rest down
sits at the table | table | chair desk eat dinner
sits at the table, then waves | table | chair desk
""",
    "Pick up, throw and kick": """
picks up the {thing} | | grab take lift get hold carry
picks up the {thing} with the left hand | | grab take lift get hold carry
picks up the {thing}, then throws it | | grab toss hurl
picks up the {thing}, then puts it down | | grab lay place back
picks up the {thing}, then drops it | | grab fall let go
picks up the {thing}, looks around, then puts it down | | grab
picks up the {thing}, goes 3 meters, then puts it down | | grab carry bring walk move
*picks up the {thing}, then looks at it | | grab see
*picks up the {thing}, then holds it over the head | | grab lift raise up high win
picks up the {thing}, then shakes it | | grab
picks up the {thing}, then switches hands | | grab other hand change swap left right
opens the umbrella | | rain parasol unfold put up
closes the umbrella | | rain parasol fold shut
kicks the {ball} | | foot soccer football shoot goal
kicks the {ball}, then cheers | | foot soccer football shoot goal win
kicks the {ball}, then runs faster | | foot soccer football shoot goal
kicks the {ball} to {other} | | foot soccer football pass
kicks the {ball} to {other}, then waves | | foot soccer football pass
walks to the {ball}, then kicks it | | foot soccer football shoot go
walks to the {thing} | | go come near
walks to the {thing}, then looks around | | go come near
walks to the {thing}, then picks it up | | go grab take
picks up the {ball}, then throws it to {other} | | catch pass toss play
picks up the {ball}, then throws it at {other} | | hit toss
picks up the {thing}, then gives it to {other} | | hand pass share
picks up a rock | | stone grab take
picks up a rock, then throws it | | stone grab toss hurl
picks up a rock, then drops it | | stone grab fall
picks up a rock, looks around, then puts it down | | stone grab
picks up a rock, then throws it at {other} | | stone hit
throws the {had} | | toss hurl
throws the {had} to {other} | | catch pass toss play
throws the {had} at {other} | | hit toss
puts the {had} down | | lay place ground
drops the {had} | | fall let go
gives the {had} to {other} | | hand pass share
shakes the {had} | |
throws it | hand | toss hurl
puts it down | hand | lay place ground
drops it | hand | fall let go
throws it to {other} | hand | catch pass toss play
gives it to {other} | hand | hand pass share
""",
    "Drink, phone and tools": """
*picks up the {drink}, then takes a sip | | drink water coffee beer
*picks up the {drink}, then drinks | | sip water coffee beer
*picks up the {phone}, then holds it to the ear | | call talk answer
*picks up the {phone}, then answers the phone | | call talk ear
*picks up the {phone}, then looks at the phone | | read screen text message
picks up the {tool}, then swings it | | hit strike chop
picks up the {tool}, then hammers | | hit nail pound build
swings the {had} | | hit strike chop
hammers with the {had} | | hit nail pound
*takes a sip | held | drink water coffee beer
*drinks | held | sip water coffee beer
*takes a bite | held | eat food apple
*holds the {held} to the ear | | call phone talk listen
*holds the {held} to the mouth | | drink eat microphone sing
*holds the {held} over the head | | lift raise up high win
*holds the {held} up before the face | | lift raise look show both hands
*looks at the {held} | | read see screen
*lowers the {held} | | down stop
*lowers it | held | down stop
*hangs up | held | phone end call
""",
    "Two characters": """
hugs {other} | | embrace cuddle love friend
hugs {other} for 5 seconds | | embrace cuddle love friend long
shakes hands with {other} | | greet meet handshake
high fives {other} | | slap hand friend team
pushes {other} | | shove fight
pushes {other} over | | shove fight fall down knock
waves, then hugs {other} | | embrace hello friend
waves, then shakes hands with {other} | | greet meet hello
shakes hands with {other}, then bows | | greet meet
high fives {other}, then cheers | | team win
pushes {other} over, then runs faster | | shove escape fight
hugs {other}, then walks on happy | | embrace love
""",
    "Doors and stairs": """
opens the door | door | enter handle
opens the door, then walks through | door | enter leave go in out
opens the door, walks through, then closes the door | door | enter leave shut go in out
walks through the door | door | enter leave go in out
closes the door | door | shut
opens the door, looks around, then closes the door | door | shut check
goes up the stairs | stairs | climb steps upstairs walk
climbs the stairs | stairs | up steps upstairs
walks down the stairs | stairs | steps downstairs descend go
goes up the stairs, then waves | stairs | climb steps
goes up the stairs, then turns around | stairs | climb steps
goes up the stairs, looks around, then goes down the stairs | stairs | climb steps
""",
    "Clothes": """
takes off the {worn} | | remove undress strip clothes pull
takes off the {worn}, then puts {it} on the ground | | remove undress floor lay clothes
takes off the {worn} and puts {it} on the table | table | remove undress lay clothes
takes off the {worn}, then puts {it} back on | | remove undress dress wear clothes
takes off the {worn}, puts {it} on the ground, then puts {it} back on | | remove undress floor wear clothes
lets the dress drop to the ground | dress | slip slide fall shoulders floor undress off
slips the dress off her shoulders, puts it on the ground, then puts it back on | dress | drop fall undress floor wear
unties the dress at the neck and takes it off | dress | undo halter strap knot remove undress
unzips the jacket and takes it off | jacket | zipper open remove undress hoodie vest
takes the dress off over her head | dress | remove undress pull
puts the {off} back on | | wear dress clothes again
puts the {off} on the ground | | lay floor down clothes
picks up the {off} and puts {it} on | | wear dress clothes again
""",
    "Face and hands": """
*smiles | face.smile | happy laugh grin face
*stops smiling | face.smile | face serious
*looks sad | face.smile | face unhappy frown
*frowns | face.frown | face angry sad
*closes the eyes | face.blink | face blink sleep shut
*opens the eyes | face.blink | face wake
*winks | face.wink.l | face eye flirt
*raises the eyebrows | face.brows | face surprise
*looks surprised | face.brows | face shock wow
*opens the mouth | face.jaw | face talk speak
*closes the mouth | face.jaw | face shut
*neutral face | face.smile | reset normal expression
*makes a fist | hands.grip.r | hand close punch
*opens the hands | hands.grip.r | hand flat finger
*relaxes the hands | hands.grip.r | hand finger loose
*t-pose | body.t_pose | arms stand reset tpose
*normal pose | body.t_pose | reset stop tpose
""",
}

# What things are called, by what they are good for. The first one stands for its kind when none is in the scene
NOUNS = {
    "ball": ("ball", "basketball", "football", "volleyball", "baseball"),
    "drink": ("bottle", "cup", "mug", "glass", "can", "goblet"),
    "phone": ("phone", "smartphone"),
    "tool": ("hammer", "sword", "axe", "bat", "stick", "knife", "wand", "club", "racket"),
    "thing": ("book", "bag", "box", "umbrella", "flashlight", "flower", "hat", "key", "apple", "gun", "camera", "guitar", "toy", "basket",
              "lantern", "broom", "pen", "microphone", "pillow", "suitcase", "backpack", "bucket", "map", "letter", "card", "rose", "teddy"),
}
SEATS = ("chair", "bench", "sofa", "couch", "stool", "throne", "armchair")
_PLURAL = {"glasses", "pants", "shoes", "socks", "gloves", "stockings", "cuffs"}
WORN = ("jacket", "hat", "glasses", "shirt", "dress", "pants", "skirt", "shoes", "socks", "gloves", "suit", "stockings", "belt", "necklace", "cuffs")

# Words people use for what the sentences say in other words
_SAME = {word: group.split(":")[1].split() for group in (
    "hello hi hey bye goodbye greet:wave", "soccer:kick ball", "sprint dash rush race:run faster", "grab take get lift collect fetch:pick",
    "toss hurl fling lob:throw", "sofa couch stool bench armchair:chair", "shove bump knock:push", "hop leap:jump", "stare watch see glance:look",
    "exhausted weary sleepy:tired", "mad furious:angry", "afraid frightened fear panic:scared", "glad joyful cheerful:happy", "unhappy depressed:sad",
    "drunk tipsy:dizzy", "hurt injured injury pain:limp", "stone pebble:rock", "stumble:trip", "slide skid:slip", "halt:stop", "pause:wait stop",
    "cellphone mobile iphone telephone fone:phone", "coffee tea water beer wine juice soda:drink", "coat blazer:jacket", "cap beanie helmet:hat",
    "sunglasses shades:glasses", "trousers jeans shorts leggings:pants", "sneakers boots heels sandals:shoes", "blouse sweater hoodie tshirt tee top:shirt",
    "gown:dress", "undress strip remove:take off", "steps staircase upstairs downstairs:stairs", "embrace cuddle:hug", "friend person somebody someone:other",
    "collapse faint:fall", "grin laugh:smile", "slower:slow", "quick quickly:faster") for word in group.split(":")[0].split()}
_STOP = frozenset("the a an and then to of in at for with on by from his her their its it them they he she him i me my we you is are be was do does "
                  "want wants make makes let lets have has please can could would should will genesis model character person girl boy man "
                  "woman guy lady figure actor animation scene that this some while as again just really very who which something".split())
_ODD = {"sat": "sit", "ran": "run", "fell": "fall", "threw": "throw", "thrown": "throw", "went": "go", "goes": "go", "caught": "catch", "held": "hold",
        "shook": "shake", "took": "take", "stood": "stand", "drank": "drink", "gave": "give", "left": "left", "slept": "sleep", "wore": "wear",
        "hands": "hand", "lying": "lie", "was": "was", "feet": "foot", "glasses": "glasses", "pants": "pants", "stairs": "stairs", "does": "do",
        "less": "less", "press": "press", "dress": "dress", "yes": "yes", "tossed": "toss", "eyes": "eye", "dresses": "dress", "glass": "glass"}


@dataclass(frozen=True)
class Line:
    text: str
    group: str
    needs: str = ""
    words: str = ""
    alone: bool = False
    place: int = 0


@dataclass
class Scene:
    """What is there, as far as a sentence can speak of it. `things`: name -> why it can't be picked up now, or ""."""
    things: dict = field(default_factory=dict)
    held: list = field(default_factory=list)        # in a hand now
    had: list = field(default_factory=list)         # of these, what a cue picked up
    others: list = field(default_factory=list)
    seats: list = field(default_factory=list)
    worn: list = field(default_factory=list)        # kinds of clothes, see WORN
    off: list = field(default_factory=list)
    has: set = field(default_factory=set)           # table, door, stairs, and the dials of the rig
    moves: list = field(default_factory=list)       # names of saved moves
    said: list = field(default_factory=list)        # what was acted out before, the latest first


@dataclass
class Found:
    text: str                       # the whole text for the box
    group: str
    missing: str = ""               # why it can't be done yet, "" when it can
    search: tuple = ()              # (kind of the side menu, words) to find that in the library, or ("other",)
    hits: tuple = ()                # words of `text` that were asked for
    alone: bool = False


@lru_cache(maxsize=1)
def book():
    """Every sentence of the book."""
    lines = []
    for group, text in _BOOK.items():
        for line in text.strip().splitlines():
            sentence, needs, words = (part.strip() for part in line.split("|"))
            lines.append(Line(sentence.lstrip("*"), group, needs, words, sentence.startswith("*"), len(lines)))
    return lines


GROUPS = tuple(_BOOK)


@lru_cache(maxsize=4096)
def stem(word):
    """"picks", "picking" and "picked" are one word. Rough, but the same on both sides."""
    word = word.lower()
    if word in _ODD:
        return _ODD[word]
    if len(word) > 5 and word.endswith("ing"):
        word = word[:-3]
    elif len(word) > 4 and word.endswith("ied") or len(word) > 4 and word.endswith("ies"):
        word = word[:-3] + "y"
    elif len(word) > 4 and word.endswith("ed"):
        word = word[:-2]
    elif len(word) > 4 and word.endswith(("ches", "shes", "sses", "xes", "zes")):
        word = word[:-2]
    elif len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        word = word[:-1]
    if len(word) > 3 and word[-1] == word[-2] and word[-1] not in "aeiouls":
        word = word[:-1]
    return word[:-1] if len(word) > 3 and word.endswith("e") else word


def _words(text):
    return re.findall(r"[a-z]+|\d+", text.lower().replace("'", ""))


def _asked(text):
    """The words of a text that say something: [(as written, stem)]."""
    return [(word, stem(word)) for word in _words(text) if word not in _STOP]


def asks(text):
    """Whether there is a word in it that could be looked for."""
    return bool(_asked(text))


def wrong(word, known):
    """Typing mistakes between two words, or None when they are too far apart to be the same."""
    if len(word) < 3 or word.isdigit() or len(known) < 3:
        return None
    limit = 1 if len(word) < 6 else 2
    if len(word) == 3 and word[0] != known[0]:
        return None
    far = distance(word, known, limit)
    return far if far <= limit else None


def called(name, noun):
    """Whether a thing of the scene is one of these: "ball" for a Volleyball 2."""
    words = re.findall(r"[a-z]{3,}", name.casefold())
    return any(word == noun or word == noun + "s" or len(noun) >= 4 and word.endswith(noun) for word in words)


def _short(name, every):
    """What to call a thing: "ball" when that says which one is meant, else its name."""
    for nouns in NOUNS.values():
        for noun in nouns:
            if called(name, noun) and sum(called(other, noun) for other in every) == 1:
                return noun
    return re.sub(r"[,;!\n.]+", " ", name)


def _kind(name):
    return next((kind for kind, nouns in NOUNS.items() if any(called(name, noun) for noun in nouns)), "thing")


_LIBRARY = {"table": ("Props", "table"), "door": ("Props", "door"), "stairs": ("Props", "stairs")}


def _fillings(slot, scene, asked):
    """[(word, what is missing, where to look for that)] for a place to fill in."""
    if slot == "other":
        if not scene.others:
            return [("the other one", "Needs a second character", ("other",))]
        return [("the other one", "", ())] if len(scene.others) == 1 else [(name, "", ()) for name in scene.others]
    if slot in ("held", "had"):
        every = [*scene.things, *scene.held]
        return [(_short(name, dict.fromkeys(every)), "", ()) for name in getattr(scene, slot)]
    if slot == "seat":
        if scene.seats:
            word = next((word for word in SEATS if any(called(name, word) for name in scene.seats)), "")
            return [(word or "chair" if len(scene.seats) == 1 else word or scene.seats[0], "", ())]
        word = next((seat for seat in SEATS for typed, _ in asked if typed == seat or wrong(typed, seat) is not None), "chair")
        return [(word, f"Needs a {word} in the scene", ("Props", word))]
    if slot in ("worn", "off"):
        found = [(kind, "", ()) for kind in getattr(scene, slot)]
        if slot == "worn":
            for kind in WORN:
                if kind not in scene.worn and kind not in scene.off and any(_match(one, {stem(kind)}) for one in asked):
                    found.append((kind, f"Needs {'' if kind in _PLURAL else 'a '}{kind} on the character", ("Accessories" if kind in ("hat", "glasses", "belt", "necklace", "cuffs") else "Clothing", kind)))
        return found
    found = [(_short(name, scene.things), why, ()) for name, why in scene.things.items()
             if name not in scene.held and (slot == "thing" or _kind(name) == slot)]
    if len(found) > _MANY:                      # a world can be full of things: first those that are asked for
        found.sort(key=lambda one: not any(_match(word, {stem(own) for own in _words(one[0])}) for word in asked))
        del found[_MANY:]
    here = {word for word, _, _ in found}
    nouns = NOUNS[slot] if slot != "thing" else [noun for group in NOUNS.values() for noun in group]
    wanted = [noun for noun in nouns if any(word == noun or word + "s" == noun or word == noun + "s" or stem(word) == stem(noun)
                                            or wrong(word, noun) == 1 for word, _ in asked)]
    there = [*scene.things, *scene.held]
    for noun in wanted or ([] if found else nouns[:1]):
        if noun not in here and not any(called(name, noun) for name in there):
            found.append((noun, f"Needs {'an' if noun[0] in 'aeiou' else 'a'} {noun} in the scene", ("Props", noun)))
    return found


_MANY = 10                                      # so many things are spelled out for each sentence
# How a sentence goes on when nothing of it is written yet
_NEXT = ("looks around", "waves", "turns around", "stops for 2 seconds", "runs faster", "walks slowly", "sits down", "jumps", "trips on a rock",
         "falls down", "looks behind", "walks on happy", "limps on the left leg", "picks up a rock", "cheers", "shakes the head")
_SLOT = re.compile(r"\{(\w+)\}")


def _said_missing(need, scene, before):
    """(what is missing, where to look for that) for a need of a line; None for one that can't be got."""
    if not need or need in scene.has:
        return "", ()
    if need == "other":
        return ("", ()) if scene.others else ("Needs a second character", ("other",))
    if need == "hand":                          # "throws it": what it has picked up, also in the part before
        return ("", ()) if scene.had or re.search(r"\b(?:pick|lift|grab)\w*\b", before, re.I) else None
    if need == "held":
        return ("", ()) if scene.held else ("Needs something in the hand", ())
    if need in _LIBRARY:
        return f"Needs {'stairs' if need == 'stairs' else 'a ' + need} in the scene", _LIBRARY[need]
    return None


def _lines(scene, asked, before=""):
    """Every sentence with its places filled in: (line, text, missing, search)."""
    for line in book():
        state = _said_missing(line.needs, scene, before)
        if state is None or before and line.alone:
            continue
        options = [(line.text, *state)]
        for slot in dict.fromkeys(_SLOT.findall(line.text)):
            if slot == "it":
                continue
            filled = []
            for text, missing, search in options:
                for word, lacks, where in _fillings(slot, scene, asked):
                    text_ = text.replace("{" + slot + "}", word).replace("{it}", "them" if word in _PLURAL else "it")
                    filled.append((text_, missing or lacks, search or where))
            options = filled
        for text, missing, search in options:
            yield line, text, missing, search
    for name in scene.moves:
        yield Line(f'use "{name}"', "Your moves", place=-1), f'use "{name}"', "", ()


def _match(asked, words, last=False):
    """How well a written word fits these stems: 1 for the same word, less for the beginning of one or a mistyped one."""
    written, root = asked
    if root in words or written in words:
        return 1.0
    same = _SAME.get(written) or _SAME.get(root)
    if same and any(stem(word) in words for word in same):
        return 0.9
    if last or len(written) > 2:
        if any(word.startswith(written) or word.startswith(root) for word in words):
            return 0.85
    if len(written) > 3 and any(word.endswith(written) for word in words):      # a volleyball is a ball
        return 0.8
    if written in _forms():                                  # a word as it should be, for something else: "kick" is no mistyped "pick"
        return 0.0
    if any(wrong(written, word) is not None or len(root) > 3 and wrong(root, word) is not None for word in words):
        return 0.6
    return 0.0


@lru_cache(maxsize=1)
def _common():
    """stem -> how many lines have it: a word that many have says less."""
    count = {}
    for line in book():
        for word in {stem(word) for word in _words(line.text + " " + line.words)}:
            count[word] = count.get(word, 0) + 1
    return count


def _weight(asked):
    return 1.0 / math.sqrt(1.0 + _common().get(asked[1], 0))


_JOINT = re.compile(r"(?:\s*[,;]\s*(?:and\s+|then\s+)*|\s+(?:and\s+then|then|and)\s+)", re.I)


def parted(text):
    """(what is finished with the word that joins, what is being written): "waves, then tur" -> ("waves, then ", "tur")."""
    joint = None
    for joint in _JOINT.finditer(text):
        pass
    if joint is None or not text[:joint.start()].strip():
        return "", text
    head = text[:joint.start()].rstrip(" ,;")
    return head + (", then " if "then" in joint[0].lower() or not re.search(r"\band\b", joint[0], re.I) else " and "), text[joint.end():]


def _rank(text, scene, before, limit):
    asked = _asked(text)
    last = bool(text) and not text[-1].isspace()
    total = sum(map(_weight, asked)) or 1.0
    plain = " ".join(_words(text))
    found, seen = [], set()
    old = {" ".join(_words(one)): place for place, one in enumerate(scene.said)}
    for line, sentence, missing, search in _lines(scene, asked, before):
        own = {stem(word) for word in _words(sentence)}
        more = {stem(word) for word in _words(line.words + " " + line.group)}
        score, hits = 0.0, []
        for place, one in enumerate(asked):
            at_end = last and place == len(asked) - 1
            fit = max(_match(one, own, at_end), 0.7 * _match(one, more, at_end))
            score += fit * _weight(one)
            hits += [word for word in re.findall(r"\w+", sentence) if _match(one, {stem(word)}, at_end) >= 0.6]
        score /= total
        if asked and score < (0.4 if len(asked) == 1 else 0.5):
            continue
        key = " ".join(_words(sentence))
        if key in seen or before and key == plain:
            continue
        seen.add(key)
        score += 0.25 * bool(plain and key.startswith(plain)) + 0.12 * (key in old) - 0.2 * bool(missing)
        if before and line.needs == "hand":
            score += 0.5                        # it has just been picked up
        if before and not asked and before.lower().startswith(sentence):
            continue                            # not the same once more
        if before and not asked and sentence in _NEXT:
            score += 0.4 - 0.01 * _NEXT.index(sentence)
        found.append((-round(score, 3), bool(missing), len(own), line.place,
                      Found(before + sentence, line.group, missing, search, tuple(dict.fromkeys(hits)), line.alone)))
    found.sort(key=lambda one: one[:4])
    return [(-one[0], one[4]) for one in found[:limit]]


def suggest(text, scene=None, limit=40):
    """The sentences that fit what is written so far, the best first."""
    scene, text = scene or Scene(), text.lstrip()
    if not text.strip():
        return []
    before, rest = parted(text)
    whole = _rank(text, scene, "", limit)
    if not before:
        if not _asked(text):
            return []
        mine = [(1.05, Found(one, "You wrote this before", hits=tuple(
            own for own in re.findall(r"\w+", one) if any(_match(word, {stem(own)}, True) for word in _asked(text))))) for one in scene.said
                if all(_match(word, {stem(own) for own in _words(one)}, True) for word in _asked(text))][:3]
        found = [one for _, one in sorted(mine + whole, key=lambda one: -one[0])]
    else:                                       # the longer sentences that begin like this, then how this one can go on
        begun = " ".join(_words(text))
        found = [one for _, one in whole if " ".join(_words(one.text)).startswith(begun)]
        found += [one for _, one in _rank(rest, scene, before, limit)]
    result, seen = [], {" ".join(_words(text))}
    for one in found:
        key = " ".join(_words(one.text))
        if key not in seen:
            seen.add(key)
            result.append(one)
    return result[:limit]


def ideas(group, scene=None):
    """All sentences of a group, those that can be done now first."""
    found = [Found(text, line.group, missing, search, alone=line.alone)
             for line, text, missing, search in _lines(scene or Scene(), []) if line.group == group]
    return sorted({one.text: one for one in found}.values(), key=lambda one: bool(one.missing))


@lru_cache(maxsize=1)
def _vocabulary():
    known = {word for line in book() for word in _words(_SLOT.sub(" ", line.text) + " " + line.words)}
    return known | set(_STOP) | {noun for nouns in NOUNS.values() for noun in nouns} | set(SEATS) | set(WORN) | set(_SAME)


@lru_cache(maxsize=1)
def _forms():
    """The known words as they can be written: wave, waves, waving, waved."""
    known = set(_vocabulary())
    known |= {word[:-1] for word in known if len(word) > 3 and word.endswith("s")} | {word[:-2] for word in known if word.endswith(("ches", "shes", "sses"))}
    for word in list(known):
        bare = word[:-1] if word.endswith("e") else word
        known |= {word + "s", word + "es", bare + "ing", bare + "ed", bare + bare[-1] + "ing", bare + bare[-1] + "ed"}
        if word.endswith("y"):
            known |= {word[:-1] + "ies", word[:-1] + "ied"}
    return known


def spelled(text, names=()):
    """The text with mistyped words put right, as far as the words are known. `names`: of things and characters."""
    known = _vocabulary() | {word for name in names for word in _words(name)}
    common = _common()

    def right(match):
        word = match[0].lower()
        if word in known or word in _forms():
            return match[0]
        near = [(far, one[0] != word[0], sorted(one) != sorted(word), -common.get(stem(one), 0), one) for one in known if (far := wrong(word, one)) is not None]
        return min(near)[-1] if near else match[0]
    parts = re.split(r'("[^"]*")', text)        # names of moves stay as they are
    return "".join(part if number % 2 else re.sub(r"[A-Za-z]{3,}", right, part) for number, part in enumerate(parts))
