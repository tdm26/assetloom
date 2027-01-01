import math

import pytest

from assetloom import animation_places as places, animation_take as motion

DOOR = {"part": "leaf", "hinge": [0.0, 0.0], "way": 0.0, "wide": 0.9, "grip": 0.8, "high": 1.0, "out": 0.05, "low": 0.0, "tall": 2.0,
        "most": [-1.5, 1.5]}
THING = {"name": "Door", "at": [2.0, 1.0], "turn": math.pi / 2, "ground": 0.0, "mid": [0, 0], "doors": [DOOR]}


def told(**live):
    take = motion.Take("a.blend", "Scene", "April", 1, 60, 30)
    take.cues.append(motion.Cue("gesture", 1.0, 2.5, "Opens", live={"gesture": "door", **live}))
    return take


def test_a_door_goes_with_its_thing():
    (away, door), = places.doors([THING], {"Door": {"to": [5.0, 0.0], "turn": math.pi / 2}}, (5.0, 2.0), 1.7)
    assert door["hinge"] == (5.0, 0.0) and math.cos(door["way"]) == pytest.approx(-1.0) and away == pytest.approx(2.0)
    assert places.doors([THING], {"Door": {"gone": True}}, (0, 0), 1.7) == []


@pytest.mark.parametrize("person", [(0.5, -2.0), (0.5, 2.0), (-2.0, -0.6), (3.0, 1.0)])
@pytest.mark.parametrize("most", [[-1.5, 1.5], [0.0, 1.5], [-1.5, 0.0]])
def test_it_stands_out_of_the_way_of_the_leaf_and_reaches_the_handle(person, most):
    door = places.door_in_world({**THING, "at": [0, 0], "turn": 0.0}, {}, {**DOOR, "most": most})
    use = places.use_door(door, 0.0, person, 1.7)
    spot, to = use["seat"][:2], use["door"]["to"]
    assert to in most and abs(to) > 1.0
    assert places.side_of(door, spot) == places.side_of(door, person) and "via" not in use
    assert min(places._leaf_from(door, to * k / 20, spot) for k in range(21)) > 0.14 * 1.7
    assert math.dist(spot, (0.8, 0.0)) < 0.45 * 1.7
    if most == [-1.5, 1.5]:                     # away from it, so that it can walk on
        assert to * places.side_of(door, person) < 0


def test_an_open_door_is_closed_from_where_its_handle_is():
    door = places.door_in_world({**THING, "at": [0, 0], "turn": 0.0}, {}, DOOR)
    use = places.use_door(door, 1.5, (0.5, -1.0), 1.7)
    assert use["door"]["to"] == 0.0 and math.dist(use["seat"][:2], (0.06, 0.8)) < 0.45 * 1.7
    assert places.side_of(door, use["seat"]) == 1 and use["via"][0] == pytest.approx(0.495)


def test_hands_that_hold_something_are_not_used():
    door = places.door_in_world({**THING, "at": [0, 0], "turn": 0.0}, {}, DOOR)
    assert places.use_door(door, 0.0, (0.5, -2.0), 1.7, hands=("l",))["door"]["hand"] == "l"
    assert places.use_door(door, 0.0, (0.5, -2.0), 1.7, hands=()) is None


def test_it_walks_on_through_the_opening():
    door = places.door_in_world({**THING, "at": [0, 0], "turn": 0.0}, {}, DOOR)
    use = places.use_door(door, 0.0, (0.5, -2.0), 1.7, through=True)
    way = use["door"]["through"]
    assert [round(point[0], 3) for point in way] == [0.486] * 3 and way[0][1] < 0 < way[1][1] < way[2][1]
    take = told(**use)
    again = motion.from_dict(motion.to_dict(take)).cues[0].live
    assert again["door"]["through"] == way and again["seat"] == pytest.approx(use["seat"])
    assert places.door_angle([take], door, 0.5) == 0.0 and places.door_angle([take], door, 2.0) == use["door"]["to"]


@pytest.mark.parametrize("live", [{}, {"seat": [0, 0, 0], "face": 0.0}, {"door": {"thing": "a", "part": "b", "to": 1.0}},
                                  {"seat": [0, 0, 0], "face": 0.0, "door": {"thing": "", "part": "b", "to": 1.0}}])
def test_a_door_cue_says_which_door(live):
    with pytest.raises((ValueError, KeyError)):
        motion.from_dict(motion.to_dict(told(**live)))


def test_the_chair_at_the_table_that_is_free():
    room = {"name": "Room", "at": [0, 0], "turn": 0.0, "ground": 0.0, "seat": None,
            "tables": [{"name": "table", "mid": [0, 0], "size": [1.4, 0.8]}],
            "seats": [{"name": "chair", "mid": [-0.4, -0.7], "front": math.pi / 2}, {"name": "chair", "mid": [0.4, -0.7], "front": math.pi / 2},
                      {"name": "chair", "mid": [0.0, 0.7], "front": math.pi / 2}, {"name": "sofa", "mid": [-3.0, 0], "front": 0.0}]}
    me, other = motion.Take("a", "S", "A", 1, 60, 30), motion.Take("a", "S", "B", 1, 60, 30)
    seat, why = places.free_chair([room], {}, [me, other], "A", (-2, -1))
    assert seat["part"] == 0 and why is None
    other.cues.append(motion.Cue("gesture", 0, 5, "Sit", live={"gesture": "sit", "seat": [-0.4, -0.3, 0], "face": math.pi / 2}))
    assert places.free_chair([room], {}, [me, other], "A", (-2, -1))[0]["part"] == 1
    assert places.free_chair([{**room, "seats": room["seats"][2:]}], {}, [me], "A", (0, 0))[0] is None     # one looks away, one is far off
    assert "no table" in places.free_chair([{**room, "tables": []}], {}, [me], "A", (0, 0))[1]


def test_a_hat_goes_to_the_edge_of_the_table_where_no_chair_stands():
    table = {"name": "table", "at": (0.0, 0.0), "turn": 0.0, "wide": [0.7, 0.4], "floor": 0.0, "high": 0.75}
    chair = {"at": (0.0, -0.6), "size": (0.5, 0.5)}
    place, stand, face = places.lay_on(table, [chair], (0.0, -2.0), 1.7)
    assert abs(place[0]) < 0.7 and abs(place[1]) < 0.4 and place[2] == 0.75 and math.dist(stand[:2], chair["at"]) > 0.4
    assert math.dist(place[:2], stand[:2]) < 0.45 and math.cos(face - math.atan2(place[1] - stand[1], place[0] - stand[0])) > 0.99
    assert places.lay_on({**table, "high": None}, [], (0, -2), 1.7) is None
