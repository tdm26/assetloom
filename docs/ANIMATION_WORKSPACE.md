# Animation workspace

## Data ownership

The export worker reads the installed Blender scene's frame limits. It samples the rig into RAM up to 128 MiB, then uses a temporary disk-backed array beside the destination for larger sets. Final Action creation still consumes Blender memory proportional to the animated channels and frames. Both paths check for cancellation and use the same independent output file.

The saved Blender scene owns source motion, materials, rigs, morphs, and constraints. AssetLoom opens that scene in a dedicated background Blender process and uses Blender's dependency graph to evaluate the pose. AI Motion Studio's rig mapping supplies semantic handles when the add-on is installed. Playback still uses the Action Slot and NLA assignment saved in the scene. The Animation tab needs Blender 5. The integration was exercised on Blender 5.0.1 and AI Motion Studio 0.364.0.

An `.altake` file has a version, source path, scene and rig names, frame range, frame rate, and an ordered set of cues. Each cue has a stable ID, position, duration, enable state, and its own recording or clip reference. A saved motion clip references the Action and its slot identifier in the same source file. Reopening a take after changing the source's Action names can require recreating those clip references.

Preview evaluation restores edited inputs before each frame. A cue applies offsets or a compatible saved performance to the source. Clip joins align available root translation and blend the supported transforms over a short interval. Source-only comparison uses the same moment on the original clock. Responsive mesh reduces subdivision and prioritizes the actor within its interactive geometry budget. Full mesh includes large objects at the scene's saved viewport detail. The private process streams evaluated positions, normals and topology over a mapping. When a frame exceeds the map, Blender closes the overflow file in the session's temporary directory before announcing the frame. Qt checks the expected tail size and combines both parts before requesting another frame. A Blender regression sends a 680 by 680 subdivision grid through a 512-byte map and checks the full packet length. A Genesis 9 idle card also played through Qt's overflow path with the hand hold active.

Export evaluates the take at source frame rate and writes a new slotted Action in a separate `.blend`. The source Action and prior NLA data remain recoverable in the copied project. Source paths stay relative to their new file location when Blender remaps them. The source file is unchanged. Independent scene-object animation and time-driven morph keys keep their scene timing. A long take, a complex rig with expensive dependencies, or heavy hair may slow the stage or omit a mesh from the preview. The Blender copy uses the original scene detail settings.

## Design character appearance

**Reload source** and **Open take** resolve the rig name against known DAZ characters, including versioned files such as April-v1.duf. The first uniquely resolved actor in the directed cast is refreshed. An ambiguous name is skipped. The worker checks the rig, source identity when recorded, and mesh layout before applying the Design data to its private copy. A missing model or incompatible mesh falls back to its saved look.

The session reads saved Design dials and prepares content-addressed skin, eye and cutout maps in a temporary folder. It offsets the basis and relative shape keys by the same amount, preserving the take's Action, drivers and rig. The source scene and take stay on disk as saved. This refresh runs again on reopening the take. It can take about a minute on a large DAZ library.

The three previews use the character's diffuse skin detail. The garment preview has its own coverage. Animation filters transparent eye layers, follows the evaluated seam, and uses the source iris image. Blender renders use the imported shader graphs. The shared importer handles base vertex morphs, with DAZ's extra subdivision-only HD detail outside this preview.

## Choosing an animation

The Animation character importer now adds the same configured DAZ content libraries used by Design and Tailor to Diffeomorphic's search paths. Its cached character and scene names include those roots, so an earlier preview made without a custom library does not get reused for the new import. In the Blender bridge, a dial is cleared only after its shape has been baked into the base character. Active controls with no body delta/formula, and morphs whose vertex count belongs to a graft, stay available to Diffeomorphic on their own mesh. Geografts also skip the ordinary add-on shape-fit pass, which could apply a second body fit after their own DAZ binding and AutoFollow. This matters for April's active **PP_Cameltoe1** controller: the Genesis controller has no body deltas, while its Platinum Palace graft morph has 3,203 vertices and DAZ auto-follow enabled.

The scene builder resolves the outer DAZ content root before nested product folders. An actual Genesis 9 library with `People/data` and `People/Runtime` was missing the shared geometry for both **Emma Casual Wear Hoodie** and **80s Valley Leggings G9** until the outer library was included. Both then loaded on **RA Fast Run G9F**, with a pebble strike at 0.68 s and a recorded pull that could be repeated and undone. The scene cache revision changed. Partial outfits preview under their own filenames so opening the fully dressed card retries the missing items. Pinned scenes for saved takes retain their paths.

Without an open scene the tab shows the cards of the library's Animation category (`ui/animation_cards.py`), with the adult and copy settings of the Local tab. A chosen card needs a Blender scene. `animation_library.py` finds the plain character the animation is made for, and `hosts/blender/animation_library.py` puts the two together with the bridge's `daztransfer` and Diffeomorphic in a background Blender. The scenes are kept in `.assetloom/animation`: each character once in `characters`, and the last 12 animations. A scene that a take was saved for (a `.keep` file next to it) stays. *Played by* turns the cards into the library's characters: the chosen one (setting `animation_actor`) plays every animation, and one made for another generation is fitted by Diffeomorphic. *Wears* does the same for clothes, hair and accessories (setting `animation_wears`); what can't be put on is named and left out. The last 6 characters, dressed ones included, are kept. A changed animation or character file gives another scene name, so nothing old is shown.

## Live performance

**Keep a hand here** records a version 5 `pin` cue. The UI converts the displayed hand tip to a world-space target. The actor solver positions the end of the hand at this target and solves for the arm and trunk with the existing leg-reach bounds. The hold blends in and out, weakening outside the reachable arm length. It constrains position, leaving hand rotation free. The point is fixed in the scene and does not attach to a moving object. The same solver supplies the private playback and the exported copy. The Genesis 9 idle card test checked the hand location, moving the ring and undoing the edit. The measured error at 0.6 s was 0.00023 scene units; the edited hold at 0.55 s had 0.00028 scene units of error.

The `animation_moves` setting stores labels and paths only. On opening Animation or changing actors, AssetLoom avoids reading gesture contents until the user chooses a name or submits a direction. Each sentence reads every named move once before adding any cues. A missing file prevents a partial direction. The Qt test recreated Animation from serialized settings between the run and walk and played the named move on the walker.

The worker reports a cue ID and the time the feet settled during an editable standing pause. **Go on now** uses the displayed performance time minus that moment. **Wait +1 s** adds to the same pause. A new instruction gets a `sequence` ID and each group of simultaneous directions gets a `beat`. A change in the pause shifts later beats in the group. An independently placed action stays put. Earlier take files default to ungrouped cues. A location in the scene stays fixed, so a changed path can still miss a rock.

Live check with the Genesis 9 run and AI Motion Studio. The runner settled at 2.83 s. Continuing 0.70 s later moved the subsequent wave from 6.60 to 4.30 s. Undo restored the stance. A separate walk test inserted the saved half-second chest pull at 0.40 s with `use "Shoulder sweep", then wave`. The wave began at 0.90 s, and Undo removed the complete direction. The command only refers to moves saved or opened explicitly in this session.

