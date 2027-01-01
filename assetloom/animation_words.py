"""Directions in plain English for the live performance: "trips on a rock, looks around, then goes on tired".

`read` gives the steps in the order in which they happen. No AI and nothing online: it knows the words below, and says
which parts it did not understand.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re


@dataclass
class Step:
    kind: str                       # of the cue, see animation_take.LIVE
    name: str
    duration: float = 1.0
    amount: float = 1.0
    live: dict = field(default_factory=dict)
    after: float = 0.0              # seconds after the step before is over
    together: bool = False          # at the same time as the step before
    obstacle: bool = False          # place a rock under this jump once the actual arc is known


_NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
            "ten": 10, "half a": 0.5}
_NUMBER = r"(\d+(?:\.\d+)?|half a|a|an|one|two|three|four|five|six|seven|eight|nine|ten|a few|a couple of)"
_SECONDS = _NUMBER + r"\s*(?:s|secs?|seconds?|moments?)\b"
_FAR = _NUMBER + r"\s*(m|meters?|metres?|steps?|feet|ft)\b"
_SPLIT = re.compile(r"\s*(?:(?:[,;!\n]|\.(?!\d))+|\b(?:and then|after that|afterwards|then|and|but|before|while|as)\b)\s*", re.I)
_MOODS = (
    ("limping", r"\b(limp\w*|hobbl\w+|hurts? (?:\w+ )?(?:left |right )?(?:leg|foot|knee|ankle)|injured|twist\w* (?:\w+ )?(?:left |right )?ankle)\b"),
    ("tired", r"\b(tired\w*|exhausted|worn out|out of breath|weary|wearily|sleepy)\b"),
    ("sad", r"\b(sad\w*|depressed|disappointed|upset|gloomy)\b"),
    ("happy", r"\b(happy|happily|cheerful(?:ly)?|joyful\w*|glad\w*|excited\w*)\b"),
    ("proud", r"\b(proud\w*|confiden\w+|brave\w*)\b"),
    ("angry", r"\b(angry|angrily|furious\w*|mad|annoyed)\b"),
    ("scared", r"\b(scared|afraid|frightened|nervous\w*|terrified|panic\w*|anxious\w*|fearful\w*)\b"),
    ("cold", r"\b(cold|freez\w+|shiver\w*|chilly)\b"),
    ("dizzy", r"\b(dizzy|drunk\w*|dazed|woozy|tipsy|stagger\w*|sways?|swaying)\b"),
    ("sneaking", r"\b(sneak\w*|creep\w*|tiptoe\w*|stealth\w*|quietly)\b"),
    ("old", r"\b(old|elderly|frail)\b"),
    ("normal", r"\b(normal\w*|recovers?|feels? (?:better|fine)|shakes? it off|as before)\b"),
)
_GESTURES = (
    ("open it", r"\b(?:opens?|opening|unfolds?|puts? up) (?:up )?(?:the|her|his|their|an?|that|this) (?:\w+ )?(?:umbrella|parasol|brolly|sunshade)\b"),
    ("close it", r"\b(?:closes?|closing|shuts?|folds?(?: up)?|takes? down) (?:up )?(?:the|her|his|their|an?|that|this) (?:\w+ )?(?:umbrella|parasol|brolly|sunshade)\b"),
    ("switch hands", r"\b(?:switch|chang|swap)\w* hands?\b|\b(?:in|into|to) (?:the|her|his|their) other hand\b"
                     r"|\bfrom one hand (?:in)?to the other\b"),
    ("wave", r"\b(wav(?:e|es|ing)|greets?|says? (?:hi|hello|goodbye))\b"),
    ("point", r"\bpoint(?:s|ing)?\b"),
    ("cheer", r"\b(cheer(?:s|ing)?|celebrat\w+|raises? (?:\w+ )?(?:arms|hands))\b"),
    ("clap", r"\b(clap\w*|applaud\w*)\b"),
    ("hands on hips", r"\bhands? on (?:\w+ )?hips?\b"),
    ("shrug", r"\bshrug\w*\b"),
    ("shake the head", r"\b(shak(?:es?|ing) (?:\w+ )?head|says? no)\b"),
    ("nod", r"\b(nod(?:s|ding)?|says? yes|agrees?)\b"),
    ("cover the face", r"\b(cover\w* (?:\w+ )?face|cry|cries|crying|facepalm\w*)\b"),
    ("phone", r"\b(phone|calls?|calling)\b"),
    ("check the time", r"\b(watch|(?:checks?|looks? at) the time)\b"),
    ("duck", r"\b(duck(?:s|ing)?|ducks? under)\b"),
    ("put it down", r"\b(?:puts?|lays?|sets?|places?) (?:\w+ ){1,3}?(?:back )?down\b|\bputs? down\b"
                    r"|\b(?:puts?|lays?|sets?|places?) (?:\w+ ){1,3}?on the (?:ground|floor|grass|sand)\b"),
    ("drop it", r"\bdrops? (?:it|the|a|that|this|his|her|their|them|both|everything|all)\b|\blets? go\b"
                r"|\blets? (?:\w+ ){1,3}?(?:go|fall)\b"),
    ("throw", r"\b(?:throws?|tosses|toss|hurls?|flings?)\b"),
    ("pick something up", r"\bpick(?:s|ing)? (?:\w+ ){0,3}?up\b|\bpick(?:s|ing)? up\b"),
    ("swing", r"\b(?:swings?|swinging|strikes?|chops?)\b|\bhits (?:with|out)\b"),
    ("hammer", r"\b(?:hammers|hammering|pounds?|pounding|bangs?|banging)\b"),
    ("shake it", r"\bshak(?:es?|ing) (?:it|(?:the|a|that|this|her|his|their) \w+)\b(?! off)(?!.*\bhands?\b)"),
    ("sit on the ground", r"\b(?:sit\w*|sat|rests?|flops?)\b.*\b(?:ground|floor|grass|earth|sand)\b"),
    ("sit", r"\b(sits?|sitting|sat|takes? a seat)\b"),
    ("crouch", r"\b(crouch\w*|squat\w*|kneel\w*)\b"),
    ("bow", r"\bbow(?:s|ing)?\b"),
)
TOGETHER = (
    ("shake hands", "Shakes hands", 2.0, r"\b(shak\w* (?:\w+ ){0,2}?hands?\b(?! on)|handshake)"),
    ("high five", "High five", 1.2, r"\bhigh[- ]?fiv\w*"),
    ("give", "Gives it to", 1.6, r"\b(?:gives?|hands|pass(?:es)?) (?:\w+ ){1,3}?to\b|\bhands? (?:\w+ ){0,2}?over\b"),
    ("hug", "Hug", 2.5, r"\b(hug\w*|embrac\w*|cuddl\w*)\b"),
    # somebody else gets it: "is pushed" and "a push from behind" happen to the character itself
    ("push", "Pushes", 1.5, r"(?<!\ba )(?<!\bis )(?<!\bgets )\b(?:push(?:es|ing)?|shov(?:es?|ing)|knocks?)\b(?! from)"),
)
def opens(text: str) -> bool:
    """Whether the words open or close something that is in the hand: an umbrella."""
    return any(re.search(words, text, re.I) for name, words in _GESTURES if name in ("open it", "close it"))


SECONDS = {"put it down": 2.6, "drop it": 1.0, "throw": 1.3, "swing": 1.3, "hammer": 2.0, "shake it": 1.6, "switch hands": 1.3, "open it": 1.5, "close it": 1.5, "nod": 1.4, "shrug": 1.3, "pick something up": 2.6, "bow": 1.8, "duck": 1.2, "sit": 5.0, "sit on the ground": 6.0}     # how long a gesture takes
_EXTRA = re.compile(r"\b(the|he|she|they|it|him|her|them|self|character|person|runner|girl|boy|man|woman|again|just|really|very|bit|little|"
                    r"suddenly|slightly|almost|nearly|up|down|on|goes|go|keeps?|going|continu(?:es?|ing)|running|run|runs|walk|walks|walking|"
                    r"gets|get|becomes|feels|starts|to|is|a|an|with|of|in|at|for|his|their|by|from|moment|second|seconds)\b|[^a-z]", re.I)


def _number(text):
    text = text.lower()
    return {"a few": 3.0, "a couple of": 2.0}.get(text) or float(_NUMBERS.get(text, 0) or text)


def _seconds(clause, otherwise):
    found = re.search(r"\bfor (?:about )?" + _SECONDS, clause, re.I)
    return max(0.1, min(60.0, _number(found[1]))) if found else otherwise


def _metres(clause, otherwise):
    found = re.search(_FAR, clause, re.I)
    if not found:
        return otherwise
    unit = {"s": 0.75, "f": 0.305}.get(found[2][0].lower(), 1.0)
    return max(0.3, min(50.0, _number(found[1]) * unit))


def _side(clause):
    found = re.search(r"\b(left|right)\b", clause, re.I)
    return found[1].lower() if found else ""


_THING = r"(?:rock|stone|pebble|ball|thing)"
_PICKS = (rf"\b(?:pick\w*|lift\w*|grab\w*|tak\w+) (?:up )?(?:a|the|that|this|his|her|their|its) (?:\w+ )?{_THING}\b"
          rf"|\bpick\w* (?:a|the|that|this) (?:\w+ )?{_THING} up\b|\bpick\w* (?:it|that|this|one) up\b")
_TO_THING = rf"\b(?:walk\w*|go\w*|run\w*|step\w*|com\w+) (?:up |over )?to (?:a|the|that|this) (?:\w+ )?{_THING}\b"


def _clause(text):
    """The steps of one part of the sentence."""
    has = lambda pattern: re.search(pattern, text, re.I)    # noqa: E731
    side, found = _side(text), []
    sign = -1.0 if side == "right" else 1.0
    falls = bool(has(r"\bfalls?\b|\bfell\b|\bcollaps\w+|\bfaints?\b|\bgoes down\b|\bknocked (?:over|down)\b"))
    caught = has(r"\b(almost|nearly)\b")
    falls = falls and not caught
    hard = 1.4 if has(r"\b(hard|badly|strong\w*|violent\w*|big|high)\b") else 0.7 if has(r"\b(soft\w*|gent\w*|light\w*|small|slightly|a little)\b") else 1.0
    pause = _seconds(text, 1.5)
    down = {"fall": True} if falls else {}
    for act, name, seconds, words in TOGETHER:
        if has(words):                          # who it is with, the scene knows
            shove = act == "push"
            over = shove and (falls or has(r"\b(over|down|to the (?:ground|floor))\b")) and not caught
            found.append(Step("meet", name, _seconds(text, seconds), hard if shove else 1.0,
                              {"act": act, "said": text, **({"fall": True} if over else {})}))
            return found
    if has(_PICKS):                             # a thing that is there: it goes to it and has it in its hand afterwards
        found.append(Step("rock", "Picks up a rock", 1.5, 1.0, {"carry": True, **({"side": "l"} if side == "left" else {})}))
        return found
    if has(_TO_THING) and not has(r"\btrip\w*|\bstumbl\w*|\bfall\w*|\bslip\w*"):
        return found                            # what it does there comes next, and takes it there
    if has(r"\bslip\w*|\bslid\w*|\bbanana\b|\bice\b"):
        found.append(Step("rock", "Slippery spot", pause, hard, {"slick": True, **down}))
    elif has(r"\btrip\w*|\bstumbl\w*|\brocks?\b|\bpebbles?\b|\bstones?\b") and not has(r"\bjump\w*|\bhops?\b|\bleaps?\b"):
        found.append(Step("rock", "Rock", pause, hard, down))
    elif has(r"\bpush\w*|\bshov\w*|\bhit\b|\bbump\w*|\bknocked\b|\bpunch\w*"):
        way = (0.0, -sign * 2.6, 0.0) if side else (-2.6, 0.0, 0.0) if has(r"\b(front|back ?wards?)\b") else (2.6, 0.0, 0.0)
        name = f"Push from the {side}" if side else "Push from the front" if way[0] < 0 else "Push from behind"
        found.append(Step("push", name, pause, hard, {"push": list(way), "own": True, **down}))
    elif falls:
        found.append(Step("push", "Falls down", pause, 1.0, {"push": [1.2, 0.0, 0.0], "own": True, "fall": True}))
    if has(r"\bjump\w*|\bhops?\b|\bleaps?\b"):
        found.append(Step("jump", "Jump", 0.8, hard))
    gesture = next((name for name, words in _GESTURES if has(words)), "")
    if gesture:
        # at whom, and which of the things it carries: the scene knows
        at = {"said": text} if gesture in ("put it down", "drop it", "throw", "swing", "hammer", "shake it", "switch hands", "open it", "close it") else {}
        found.append(Step("gesture", gesture.capitalize(), _seconds(text, SECONDS.get(gesture, 1.8)),
                          live={"gesture": gesture, **({"side": "l"} if side == "left" else {}), **at}))
    if gesture not in ("check the time", "sit on the ground") and has(r"\blook\w*|\bglanc\w*|\bstar(?:es?|ing)\b|\bchecks? (?:left|right|behind|around)\b"):
        seconds = _seconds(text, 1.2)
        if has(r"\baround\b|\babout\b|\bboth\b"):
            found += [Step("look", "Looks left", seconds, live={"own": [8.0, 20.0, 1.4]}),
                      Step("look", "Looks right", seconds, live={"own": [8.0, -20.0, 1.4]})]
        else:
            where = "behind" if has(r"\b(behind|back)\b") else side or ("up" if has(r"\b(up|sky)\b") else
                                                                       "down" if has(r"\b(down|ground|floor|feet)\b") else "")
            own = {"left": [4.0, 20.0, 1.4], "right": [4.0, -20.0, 1.4], "behind": [-20.0, 12.0 * sign, 1.4], "up": [20.0, 0.0, 14.0],
                   "down": [3.0, 0.0, 0.0]}.get(where)
            if own:
                found.append(Step("look", f"Looks {where}", seconds, live={"own": own}))
    elif has(r"\bturn\w*|\bveers?\b|\bheads?\b|\bgoes (?:left|right|back)\b|\b(?:walk|run)s? (?:left|right|back)\b|" + _FAR):
        far = _metres(text, 0.0)
        if has(r"\b(around|back)\b"):
            found.append(Step("go", "Turns around", 0.001, live={"own": [-(far or 4.0), 1.0 * sign, 0.0]}))
        elif side:
            found.append(Step("go", f"Turns {side}", 0.001, live={"own": [1.0, sign * (far or 4.0), 0.0]}))
        elif far:
            found.append(Step("go", f"Goes {far:g} m", 0.001, live={"own": [far, 0.0, 0.0]}))
    if has(r"\bstops?\b|\bwaits?\b|\bpauses?\b|\bstands? still\b|\bfreezes\b|\brests?\b|\bthinks?\b|\bcatch\w* (?:\w+ )?breath\b"):
        found.append(Step("wait", "Stop and wait", _seconds(text, 1.5)))
    pace = (1.35 if has(r"\b(fast\w*|speeds? up|hurr\w+|quick\w*|sprint\w*)\b") else
            0.65 if has(r"\b(slow\w*)\b") else 0.0)
    if pace:
        found.append(Step("pace", f"Speed {pace:.0%}", 1.0, pace))
    for mood, words in _MOODS:
        if has(words):
            if mood == "cold" and has(r"\bfreezes\b"):
                continue
            mood = f"limping {side or 'left'}" if mood == "limping" else mood
            found.append(Step("mood", mood.capitalize(), 1.0, live={"mood": mood}))
            break
    return found


def alone(steps):
    """With nobody else in the scene, a push is one that the character gets itself."""
    return [Step("push", "Falls down" if step.live.get("fall") else "Push from behind", step.duration, step.amount,
                 {"push": [2.6, 0.0, 0.0], "own": True, **({"fall": True} if step.live.get("fall") else {})}, step.after, step.together)
            if step.kind == "meet" and step.live["act"] == "push" else step for step in steps]


def read(text, scene=None):
    """(steps, parts that were not understood). `scene`: says what a part of the sentence does with the things of the scene,
    like a door, or None."""
    steps, unknown = [], []
    # Save quoted names before splitting: a user can call a move "duck and turn".
    names = []

    def named(match):
        names.append(match[1].strip())
        return f"@{len(names)}@"

    text = re.sub(r'\b(?:use|perform|do)\s+["“]([^"”\n]+)["”]', named, text, flags=re.I)
    joints = [match[0] for match in _SPLIT.finditer(text)]
    for i, clause in enumerate(_SPLIT.split(text)):
        clause = clause.strip()
        if not clause:
            continue
        wait = re.search(r"\b(?:after|in) (?:about )?" + _SECONDS, clause, re.I) or re.search(_SECONDS + r" later\b", clause, re.I)
        after = _number(wait[1]) if wait else 0.0
        if wait:
            clause = clause.replace(wait[0], " ")
        label = re.fullmatch(r"@(\d+)@", clause.strip())
        if label and 1 <= int(label[1]) <= len(names):
            found = [Step("move", names[int(label[1]) - 1])]
        elif scene is not None and (use := scene(clause)) is not None:
            found = [Step("scene", clause.strip().capitalize(), 6.0, live={"use": use})]
        else:
            found = _clause(clause)
        before = steps[-1] if steps else None
        if before and before.kind in ("rock", "push") and not before.live.get("hop") and not after:      # more about the same accident
            if re.search(r"\b(almost|nearly|catch\w*|caught|figur\w+|think\w*|thinks|realiz\w+|confused)\b", clause, re.I):
                before.duration = _seconds(clause, before.duration)
                continue
            if len(found) == 1 and found[0].name == "Falls down":
                before.live["fall"], before.duration = True, _seconds(clause, before.duration)
                continue
        if re.search(r"\bover (?:the |a |an )?(?:rock|stone|pebble)\b", clause, re.I):
            for step in found:
                if step.kind == "jump":
                    step.obstacle = True
        if after and not found and not _EXTRA.sub("", clause):      # "after 2 seconds, ..."
            steps.append(Step("", "", after=after))
            continue
        if not found:
            if _EXTRA.sub("", clause):
                unknown.append(clause)
            continue
        found[0].after = after
        found[0].together = bool(i and re.search(r"\b(while|as)\b", joints[i - 1], re.I))
        for step in found[1:]:                  # said in one breath
            step.together = step.kind in ("mood", "pace")
        steps += found
    result, more = [], 0.0
    for step in steps:
        if not step.kind:
            more += step.after
            continue
        step.after, more = step.after + more, 0.0
        result.append(step)
    return result, unknown
