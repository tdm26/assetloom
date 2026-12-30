# Animation workspace

## Data ownership

The saved Blender scene owns source motion, materials, rigs, morphs, and constraints. AssetLoom opens that scene in a dedicated background Blender process and uses Blender's dependency graph to evaluate the pose. AI Motion Studio's rig mapping supplies semantic handles when the add-on is installed. Playback still uses the Action Slot and NLA assignment saved in the scene. The Animation tab needs Blender 5. The integration was exercised on Blender 5.0.1 and AI Motion Studio 0.364.0.

An `.altake` file has a version, source path, scene and rig names, frame range, frame rate, and an ordered set of cues. Each cue has a stable ID, position, duration, enable state, and its own recording or clip reference. A saved motion clip references the Action and its slot identifier in the same source file. Reopening a take after changing the source's Action names can require recreating those clip references.

Preview evaluation restores edited inputs before each frame. A cue applies offsets or a compatible saved performance to the source. Clip joins align available root translation and blend the supported transforms over a short interval. Source-only comparison uses the same moment on the original clock. The preview reduces subdivision in Responsive mesh mode and keeps a fixed geometry budget. A memory-mapped buffer carries evaluated positions, normals, and topology between Blender and Qt. The app coalesces playback requests while Blender evaluates a frame.

Export evaluates the take at source frame rate and writes a new slotted Action in a separate `.blend`. The source Action and prior NLA data remain recoverable in the copied project. Source paths stay relative to their new file location when Blender remaps them. The source file is unchanged. Independent scene-object animation and time-driven morph keys keep their scene timing. A long take, a complex rig with expensive dependencies, or heavy hair may slow the stage or omit a mesh from the preview. The Blender copy uses the original scene detail settings.

## Choosing an animation

Without an open scene the tab shows the cards of the library's Animation category (`ui/animation_cards.py`), with the adult and copy settings of the Local tab. A chosen card needs a Blender scene. `animation_library.py` finds the plain character the animation is made for, and `hosts/blender/animation_library.py` puts the two together with the bridge's `daztransfer` and Diffeomorphic in a background Blender. The scenes are kept in `.assetloom/animation`: each character once in `characters`, and the last 12 animations. A scene that a take was saved for (a `.keep` file next to it) stays. A changed animation or character file gives another scene name, so nothing old is shown.

## Live performance

*Grab like a doll*, *Push*, *Drop a rock* and *Keep going* are cues of the kinds `grab`, `push`, `rock` and `extend` (take version 4). They live on the performed clock. All older cues keep their place on the clock of the source motion, so the list shows for each cue when it happens in the performance.

`hosts/blender/animation_doll.py` (numpy only) plays the source motion, with the older cues in it, forward in steps of 1/60 s. After a push or a foot that meets a rock the body is an inverted pendulum. The point it is falling to decides which foot steps, where to, and how often. Then the character gathers its feet, looks at what happened for *Pause after* seconds, and joins the source motion again from the place where it stands. A pull is solved for the whole trunk and arm, and both legs follow. The result depends on the take alone, so scrubbing, preview and export agree, and moving a rock changes everything after it.

A pull that goes further than a part can give takes the whole body along: the character loses its balance and steps that way, and stays there until it is let go. While the hand still pulls, Blender continues a branch of the performance from where the pull began. The pull is stored the way the character felt it, so the replay is the same as what was on the screen.

With *Falls down* on a rock or a push, the character takes a short last step and goes to the ground. `animation_fall.py` holds that as a line of moments (hips, trunk, feet, hands) with a smooth curve through them that never overshoots, starting from the pose at that instant: forward onto hands and knees and flat, or backward onto the seat when it moves backward. It lies for a moment that grows with *Pause after*, and gets up the way people do, over one knee or a squat.

*Slippery spot* is a rock with `slick`: the foot that steps on it shoots ahead, and the trunk stays behind.

The character can also be told what to do (cue kinds `go`, `look`, `wait`, `jump`, `pace`). `go` turns the ground under the source motion around the foot that stands, no faster than the grip of the feet allows, and slows down for a curve that is too tight. With *Waits there* it stops at the place. `wait` uses the same catching steps without the stagger. `jump` crouches, flies a parabola with the speed it had while the source motion runs slowly, and lands; a jump clears a rock that lies there. `pace` sets the speed of the source motion from then on. When less than 3 seconds are left, the page adds *Keep going* first.

`animation_doll_rig.py` reads the source motion once with the character's modifiers switched off, and puts the pose on the rig: FK bones, active hand and foot IK controls with their poles, and the bone that carries the hips. The page sends only the time, the take after it changed, and the pull under the mouse. Export bakes the same frames and adds the rocks as meshes.

When the source motion only stands, `go` lets the character walk with steps of its own (mode WALK). The clock of the source motion waits meanwhile, and goes on at the new place.

*Use the ground* is a cue (`ground`) that reads the top of the scene's props once into a search tree. Each foot of the source motion then rises or sinks on its way to where it comes down next, clears what is in between, and the hips follow. The highest step is 36 % of the character's height. Without the cue the ground is one flat height, taken from where the feet of the source motion come down.

With that cue the character also looks where it is going (`_clear`, `_around`): it turns away from walls, furniture and edges that are too deep to step down, slower when it gets tight. When there is no way past, it runs into the thing, staggers back, walks a few steps to where the way is free and goes on. After four times it stays there. The way around is found step by step and is not a planned route. The soles lie on slopes.

A `mood` cue changes the way the character moves from that moment on: `MOODS` holds for each mood how the trunk bends, how far the head hangs, how fast the source motion runs, how much the arms swing or where they go, and what comes and goes by itself (swaying, shivering, glancing around, wandering off the straight line). A limp follows the feet: the clock hurries while the bad leg carries the body, and the trunk leans over it. The feet of the source motion stay where they are. *Strength* sets how much of the mood is seen.

A `gesture` cue (`GESTURES`) points arms and forearms in directions seen from the character, and bends trunk and head, for as long as it lasts. The legs go on meanwhile. For the ones in `STANDING` (bow, crouch, pick something up) the character stops first. Hands don't hold anything.

A rock that a foot hits rolls ahead and comes to rest, less far the bigger it is; it is keyframed in the exported copy. Its handle stays where it was put.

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