The `.almove` gesture files use the existing take reader and atomic writer. They store performed cues relative to the first selected action, without a source path or a rig name. Grabs use semantic roles and offsets relative to character height. Directions local to the actor travel with the move. Fixed scene positions, props and Action references belong to their original take. The Qt card test saved a chest pull from **RA Fast Run G9F**, closed the private session, loaded **AOI G9F Walk** and replayed the move at 0.40 s. The chest moved by 0.201 scene units at 0.55 s, and Undo restored the original pose within 0.0001 units.

Library check on **AOI G9F Walk** using the plain character. A pebble strike at 0.47 s led to a look back at 4.60 s. A repeated chest grab near the end of the short walk extended the take to 5.63 s. Undo restored the shorter version and the DAZ source checksum matched. The **RA Fast Run G9F** jump take also round-tripped through a take file. Reopening the exported Blender copy showed the rock and the new Action. At 0.8 s the chest, pelvis, head, left hand and left foot positions matched the tested preview exactly.

**Repeat here** makes independent copies of the selected actions with new IDs. The recorded points, spacing and timing stay together. Source gestures and clips use the source clock. Live pulls, pushes and directions use the performed clock. Each replay, including any extra running time it needs, is one undo operation. Ground, rock and measured recovery cues refer to particular scene locations.

For “jump over a rock” the private Blender worker looks up the actual jump by cue ID and projects the pelvis at the peak of flight onto the evaluated ground. The resulting rock has its own world position and can be dragged. The next instruction waits for the landing. A missed jump reports the missing placement. A rock under a successful jump has no strike time.

**Cue on foot contact** samples the remaining source performance at its frame rate, including the endpoint. The worker tests for cancellation every sample. The search evaluates source edits and clips. Live events such as a deflected path use the separate live foot collision solver.

The Genesis 9 library check opened **RA Fast Run G9F** via its Qt card in an isolated scene cache with AI Motion Studio routing. A trip, two looks and a limp changed the chest position by 0.121 scene units at 0.8 s. Undo restored the sampled position exactly. In a second take the jump began at 0.40 s, cleared the rock and started the wave at 1.03 s. A repeated chest pull at 1.50 s changed the pose compared with the same moment after Undo.

*Grab like a doll*, *Push*, *Drop a rock* and *Keep going* are cues of the kinds `grab`, `push`, `rock` and `extend` (take version 4). They live on the performed clock. All older cues keep their place on the clock of the source motion, so the list shows for each cue when it happens in the performance.

`hosts/blender/animation_doll.py` (numpy only) plays the source motion, with the older cues in it, forward in steps of 1/60 s. After a push or a foot that meets a rock the body is an inverted pendulum. The point it is falling to decides which foot steps, where to, and how often. Then the character gathers its feet, looks at what happened for *Pause after* seconds, and joins the source motion again from the place where it stands. A pull is solved for the whole trunk and arm, and both legs follow. The result depends on the take alone, so scrubbing, preview and export agree, and moving a rock changes everything after it.

A rock with `hop` is seen: `_hop` starts a jump in time, so that the character is highest above it, wherever the rock is dragged. *Jumps over it* in the list sets it. ("jumps over a rock" in words is a jump at once, with the rock put under its flight, see `under_jump`.) A big rock still trips somebody who walks slowly.

A pull that goes further than a part can give takes the whole body along: the character loses its balance and steps that way, and stays there until it is let go. While the hand still pulls, Blender continues a branch of the performance from where the pull began. The pull is stored the way the character felt it, so the replay is the same as what was on the screen.

With *Falls down* on a rock or a push, the character takes a short last step and goes to the ground. `animation_fall.py` holds that as a line of moments (hips, trunk, feet, hands) with a smooth curve through them that never overshoots, starting from the pose at that instant: forward onto hands and knees and flat, or backward onto the seat when it moves backward. It lies for a moment that grows with *Pause after*, and gets up the way people do, over one knee or a squat.

*Slippery spot* is a rock with `slick`: the foot that steps on it shoots ahead, and the trunk stays behind.

The character can also be told what to do (cue kinds `go`, `look`, `wait`, `jump`, `pace`). `go` turns the ground under the source motion around the foot that stands, no faster than the grip of the feet allows, and slows down for a curve that is too tight. With *Waits there* it stops at the place. `wait` uses the same catching steps without the stagger. `jump` crouches, flies a parabola with the speed it had while the source motion runs slowly, and lands; a jump clears a rock that lies there. `pace` sets the speed of the source motion from then on. When less than 3 seconds are left, the page adds *Keep going* first.

`animation_doll_rig.py` reads the source motion once with the character's modifiers switched off, and puts the pose on the rig: FK bones, active hand and foot IK controls with their poles, and the bone that carries the hips. The page sends only the time, the take after it changed, and the pull under the mouse. Export bakes the same frames and adds the rocks as meshes.

When the source motion only stands, `go` lets the character walk with steps of its own (mode WALK). The clock of the source motion waits meanwhile, and goes on at the new place.

*Use the ground* is a cue (`ground`) that reads the top of the scene's props once into a search tree. Each foot of the source motion then rises or sinks on its way to where it comes down next, clears what is in between, and the hips follow. The highest step is 36 % of the character's height. Without the cue the ground is one flat height, taken from where the feet of the source motion come down.

With that cue the character also looks where it is going (`_clear`, `_around`): it turns away from walls, furniture and edges that are too deep to step down, slower when it gets tight. When there is no way past, it runs into the thing, staggers back, walks a few steps to where the way is free and goes on. After four times it stays there. The way around is found step by step and is not a planned route. The soles lie on slopes.

A `mood` cue changes the way the character moves from that moment on: `MOODS` holds for each mood how the trunk bends, how far the head hangs, how fast the source motion runs, how much the arms swing or where they go, and what comes and goes by itself (swaying, shivering, glancing around, wandering off the straight line). A limp follows the feet: the clock hurries while the bad leg carries the body, and the trunk leans over it. The feet of the source motion stay where they are. *Strength* sets how much of the mood is seen.

A `gesture` cue (`GESTURES`) points arms and forearms in directions seen from the character, and bends trunk and head, for as long as it lasts. The legs go on meanwhile. For the ones in `STANDING` (bow, crouch, pick something up, sit) the character stops first. *Sit* uses what stands behind the character when its height suits (`_seat`), else a chair that is only thought of; *Sit on the ground* goes all the way down. Both lean forward on the way and tip the hips back at the end, because DAZ thighs fold only about 115°. Hands don't hold anything.

A rock that a foot hits rolls ahead and comes to rest, less far the bigger it is; it is keyframed in the exported copy. Its handle stays where it was put.

### Several characters

*Add a character…* builds the chosen card's own scene first and then `join` (`hosts/blender/animation_cast.py`) appends it to a copy of the open one, under an Empty beside the others. Each rig keeps the range of its own motion in the property `assetloom_range`. A take (version 6) holds the character that is directed and in `others` one take for each of the rest; `directing` puts another one in front. `place` moves the whole character: `stand` puts an Empty above its top object. The others are worked out once after a change and only shown while one is directed, so they cost little per frame. All start at the same moment. Rigs that follow another rig, such as clothes, are not characters of their own.

*Together* is a cue `meet` that is in both takes under one ID (`Take.pair` keeps them the same). `animation_together.py` suggests where they meet, and `settle` works out both dolls, sees who arrives last, and lets the other one wait. A character whose own motion ends earlier still comes (`Doll._expected`). They stop, walk the last steps, turn to face each other, and the arms are solved with two bones to a place that both share (handshake, high five) or on the other one's back (hug). The trunk stays as it is. If their motions move on afterwards, both step aside to the right first. The fingers bend around the axis that brings them to the palm at rest (`_fingers`, DAZ and MHX names; the thumb keeps its motion). DAZ hands can hardly roll, so `_roll` gives the roll of a hand to the forearm. In a hug each stands as far from the meeting place as its chest comes forward, and the hands lie as deep as the other one's back: `girth()` measures both on the meshes, clothes included. From 3% difference in height the taller one hugs over the shoulders and the smaller one the waist. A push is a `meet` with the act `push`: the mirrored cue has `part: other`, and `settle` gives that character a push event (`Performance.shoves`) at the moment the hands arrive, so stumbling and falling are the doll's own. `ui/animation_shelf.py` is the menu next to the scene: `order()` puts the animations from the folder of the open one first; a card is dragged as `ANIMATION_MIME` with its id and dropped on the viewport, which brings another character in like *Add a character…*. Dropped on a character (`AnimationViewport.dropped_on`), the animation becomes one more Action of that rig in a copy of the scene (`_go_on` in `hosts/blender/animation_library.py`, job from `animation_library.onto`), and a `clip` cue at the end of the motion continues with it. A continuation keeps the place and, since 0.12.88, the direction the character faces: `ClipPlayer._facing` finds the turn around the vertical between the pose at that moment and the clip's first frame, and location and rotation of what moves the character over the ground are turned by it (`TURN` in the offsets). Not covered: characters don't avoid each other otherwise.

*Act it out* takes plain English. `assetloom/animation_words.py` turns "trips on a rock, looks around, then limps on" into the cues above. It is a list of words and works offline, without AI; the page says which parts it did not understand. One step follows the other: the worker reports for each cue when it is over (`Doll.over`), and only then the page places the next one. Turns, looks and pushes from such a sentence are seen from the character (`own` in `live`) and are turned into places when their time has come.

Limits: the hands and head can still go through things. A character needs known hips, chest, head and legs.

## Assisted recovery

**Cue on foot contact → Stumble, pause, and continue** asks for distinct obstacle and walking-surface meshes. The contact search locates the approaching foot. `animation_recovery.py` then samples the evaluated performance after impact, projects foot and toe joint markers onto the selected surface, and ranks nearby stances with the torso position and its horizontal motion. It can lower the second foot and move the root only within bounds proportional to character height. It rejects a candidate when a foot is too far from the surface, the obstacle is still too close, the torso needs a larger shift, or the actual rig misses its anchors. The solver fits leg length around the local knee limit and checks the evaluated result. This matters on MHX, where a general reach can be clamped at the knee.

The pause reaches zero playback speed at the tested stance. Ankle anchors and root adjustment blend in before the pause and blend out after it. Pose and ground checks run in preview and export. The other working controls still own their edits. An explicit hand or body change can layer over the recovery, and an explicit foot reach releases the saved stance. If the initial search finds no reachable stance, only the stumble is added. The pause duration remains editable. Its position is anchored to the tested source stance. Version 1 takes continue to load, and version 2 stores the recovery surface, ankle anchors, and root shift.

The body center and foot support measurements approximate mass distribution and shoe-to-surface contact using the evaluated hips, torso, foot joints, and scene geometry. The workspace still needs a full dynamic recovery path for a fast run, a long airborne phase, or a fall outside the supported stance envelope.

## Contact and motion research

- Ubisoft's Motion Matching research describes live control as an input that changes which parts of captured motion are played. The current workspace applies that principle with explicitly chosen compatible Actions and recorded controls. [Ubisoft La Forge](https://www.ubisoft.com/en-us/studio/laforge/news/6xXL85Q3bF2vEj76xmnmIu/introducing-learned-motion-matching)
- Kovar, Gleicher, and Pighin join segments of captured motion with generated transitions. Their motion graphs motivate future selection by pose, velocity, and plant phase. The current joins use user-selected Actions, root translation alignment, and a short pose blend. [Motion Graphs](https://graphics.cs.wisc.edu/Papers/2002/KGP02/)
- Epic's Motion Warping keeps adjustments within a window around a named world target. The current contact search uses the chosen prop's evaluated mesh and the character's foot and toe points. Automatic contact-preserving alignment and guaranteed foot plants require further work. [Epic Games documentation](https://dev.epicgames.com/documentation/unreal-engine/motion-warping-in-unreal-engine)
- Cascadeur's AutoPhysics analyzes a performance and proposes physical corrections. AssetLoom uses a bounded authored response and tests its pause against the chosen surface. [Cascadeur AutoPhysics](https://cascadeur.com/help/tools/physics_tools/autophysics)
- Hof, Gazendam, and Sinke account for center-of-mass velocity when evaluating support. The recovery search uses the hips and torso as a proxy and ranks prospective stances with a short measured drift during braking. [The condition for dynamic stability](https://pubmed.ncbi.nlm.nih.gov/15519333/)
- Kovar, Schreiner, and Gleicher preserve captured motion while enforcing foot-plant constraints and easing their releases. The recovery cue similarly eases toward and away from its verified ankle targets around a deliberate pause. [Footskate Cleanup for Motion Capture Editing](https://graphics.cs.wisc.edu/Papers/2002/KSG02/)

## Verification

- `tests.test_animation_take` checks source timing, overlapping holds, recorded gesture replay, cue persistence, and clip continuation. `tests.test_animation_blender` creates a temporary weighted rig, slotted Actions, walkway, and pebble under Blender 5. It checks live reach, exact source-pose restoration, foot contact, a resumed motion clip, and reopening the new Action at the matching pose. The Blender test checks the source file hash before and after export.
- The test command on this machine is `$env:ASSETLOOM_ANIMATION_TEST_BLENDER='G:\Blender 5 Folder\blender.exe'` followed by `.venv/Scripts/python.exe -m unittest tests.test_animation_take tests.test_animation_blender -v`.
- The installed Rosa walking scene was opened read-only in the actual AssetLoom tab on Windows. Qt created a working OpenGL viewport, displayed ten evaluated meshes, and recorded a real mouse drag on the left-hand handle. Blender selected Rosa through AI Motion Studio's routing. A separate background probe measured roughly 50–65 ms per sampled frame after warm-up in Responsive mesh mode for this scene. The largest hair mesh exceeded the preview budget.
- A separate Rosa take combined a stumble, hold, and continuation. It reopened with matching joint positions at sampled moments within 0.000002 Blender units. AI Motion Studio's installed `ActionAdapter` and motion assignment recognized the new slotted Action. A SHA-256 comparison confirmed that the source `.blend` was unchanged.
- Native MHX hand and foot IK each moved an evaluated endpoint in a private Rosa probe and restored its original position when the edit was released. A dedicated NLA fixture verified playback, preservation of the original track in the copy, and the exported take's frame rate.
- The Windows desktop check also verified undo, clip continuation, and source reload with unsaved cues intact. The pytest-based modules remain unverified because pytest is unavailable in the environment.
- Assisted recovery was verified through the Windows contact dialog, including walking-surface selection, grouped Undo and Redo, and reopening the take. The Blender fixture checks rejection of unsupported ground, both foot anchors during a pause, resumed movement, export, and source-file integrity. The combined `unittest`-compatible suite passed 84 cases.
- A private Rosa rehearsal copy used her existing walk with a temporary walkway and pebble. Blender found the contact and a reachable MHX stance. Both evaluated foot handles stayed at identical positions across the sampled pause and moved again after the release. The reopened slotted Action matched the sampled preview pose, and the original Rosa file's SHA-256 hash stayed the same.
- A second private rehearsal used the same walk with root travel on a temporary copy of its Action. In the sampled pause, both feet and the root stayed fixed. After the hold the root advanced by 0.395 Blender units. Every exported braced frame passed the support checks, and the reopened pose matched the sampled preview.

## Characters go around each other

`animation_together._give_way` runs at the end of `settle`. Every performance keeps `plain`, the doll without anybody in its way, and everybody steers around the others' plain paths, so no one depends on what somebody else makes of it. Pairs that never come within 1.6 body heights, and partners of a `meet` cue, are left out. The side is worked out once per pair from the two plain paths at their nearest moment: away from where the other is, and to the right when they come straight at each other, so both choose the same way round. In the doll, `_free_of_others` shortens the free distance of `_clear` for who is ahead now or will be where it is within 1.35 seconds; who comes from behind or gets away is ignored. `State.aside` and `State.off` hold the turn and the sideways distance, and `_steer` brings both back to zero afterwards.

## Picking a thing up

A `rock` cue with `carry` in its live data is not an obstacle. `Performance.build` turns it into two directions for the doll: a `go` to a place just before the rock (`_beside`, `REACH`) that waits there, and the standing gesture "pick something up" with `after` set to that `go`. A direction with `after` is only followed once the other one is done, and it begins in the same stop. `_reaches` sends the right hand down to the rock through the doll's `hands`, and `picked` (used by `rolled`) puts the rock into the hand from `GRASP` seconds into the gesture, in the window and in the exported copy. The cue's time is the moment the gesture begins.

The gestures in `RELEASE` of animation_doll.py ("put it down", "drop it", "throw") let go of what is carried: `Performance._let_go` finds the first one that begins after the thing was picked up, and `_flies` gives the thing's place from then on (laid on the ground, a fall, or a throw ahead that lands and stays).

"give" is a `meet` act that one does and the other gets (`ONE_DOES` in animation_take.py, like "push"). `HAND_OVER` seconds after the two are together, `picked` takes the thing from the giver's hand to the partner's (`Performance.posed` is the pose with the reaching hands), and it stays there.

## Keeping a character in place

`Take.still` keeps a character on the spot. `Performance.use` takes the smoothed way of the hips over the ground (`_travel`) out of the joints the doll's `Track` is made of, and `evaluate` moves the rig back by the same way at each moment, so the window and the export agree. The sway of the steps stays.

## A thrown thing that hits somebody

At the end of `together.settle`, `_hits` follows each thrown thing (`Performance.thrown`, `_flies`) until it lands. Where it comes within a body's width of the head, chest, waist or hips of somebody else, it stops (`Performance.stops`, read by `_flies`) and that one gets a push in `shoves` that is marked `late`: the doll goes on for it also after its own animation is over.

A throw gesture with `"at": rig` in its `live` is aimed: `Performance._aim` works out how fast the thing must leave the hand to get to that one's chest (`Performance.cast`, set by `settle`), and `_company` lets the head look there. For the export every character gets a doll as soon as somebody else in the scene is live (`_ready(..., company)`), or nobody could be hit there.

## Parts of the animation that are left out

`Take.cuts` holds parts in seconds of the whole animation (`from`, `to`, `on`). `Take.left_out()` is what does not play, `source_duration` is what is left, and `uncut()` maps a moment of what is left to the whole animation: `sample()` goes through it, so the doll is baked from the cut animation. Where a part is missing (`seams()`), `Performance.use` takes the jump of the hips out of the track (`_jumps`) and `evaluate` takes it back from the rig, so the character goes on from where it was. The pose itself changes at once there. A take with cuts or `still` is live.

## Things of the library in the scene

`animation_library.thing()` is the job that loads a prop, environment or scene into the open scene file (`_thing` in hosts/blender/animation_library.py, through the bridge's `send`). What was loaded hangs under an empty object with `assetloom_thing` (and `assetloom_home`, where it was put first). `hosts/blender/animation_things.py` moves, turns and hides these for a take (`Take.things`: name -> `to`, `turn`, `gone`; they belong to the take of the one in front) and gives each a `thing:` handle, which the viewport lets the user drag over the ground. The meshes of a thing are sent again when it was moved (`PreviewMesh.dirty`).

`animation_things.shape()` reads a thing from above (rays on a 12 x 12 grid): its middle, its front (across from its highest side), and the height of its seat. The page's `_sit_on` places the character with `Take.place`, switches `Take.still` on, adds the ground cue and a "sit" gesture; the doll's `_seat` finds the real height. `Things.serial` goes up when a thing was moved, and `Performance` reads the ground again then.

## Physics

`Take.physics` becomes the event `{"kind": "physics"}` for the doll. `Doll._lifted` is how high the pulls of the moment hold the body (only parts of the trunk, head and arms; what a pull goes up beyond half its slack). `Doll._weigh` keeps `State.hang` there, lets it fall with `State.plunge` once nobody holds it, and on landing either bends the knees (`sink`) or, from more than `DROP` character heights, goes into the fall of `animation_fall`. In `pose()` the pulls that are shown lift the body at once, also while the animation is stopped. In `_shape` the hips are `hang` higher and the feet hang under them. In the air the source waits (`rate` goes to 0).

Small things (`shape()["loose"]`: no side longer than 0.6 m) are moved by physics as well: `animation_loose.path()` (numpy only) lets one fall, bounce and roll, and a foot that comes near kicks it. `Things.paths()` gives it the feet of everybody at 60 steps a second, `Things.play()` shows the moment, and `Things.keyed()` writes the keys for the saved copy. The characters do not feel the thing.

A rock cue with `"carry"` and `"thing": name` is a thing of the scene that is picked up in place of a rock: no rock is drawn or saved for it, and `Things.paths()` puts the thing where `Performance.rolled()` has the rock, from the moment it is in the hand.

A `sit` gesture with `"seat"` (a place), `"face"` (an angle) and maybe `"via"` walks there first: `Performance.build()` adds a `meet` event without `"act"` (id + `GOES`, after a `go` to `via` when the character came from behind the thing) and gives the gesture `"after"`, so it begins when the character stands there with its back to the seat. The page's `_sit_on` writes these; it no longer sets `Take.place` or `Take.still`.

`animation_loose.turns()` gives a small round thing a quaternion for every step, from how far it went sideways. `Things._put()` turns the root around the middle of the thing (`_arm`), not around the root, and `Things.turned` keeps how each thing stands when nothing moves it. In a hand it keeps how it was turned.

After a seam of a cut, `Performance._soften()` turns every pose bone from how it was on the last frame before the cut (`_before`, read once for each seam with one more `preview.evaluate`) into where the animation and the doll have it, within `SOFT` seconds. Only turns: where the hips are is already taken care of by `_jumps`. The doll itself still works with the hard cut.

A `go` cue can have `"via"`, up to four places it goes by first: `Performance.build()` puts a `go` event for each before the cue's own event (before it in the list, since `Doll._told` takes the last open one) and chains them with `"after"`. The page's `_kick(name, towards)` uses this to come at a ball from the side that is away from the one it is kicked to.

A `go` cue with `"kick": {"thing", "at"}` aims the kick: `Things.paths()` gives `animation_loose.path()` the hips of that character as `aim`, and a kick then sends the ball there, as hard as the foot swings. `Things.BODY` are the joints a ball bounces off, legs and feet included.

In a sentence a kick is a step `("kick", name, towards)` that `_scene_step` turns into a cue when it happens. When the thing is within 1.1 body heights or not ahead (`_passes_by`), the step "run up" comes first: the gesture "line up" with a `"seat"` 0.6 body heights behind the thing and a `"face"`, so that `Doll` walks there, turns and stands. It is left out when the sentence has just sent the character to the thing and it still stands before it (`script["before"]`). A thing that was carried doesn't roll, so `_cant_kick` refuses it.
## Joint bending in new Animation scenes

Revision 8 adds two relative shape keys on compatible Genesis 9 bodies. The Animation importer measures the front thigh profile in the rest mesh and feathers a reduction of at most 12% of the measured front radius across the upper thigh. Each side follows its own DAZ 90-degree hip flexion driver. The correction belongs to the imported body mesh. It does not propagate to separate clothing. Older scenes keep their original geometry. To compare in Blender, mute the two AssetLoom Thigh Flex keys.

Blender 5.0.1 verification used April and RA Fast Run G9F with separate Sit and Slippery Spot cues. At 16 samples, all evaluated bone matrices matched exactly between native joint corrections and the added contour keys. Compared with the earlier uncorrected scene, native corrections moved the two pectoral bones by up to 4.6 mm per axis. The original local pose matrices agreed within 0.000001.

Animation cache revision 7 asks Diffeomorphic for the figure's joint corrections during initial character import. Pose drivers activate the installed shapes as joints turn. Coverage depends on the figure and its DAZ libraries. The Blender bridge logs unavailable corrections and allows the figure to load.

Start a new scene with the character and clip to rebuild older previews. Opening a saved take or adding an action to its existing rig reuses the original skinning. For a bend check, inspect both thighs in deep flexion and at rest, then check knees, elbows and shoulders. Compare the same frames with corrective keys muted to isolate skin deformation from the pose.

Revision 9 extends the thigh correction to figures with two thigh bones (Genesis 8 and 3: `lThighBend` to `lShin`). Where the body has no driven bend of its own (no joint corrections installed), the key follows the thigh bone's swing directly, from about 30 to 90 degrees. Garments copy the key with its driver through the bridge. Measured on April in tight pants and Genesis 8 Female in jeans, sitting: a handful of garment points within 5 mm of the skin, none standing.

Revision 12 (`hosts/blender/animation_joints.py`) adds "AssetLoom Joint hip l/r" and "AssetLoom Joint knee l/r" where a body needs them. It is measured per character when the plain character is loaded, so no figure is named in it: the bone is bent (hip 90° forward, knee 120°), the skin around the joint is relaxed with a temporary Corrective Smooth (40 rounds, 0.7, weighted to where both sides of the joint pull), and the difference is kept as a relative shape key that follows the bone's own bend (`ROT_X`, swing). Three rules keep it honest: it is scaled so that it never takes away more than the bend added to the body's volume; a joint that gets no bigger when it bends gets no key; how the bones carry each point is measured with three probe shapes rather than worked out from the weights, so the key does in the bent pose exactly what was measured. Measured on a Genesis 8 Female without joint corrections (62.48 l standing): sitting 64.05 l before, 62.46 l after; in the real Sit cue 64.02 l before and 62.28 l after; jeans put on through the tab get the same four keys and stay 9 mm off the skin as before. A Genesis 9 with DAZ's own corrections, plain or April, gets a little smaller when it sits (about 2%), so it gets no key. The same holds with clothes on Genesis 8 Male (76.84 l sitting before, 75.17 after, 75.17 standing), Genesis 3 Female (64.02, 62.48, 62.49) and Genesis 3 Male (77.33, 75.69, 75.69); 3DU Lyra, a second Genesis 9 character, gets no key. Elbows and shoulders were measured too and stay within 0.3% of the standing volume, so they are left alone. No bone is touched: all 188 bones of two exported copies, with and without the keys, are equal on every sampled frame.

## Moving the whole character

`AnimationViewport.shift(rig, way)` shows the directed character so far from where Blender last put it, so a drag follows the mouse without a round trip. Parts carry the name of their rig (`topology["rig"]`). The page keeps `_shown_place` (what the last frame showed) and `_sent_place`, asks Blender once on `carry_ended`, and re-applies the difference when a frame arrives. The view does not follow while the mouse holds the character. Sideways the held point stays under the mouse; towards and away it moves as far as a look of at least `_GRAZE` steepness gives.

## The side menu

`animation_shelf.KINDS` lists what the menu can show and what each is to a scene (`animation_library.sort_of`): an animation, something to wear (job `wear`, `_wear` in the Blender maker: put on at rest, action restored), a thing, or a character (comes in with the open animation). **Everything** merges them, and what is found under two kinds counts as the first.

## The fit of clothes

`daztransfer.own_dials` reads the morph values a wearable preset saves for its own pieces (`scene.modifiers` with a `.dsf` url and a `current_value`) and adds each as a shape key of the piece whose file the morph names as parent. `animation_fit.repair(body, garments)` runs after each item is put on (`_wear`, `_dress`), with the character at rest: for each pair of pieces the one nearer the skin is the inner one; points of it that are further out than the outer piece around them, and are not joined to uncovered cloth, move under the outer piece in a key "AssetLoom under <outer>". Worn meshes carry `assetloom_worn`. The maker's done message tells what was set and tucked in. Cache revision 10.

## Skirts in motion

`assetloom_bridge/dazskirt.py`. `refit` and `even` (called in `daztransfer.wear`, after the fit and after `_layers`) give a skirt its maker's form back: what the fit did to single points is averaged on a round grid and given to all layers together. `hang` (last in `_fit` of the Blender maker) puts each skirt on a hidden sleeve, a coarse tube around both legs: Armature, then the node tree of `_keeps` (pull stretched edges near, blur, push off the skin, 20 rounds, then one subdivision inside the nodes because the view simplifies modifiers), then Shrinkwrap. The cloth follows it with a Surface Deform modifier "AssetLoom skirt", weighted by the group "AssetLoom hangs". Nothing is baked. `is_skirt` tells a skirt from trousers by its shape: cloth between the legs, in front and behind, below the crotch.

`_Trial` bends the legs (`_TRIES`) and counts cuts of the cloth with itself and points in the skin, before and after; a sleeve that does not lower the number is taken away. The constants were chosen with four skirts: more rounds made short, tight skirts worse. A body whose skin is hidden below the skirt (Mask modifier) is not counted for skin. Cache revision 11.

## Advanced Rig Controls

`assetloom/animation_rig.py` is the list of dials: region, label, range and parts, each part a joint, a motion and the degrees at 100%. `ALIASES` gives a joint its bone name on Genesis 9, Genesis 3/8/8.1 and MHX; matching is by exact name. `hosts/blender/animation_rig_controls.py` (`Controls`) works out the axis of each motion from the rest pose (finger direction, palm normal from hand, index and pinky, the character's forward and up) and multiplies the turn onto `matrix_basis`, so a dial is added to the animation. `ScenePreview.dials` applies them last: after `evaluate` on the direct path and at the end of `Performance.evaluate` on the live path, so nothing undoes them. A take keeps them in `Take.pose` (`base` for the whole animation, `keys` for kept poses in performed seconds, `dials_at(time)`). The page sends `dials` with every frame request; the panel is `ui/animation_rig_panel.py`, a child of the viewport. Export adds the turned bones to the baked channels (`dial_bones`). Not built: face morphs (blink, smile), IK targets, per-bone limits, mirroring.


## Smart holding

`hosts/blender/animation_hold.py` puts a thing of the scene into a hand. `grip(points, kind)` reads where it is held from its shape in the thing's own tightest box: a part that hangs under a longer one is a pistol grip (`up` toward the barrel, `out` the muzzle), a long thing is held by its handle (the thin stretch a hand's width from the free end when one end is thick, else the middle), a flat one lies in the hand, a round one in the open hand; `named()` takes a hint from the name. More than a hand can hold raises `ValueError`, which the worker answers as `held` with `error`, so nothing is half done. `take_hold` searches arm dials for the kind (`arm`), places the thing on the palm (`place`), and closes each finger from the open hand until it touches the thing's BVH (`fit`); the pose is left as it was and the result comes back as dials (`hands.own.<side>` lets the fingers start from the rest pose instead of the animation's) plus `{"hand", "kind", "grip"}`, the thing's matrix in the hand. The take keeps that in `Take.holds`; `follow` sets the thing from the posed hand for every picture, `keyed` keys it for the saved Blender copy, and `Things.hold` keeps held things out of their own motion. Let go removes the hold and that side's hand and arm dials. Where the handle found is a hook, a loop or a strap (wider than 7 cm and flat, as on a folded umbrella), a hand can't close around it: the hand goes around the longest stretch that is round and at most 5.5 cm thick instead, with the hook at the thumb. Open: thumb wrap, two hands, holds near ear or mouth, timed take and release, collision with body and clothes, holds for the other characters of a scene.

### Both hands

`take_hold(..., both=True)` adds `"other": {"hand", "at", "palm"}` to the hold: where the middle of the other palm is and where it looks, in the thing's own frame. `_second` picks the place: on a long handle up to 32 cm further along it, from the other side; on a wide thing (ball, box, tray) on its far side, with the first hand's arm searched for the `both` pose (palm inward). `reach` brings the hand there with the preview's two-bone reach and turns the palm, three rounds; when it stays more than 5 cm away, or the thing is narrow, the hold is worked out again for one hand. `follow` repeats the reach for every picture after the thing is in the first hand, and the export does the same while it samples the rig, so the baked arm stays on the thing. The hand's turn is not limited by joint limits, and a pistol-shaped thing is not given a front hand yet.

### Face controls

`face.blink`, `face.wink`, `face.brows`, `face.frown` and `face.smile` work on the face bones. The lids turn (`nod`); brows, mouth corners and cheeks are moved, with the motions `lift`, `wide` and `fore` whose number is millimetres at 100% (`Controls.apply` adds them to the bone's location in the rig's own up, side and forward). Genesis 3/8 have three bones along each lid (`lid_up_in`, `lid_up_out`, …, in `OPTIONAL`: a rig without them still has the dial); their "(drv)" twins are driven and are left alone. Morph-based expressions (FACS) are not loaded by the tab's import and are not used.

**To the ear, to the mouth (0.13.47).** `animation_hold.lift(preview, name, hold, where, before)` searches the arm dials
(`_LIFT_DIALS`: forward, raise, elbow, twist, forearm, wrist, wrist to the side) that bring the upper end of a held thing to
the ear or the mouth, by coordinate descent from six starts. The ear and the mouth come from the ear and lip-corner bones
(`_head`), and so does a ball around the head that neither the thing nor the hand may enter. The tries are put on the arm
without its dials (`ScenePreview.undialled`, set each time the dials are applied), never on top of them. The page stores
`at` ("ear" or "mouth") and `carry` (the arm dials from before) in the hold, so **Lower** gives them back. Worker
command `"lift"` answers `"lifted"` with `dials` and `away`, or `error`. The answer also has `arm`: what the arm's bones did
before the dials at that moment. It is kept in the hold, and `ScenePreview.dials` puts it on those bones before the dials
(`preview.stays`, from `animation_hold.stays(holds)`), so the arm stops swinging with the animation while the thing is up.

**A sip (0.13.48).** A hold can have `sips` (spans `[start, end]` in take seconds) and `sip` (`dials` and `arm` as
`lift` found them for the mouth). `animation_take.sip_part(hold, time)` is how far the thing is up, 0 to 1
(`SIP_BLEND` 0.6 s in and out); `Take.dials_at` mixes the sip's dials in by it, and `animation_hold.stays(holds, time)`
gives each arm bone with that weight, which `ScenePreview.dials` blends with what the animation does. The first sip
asks Blender (`"lift"`); later ones only add a span.

**After the head (0.13.51).** `lift` also returns the thing's upper end in its own frame; the hold keeps it as `aim`
(`sip.aim` for sips). `stays()` returns a `Stays` dict whose `aims` list these, and `ScenePreview.dials` ends with
`animation_hold.aim`: the forearm turns about the elbow until that point is as far from the shoulder as the ear or
mouth of this moment (41 tries in plain maths), then the upper arm turns it there (at most 40 degrees), both times the
sip's part. Two more view-layer updates per frame, only while a thing is up.

**Picked up by a cue (0.13.53).** `Performance.in_hand(time)` lists the things a rock cue with `thing` has in the right
hand, with how much (it comes in 0.22 s after the grasp and goes out at a release or a handing over). The first time
one is in the hand, `Performance._with_carried` calls `animation_hold.take_hold` for the grip and the finger dials
(`Performance.grips`), and adds the fingers to the rig controls of every frame. `animation_hold.carried` then blends
the thing from where `Things` has it into `hand.matrix @ grip`; `carried_keyed` does the same in the saved copy after
`Things.keyed`. A lift or sip of such a thing is a hold with `carried: True` (not followed, not marked as held) whose
`sip` can have `where: "ear"` and whose span can last until it is lowered (`_LASTS`).

**One sentence (0.13.54).** `_act_out` takes "…picks up X, then <lift words>" apart (`_lift_kind`), runs the first half as
a script with `then`, and at its end `_lift_after_pick` asks Blender for the lift from one second after the start,
half a second later each time Blender answers that the thing is not in the hand yet (at most 40 times).
`_lower_before_release`, called from `_changed`, ends a lasting span at the start of the first cue after it that lets
the thing go (gesture "put it down", "drop it", "throw", or a "give" meeting).

**To look at (0.13.55).** A third place, `"eyes"` (`animation_hold.PLACES`): `_head(..., where)` puts it two head widths
in front of the face and one below the ears, and the thing's middle goes there. `aim` then also turns the head bone
to the thing, by at most `_NOD`. Since 0.13.57 a flat thing (its thinnest spread under 12% of the next) turns the side away
from the hand to the head in `lift`, in place of staying upright. `Performance._company` lets the doll look at the place of a thing while it picks it up.

## Doors, tables and what is near

`hosts/blender/animation_doors.py` finds doors when a scene is selected, before the preview lists its meshes. Names choose the meshes (`NAMED`, `NOT`), the shape decides: a piece of a leaf's size, in the innermost frame, with the small pieces that lie on it (handle, glass, hinges). A leaf that is one mesh with its frame is cut out into an object of its own in the open scene (`assetloom_leaf`). Props with bones turn the bone; `LIMIT_ROTATION` limits it. The hinge is across from the handle, or at the bone. `_opens` drops a door with a wall behind it, `_room` says how far it can go. `Things.about` carries them as `doors`.

A gesture cue `"door"` holds `seat` and `face` (where it stands, as for "sit"), `door` = `thing`, `part`, `to` (the angle), `hand`, and optionally `through` (places to go on to). `Doors.turns` reads the cues of everybody, `swung` gives the angle at a time, so picture, hand and saved copy agree. `Performance._at_door` keeps the hand on the handle until the arm ends (`_leaves`). Leaves that somebody uses are left out of the ground (`tell`), also while they are closed.

`assetloom/animation_places.py` (no Blender, no Qt) chooses the place to stand: outside the sweep of the leaf, off the wall, within reach, with a free hand, rather pushing than pulling. It also finds tables, the chairs that look to them, who sits where, and how far a chair goes back (`Take.things[name]["parts"]`). `assetloom/ui/animation_scene_use.py` is the page's part: the bar, the cues, the words. In a sentence such a step waits until the character is shown where it will be (`_want_scene`).

`hosts/blender/animation_route.py` finds the way of a character that walks (`Doll._led`): A* over the ground, asked only where needed, then straight lines from corner to corner. A cue event with `passing` is gone by without a stop. `hosts/blender/animation_repeats.py` makes real objects of the collection instances in a thing; they share the mesh.

### Hats and glasses

`hosts/blender/animation_wear.py` finds them when a scene is selected (`Wardrobe`, before the meshes are listed): named like one (`KINDS`, `NOT`), all of it moves with the head, no part further away than `MOST`. Each gets a stiff copy in the open scene only. A take that uses a piece shows the copy instead, and export keys it (`keyed`). A gesture cue `"wear"` holds `wear` = `piece`, `do` (`off`, `on`, `down`, `back`), `hand`, and for the last two `place`, `seat` and `face`. `Wears.plan` in `animation_wear_hands.py` leaves out what can't be done then (taking off what is off). The hand goes to the piece (`hands`), the grip is read from the rig at the moment it takes it (`learn`), and `where` gives the piece's place at any time. A frame tells the page where each one is (`wears`), and how the character stands (`facing`, `stands`).

Nothing comes off by itself: the bar of what is near never offers it. `animation_places.lay_on` chooses the edge of a table where no chair stands. Clothes that bend with the body can't be done this way.

### Stairs and shut doors

`animation_stairs.find` (numpy only) looks for flat pieces that lie next to each other, each 7 to 26 cm higher; three make stairs. Worn or carved stone has no flat face: then `_rough_plates` looks from above, in squares of 5 cm, for heights that many squares share. `shape()` gives them as `stairs` with the place before them (`low`) and on top (`high`), and `SceneUse._stairs_cue` sends the character from one to the other.

In `Doll._walk`, `_steps` reads the ground along the way before each step, and `_next_step` says between where the ankle comes down: on the next step, with the toes before the riser. On a step shorter than the foot the heel stands over its edge, so the height is that of the step and not of the ground below the ankle. The pace is one step of the stairs for each step of the legs. The source motion of a walking animation is not slowed down like that; its feet only find the steps. `animation_route.route` takes the height of the goal (`high`), so that a place on a bridge is not one below it, and keeps away from a drop. A corner is turned on the spot where a step ahead would be one into the air.

`Ground` is read without any door. `Doors.leaves` gives each leaf as a line with its `turns`, and `Doll._shut` says at every moment which ones are shut: they are walls for the rays and the route (`_Shut`). When there is only a way through a shut door, it ends before that door (`_before_door`). Doors of a rig count too.

#### Two on the same stairs

`animation_together._waits` looks at what both would do alone. When they come towards each other on stairs, whoever gets to the stairs later waits (`Doll.holds`) until the other one is off. It waits where it is out of the way: on its own way there, or next to it where `Doll._room` finds ground without an edge. Who waits is worked out first, and the other one goes around where that one really stands.

On stairs nobody steps aside. A character stops behind somebody in its way, then looks for a way past that keeps away from an edge, and gives up after a few times. When somebody already stands at the place it was sent to, it goes next to them (`_beside`). On a landing so narrow that nobody fits past, the one behind stays there.

### Jackets

`hosts/blender/animation_coat.py`. `why_not` decides: a jacket by name, a gap in front at nearly every height, and another garment over at least 90% of the chest and back (rays out of the skin). Otherwise it isn't offered and `no` tells the page why, so the body is never uncovered. The copy (`Coat`) hangs on a skeleton of its own: eight bones along each sleeve, two for the back, two for the fronts. `bind` takes the evaluated cloth and its weights in the pose in which the jacket begins to come off, so nothing jumps. `coming_off` gives the bones for 0 to `LONG` seconds: the fronts turn around the armholes, the sleeves slide along the arms (`Line`), the trunk goes with the top of the sleeves, and one hand brings it to the front, folded in half. Putting it on is the same backwards. Lying, the skeleton as a whole is pressed flat (`FLAT`); single bones can't be, they lose the shear.

The character stands still for it ("wear jacket" in `STANDING`), and `Wears._coat_hands` moves both hands. The shape keys that press a shirt under the jacket (`animation_fit.KEY`; a second look at the fit adds another, `.001`) fade out as the jacket comes off. `animation_fit._pierced` makes them for jackets: a line from the skin to each point of the shirt shows whether the jacket lies between; a patch that goes over into covered cloth is tucked in, one that only meets free cloth (a hood, a collar) stays. Cloth of the trunk is measured from the trunk, not from an arm that hangs beside it. Export keys the skeleton, and which of the two is seen (`Film`), without working out the cloth of each frame.

### Shirts, dresses, pants, skirts, suits, shoes, socks and gloves

`hosts/blender/animation_dress.py`. `sort_of` decides what a garment is: by the last word in its name that says something (`kind_of`), and by which bones move it. Underwear is refused with a reason. Small meshes that belong to a garment (buttons, buckles) go with it. Each `Garment` is a `Coat` with other bones: rings around the trunk or the hips, and along each sleeve or leg. `coming_off` gives them for 0 to `long` seconds: shirts and dresses gather upwards and go over the head, pants and skirts go down to the ankles in a heap, shoes, socks and gloves come off one after the other, and a one-piece suit (`Suit`) first lets the arms out and then goes down like pants. Which leg a point belongs to comes from its bone weights, not from where it is: legs can cross. The body does its part in `animation_doll._undress` ("wear shirt off", ...): bending, and a `step` per foot with a `shift` of the hips over the other one. Putting on is the same backwards. `WEAR_LONG` there and `CLOTH_LONG` in the page are the same times (tested).

The body is never seen without anything. `Layer` makes a plain undershirt and shorts from the skin itself, and bare feet where a mask had hidden them under shoes. They are seen exactly while the garment's copy is, from its first moment. The skin below goes in by `DEEP`, so that it can't come through. Don't show a layer later than the garment begins to move. The layer is evened out before the bending, and a shrinkwrap around the sunk skin keeps it outside in deep bends (twice for the shorts). Skin that lies against skin (`Layer._fold`) isn't drawn while the shorts are there. To check a change here, count the skin points that can be seen from outside with the hips bent by 0 to 125 degrees, on Genesis 9 and on both Genesis 8 figures: looking at a picture is not enough.

Whatever else is worn goes to `animation_worn.sort_any`, so that new clothes work without a word in a list: it looks at how much of a piece goes with each part of the body (`shares`), at where it goes around the body, and at the type its maker gave it (`assetloom_type`, like "Follower/Accessory/Waist", read from the DAZ file by `animation_library._types`). Its kinds are belt, necklace (also collars and scarves), stockings (also what is worn around the legs), cuffs, pack (on the back, comes off like a jacket), accessory and piece (`Lifted`, as it is). When clothes are put on, `_ways` tries each piece: `trial` reckons five moments and lying on the floor, and counts edges that get torn long. If its own way fails, `INSTEAD` and then "piece" are tried. What worked is kept on the mesh (`assetloom_way`), and `Wardrobe._one_that_works` reads it. The trial needs the pose of the animation: in the pose of loading, with the arms out, a good shirt fails. Raise `_REV` in `assetloom/animation_library.py` when this changes.

What the bridge presses under other clothes (`daztransfer.PRESSED`) becomes a shape key (`animation_fit.loosen`), so that it springs back when the piece on top comes off. A shirt does not take over the bones of a pack or a piece of armour (`_bend_along`): it would leave the body with it.

`called()` takes the mesh name, or else the item it came with (`assetloom_worn`), and `_by_shape` decides for the rest: it has to go all around the body. A closed jacket is the kind "closed" and goes over the head; all meshes of one item are one jacket. A shirt that reaches below the hips with nothing else there (`long_one`) also gets the shorts.

A dress or top has a way (`WAYS`): "over" the head (`Garment`), "down" off the shoulders (`Falling`), and "up" to put on again what went down (`Suit`). `Garment.comes(way)` changes the class of the piece. `Falling.suits` chooses by `straps()`: how wide the cloth is on top of the shoulder, and how wide the neck is open. A halter neck is untied, see below; other high necks go over the head. The cue has it as `live["wear"]["way"]`; `WEAR_LONG` has a time for each, like "dress-down". Pieces of legs and sleeves turn around their own middle (`_middle_of`): around the collar they would swing out.

Some things are opened first, and the cue has that as its way too. `Coat.ZIP` and `Halter.UNTIES` are the seconds for it, `animation_doll._undress` has the same.

- "zip": `animation_coat.zipper` finds it by the names of materials and meshes, near the middle of the front. `parted` cuts the mesh of the copy open along it. A vest, a hoodie or a closed jacket whose zipper goes from the neck to the hem is a `Coat` then, with the kind it has anyway; on a one-piece suit (`Zipped`) the front only opens in a V, and then the arms come out.
- "backzip" (a suit), "unzip" and "zipup" (a dress or top: it drops, and is pulled up again), and "zip" on a skirt: all are `Opened`, with a zipper in front or in the back (`zipped["face"]`). `opening()` only takes one that begins where the cloth ends there. In the back (`unzips_behind`) one hand starts it over the shoulder and the other goes on from below; a low one is for one hand. What is the back is measured against the middle of the piece at that height (`faces`), because the small of the back lies ahead of the shoulders. During the zipper the cloth keeps `CLOSE` of its gap, or a skirt would show the legs under it.
- The importer makes surfaces that look the same one material, so the name of a zipper gets lost. `_zippers` in `animation_library` reads it from the DAZ file and keeps its points in the group "AssetLoom zipper". A scene made before 0.13.93 has no such group.
- "open": a top or a jacket that is open in front already comes off over the arms, also with nothing under it: the undershirt covers the body.
- "untie" and "tie" (`Halter`): `ties()` offers it when a strap goes around the neck with the bare back below it. The strap has bones of its own, and falls to the front.

Until `later` the piece itself is seen, and it is bound in the pose of that moment: with the arms up the chest is elsewhere. A bone can't be turned inside something that is pressed flat (shear is lost), so the strap only takes the turn of the ring it hangs on. A hood has bones of its own and falls back first. Masks named "Hidden under ..." (daztransfer) are off while the copy is seen (`Coat.hides`), or the body would be missing there.

A piece that comes off a second time is bound anew. In the saved copy `Film.cut` then keeps what was filmed until there as an object of its own.

On its way the cloth is kept outside the body by a shrinkwrap (`keep_out`), with a gap that grows from 0, so nothing jumps at the start. What lies over a garment has to come off first (`OVER` in `animation_scene_use`), and nothing comes off that was not named. On the floor a garment goes next to what lies there already; a table has to be long enough for it (`CLOTH_ROOM`).

### Animations that spin for one frame

Mirrored DAZ animations have angles that jump from 180 to -180 between two keys. Between them the body turned all the way round, seen as a flicker. `animation_turns.steady()` takes the jump out of the curves when a scene is opened (in the worker's memory only, the file stays as it is).

### Soles and seats

The joints of a foot lie above its sole, and how far differs between figures and shoes. `Performance._soles` reads the lowest point of everything that moves with the foot bones in three frames where the feet are low, and `Track` takes it as `floor` (`ankle` grows by the same). `Performance._seated` bends the legs as on a chair and measures how far the body goes down below the hips (`Track.sits`, a share of the height, less `GIVES`). Without a mesh both are worked out from the bones as before. Look at new movements on a dressed Genesis figure: a figure of simple shapes doesn't show such faults.

## Sentences to choose from

`assetloom/animation_sentences.py` holds every sentence that the list under the text box offers (`_BOOK`: sentence, what it needs, more words to find it by) and the search: `suggest(text, scene)`, `ideas(group, scene)`, `spelled(text)`. It knows nothing of Qt. `ui/animation_suggest.py` is the list itself, and the page's `_sentence_scene` says what is in the scene.

Whoever teaches **Act it out** something new adds its sentences to `_BOOK`. A `*` marks one that works as the whole text only, like "drinks". `tests/test_animation_sentences.py` writes every sentence into the page and fails when one isn't understood, so the list can't offer what doesn't work. It checks the words, not the motion.
