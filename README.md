# AssetLoom 0.13.96

AssetLoom is a local 3D asset library for **Blender** and **DAZ Studio**. Point it at the folders where your downloads pile up. It finds the materials, models, HDRIs and DAZ content inside them and lets you search, preview, organize, create and share them. Any asset goes into Blender or DAZ Studio with one click.

Your files stay where they are. AssetLoom keeps its index in `~/.assetloom`.

## Animation workspace

**Brace a hand against a fixed spot.** Choose **Keep a hand here** with gesture recording on. Click either hand or drag it to a spot in the view. The green ring marks the target. Drag the ring again to adjust it, or change **Duration** to let go sooner or later. The arm eases away as the character moves beyond reach. Save the take to keep the target in this scene.

**Direct a recovery during playback.** When the character has caught their balance or come to a stop, click **Go on now** or **Wait +1 s**. Later actions from the same written direction follow the new timing. You can also aim the character's gaze during a stop. Undo restores the previous timing.

**Use your own moves in a sentence.** A move you save or open stays under **Gesture** across restarts. For a recording named `Shoulder sweep.almove`, try `trips on a rock, then use "Shoulder sweep", then waves` in **Act it out**. Keep the quotes around the name. Each performance copies the recording into your take, so you can reopen it without the move file. **Forget a move…** removes its shortcut and leaves its file on disk.

To reuse your own acting on another animation, select one or more recorded pulls, pushes or acted directions. Open **Gesture → Save selected move…** and name the `.almove` file. Open another animation, choose a moment and use **Gesture → Use saved move…**. The new take owns its copy. You can change the timing and strength or undo the whole move. Save the whole take when you need fixed locations, scene props or a Blender Action.

Double-click a motion in **Animation** to play it on its library character. Pick a different actor or clothing from the cards before opening it. In **Grab like a doll**, pull the chest or a hand during playback and release. Select a recorded action, move to another moment and click **Repeat here**. Ctrl-click several actions to replay their timing together. Undo removes the whole replay.

Try **Act it out** with “trips on a rock, looks around, then limps on” or “jumps over a rock, then waves”. The jump places the rock on the ground under the actual flight path. Drag the rock to change the outcome. The text box recognizes a set of English directions and reports phrases it misses.

Save a Blender scene containing the character and motion you want to work with. In AssetLoom, open **Animation → Open Blender scene** and press **Play**. Animation uses Blender 5 to evaluate the saved scene, including Actions and NLA. For AI Motion Studio scenes, it uses the saved character routing when available. After saving further changes in Blender, use **Reload source** to keep working on the current take with the newly saved scene.

- Drag a hand or foot to move it, choose **Turn a body part** for a local adjustment, or choose **Move the character** to drag the character by its hips. **Choose a rig control** exposes individual controls such as fingers. **Keep gestures in take** records what you do during playback. Drag the background to orbit, use the wheel to zoom, and use **Compare source** to check the original motion at the same source moment.
- Tap **Stumble & catch** or **Hold motion** at the playhead. With compatible Blender Actions saved in the scene, **Continue** switches motions and **React now** plays a temporary response. For a wave during a run, enable **Upper body only** and let the source keep playing. **Cue on foot contact** searches the remaining source motion for the selected prop. Double-click a cue to jump to it. Checkboxes, timing, strength, Undo, and Redo let you revise the take.
- For a trip on a walkway, choose **Cue on foot contact → Stumble, pause, and continue**. Pick the obstacle and the walking surface. AssetLoom looks for a reachable two-foot stance after the trip, eases into a pause there, and resumes the source motion. Change the **Braced pause** duration in the cue list. If the walking surface offers no reachable stance, the take still gets the stumble cue.
- **Keep the final adjustment** lets a gesture maintain its offset into later motion. **Save take** saves an editable `.altake` file. Use its menu to save an alternate take under a new name. **Export Blender copy** creates a new `.blend` with the performed character on a new Action. Open that copy in Blender to continue working in AI Motion Studio. The original file remains on disk with its original Actions and NLA.

The stage shows solid materials and evaluates the saved scene in a private Blender process. **Responsive mesh** reduces viewport subdivision during rehearsal and prioritizes the actor. If clothes or scenery are missing, switch to **Full mesh** to include all visible meshes at the saved viewport detail. Dense meshes require more memory and may play more slowly. Contact cues use proximity to the prop surface. Export retimes the selected character's pose and animated rig channels. Animation on other objects and independent time-driven shape keys keeps its scene timing in the exported copy.

## New in 0.13.96

- **A ball or box goes up before the face.** Write "holds the ball up before the face" or "looks at the ball" for a thing that both hands carry, picked up or handed over. "Lowers it" brings it down, and "holds it over the head" still takes it all the way up.
- On the way over the head, a big thing now passes further in front of the face.
- When sentences need more time, the "Keep going" step that is there grows. Before, a second one was added.

## New in 0.13.95

- **Any clothing can come off and go on again, also what you add later.** AssetLoom now looks at a piece itself: its shape, where it sits on the body and the type its maker gave it. The name doesn't have to say what it is. Underwear and swimwear stay on.
- **New ways off** for belts, scarves, collars and necklaces, stockings, arm cuffs, leg holsters, backpacks, earrings and masks.
- **Each piece is tried when it is put on.** If one way would tear it, AssetLoom takes another one that works.
- **Say it by its own name.** In **Act it out** you can write the name of a piece, like "takes off the Rocker Necklace".
- **Some clothes that could not be put on can be again**, such as onesies, jumpsuits and hats with fur or hair.
- **A shirt under a backpack stays whole.** It no longer moves with the pack, and it springs back when the pack comes off.
- The first time you open a character after this update it is loaded again, which takes a little longer.

## New in 0.13.94

- **A thing that was handed over can change hands.** Write "switches hands" for the character that got a phone or a bottle from another one: it goes into the left hand, and that hand can lift it, drink from it or put it down.
- Tried too: a drink from a bottle that another character handed over.

## New in 0.13.93

- **Zippers in the back open.** On a suit, one hand starts the zipper at the neck and the other one goes on from below. On a skirt one hand does it. Then the piece goes down. Putting it on again closes the zipper.
- **Dresses with a zipper open before they drop**, in front or in the back. Before, such a dress went over the head.
- **More zippers are found.** On some clothes the zipper's name got lost while they were loaded. The first time you open a character after this update it is loaded again, which takes a little longer.
- **Act it out** knows "unzips the dress in the back and lets it drop to the floor".

## New in 0.13.92

- **A phone, bottle or mug that was given is held properly, and can be lifted.** After one character hands a small thing to another, it now lies in the receiver's hand by its shape, with the fingers around it. Before, it only floated at the fingertips. The one who got it can do what it could do with a thing it picked up itself: "holds it to the ear", "drinks", "looks at it", "holds it over the head" and "lowers it", also from the list under **Things in the scene…**.

## New in 0.13.91

- **A character lifts the ball it was given.** After one character gave a ball or a box to another, write "holds it over the head" for the one who got it: both arms take it up. "Lowers it" brings it back down. Before, the tab only knew things a character had picked up itself, so this was not understood. A small thing that was given can't be lifted yet, and the tab says so.
- **A raise or lower after the end of a character's own animation** now makes its animation go on, like other steps do. It was lost before when another character's animation was longer.

## New in 0.13.90

- **Zippers open first.** On a hoodie, vest or jacket with a zipper down the front, the hand runs the zipper down, the front opens, and it comes off over the arms. On a one-piece suit the front opens and then the arms come out. Putting it on again closes it.
- **Halter necks are untied.** Both hands go behind the neck and untie the strap. The dress or top drops, and the strap is tied again when it goes back on.
- **Open vests and jackets come off over the arms.** That also works with nothing worn under them: a plain undershirt covers the body. Some jackets that were missing from the list are in it now. A hood falls back first.
- **The body stays whole.** Some clothes hide the skin under them. Once such a piece was off, that part of the body was missing. It is there now.
- **Tight clothes stay outside the body.** The chest no longer comes through while a tight suit or top comes off.
- **Act it out** knows "unzips the jacket and takes it off" and "unties the dress at the neck and takes it off".

## New in 0.13.89

- **A ball or a box is given with both hands, and taken with both.** When a character that carries a big thing with both hands gives it away (**Give what it carries** under **Together…**, or "gives it to Genesis 9"), the other one now reaches under it with both hands, takes it, and carries it in front of the body. Before, a ball ended up in one hand. It can throw it, drop it or put it down afterwards. A small thing still goes from hand to hand.

## New in 0.13.88

- **A ball or a box that both hands carry goes over the head.** Write "holds it over the head" in **Act it out** (or choose it for the thing under **Things in the scene…**) while a character carries something with both hands. Both arms take it up and hold it above the head, also while the character walks or runs. "Lowers it" brings it back down in front of the body, and it can be thrown, put down or given as before. The saved Blender copy has it too.

## New in 0.13.87

- **Dresses can drop from the shoulders.** In the Animation tab a dress or top that nothing holds at the neck (strapless, thin straps, a bathrobe) slips off the shoulders and falls to the ground. The character steps out of it and picks it up, and steps into it again to put it on. Other dresses still go over the head. You can also say which: "lets the dress drop to the ground", "takes the dress off over her head".
- **More of your clothes go on.** Retro Mini Dress, CO 2 Onesie and Nirvana Long Sleeve Jumpsuit stopped with an error before. A hidden extra skeleton, or a zipper without bones, no longer stops a whole garment.
- **Clothes are recognised by what they are**, also when their name doesn't say it: by the item they came with, or by their shape. Bathrobes, puffer jackets made of several parts and closed jackets come off too.
- **Tight clothes look cleaner on their way.** The undershirt no longer shows through a tight dress at the waist, and trouser legs no longer flick out when they are picked up.
- **Long shirts leave the hips covered.** Under a sleepshirt the plain shorts are there too.
- **Fixed: clothes that come off twice** in one animation were out of place the first time in the saved Blender copy.

## New in 0.13.86

- **Open and close the umbrella from the list.** For an umbrella the character has picked up, **Things in the scene…** now has *Open Umbrella here* and *Close Umbrella here*. They do the same as writing "opens the umbrella" and "closes the umbrella".

## New in 0.13.85

- **A long run no longer jumps each round.** "Keep going" plays a stretch of the animation again and again, and the last moment of a round never is quite its first one: in a sprint both hands jumped by a hand's width every round. A new round now begins as the last one ended and eases into its own motion within a moment, also while the character does something with its arms.

## New in 0.13.84

- **An opened umbrella goes up by itself.** After "opens the umbrella" the character holds it over the head from the moment it is open, until "lowers it" or "closes the umbrella". Before, the open umbrella hung from the hand until you wrote "holds it over the head".

## New in 0.13.83

- **A braced pause fits the legs again.** With the joint limits off since 0.13.82, a stumble's pause on a character that had already acted no longer fitted its legs to the ground, and such a take could not be saved as a Blender copy. The knee reads its limit again.

## New in 0.13.82

- **An umbrella that opens.** None of the umbrellas in the library can open, so AssetLoom builds one: **Things in the scene… → Build an umbrella that opens**. "Picks up the umbrella", "opens the umbrella", "holds it over the head", "closes the umbrella": one hand holds it at the handle, the other pushes it open, the ribs and the cloth come out. Closing it brings it down first. The saved Blender copy has it opening and closing. An umbrella of your library that has a morph called open or closed is opened the same way.
- **A thing no longer jumps when it changes hands.** It moves from one grip to the other over a moment.
- **A thing in each hand: they change places.** "Switches hands" with both hands full swaps the two.
- **Arms no longer jump in a fast run.** An arm that did something during a sprint could jump by a hand's width in single frames. The joint limits of the DAZ rig turned bones back. They are off for the bones AssetLoom moves; arms that are placed still stay inside them.
- **Over the head** is in the list for a thing that was picked up.

## New in 0.13.81

- **The other hand lifts it again.** After "switches hands" the hand that has the thing now can bring it to the ear, the mouth, before the face or over the head, and take sips. Each hand keeps its own way up, so what the first hand did earlier stays as it was.
- **A sip at the very end.** A second sip asked for in the last moment of an animation came out with no length. Now the animation goes on for it.

## New in 0.13.80

- **The arm comes down for a switch of hands.** A thing held at the ear or before the face stayed "up" with the old arm after "switches hands", while the other hand had it. Now the arm lowers it first, and then it changes hands.
- **Said plainly what does not work yet.** A thing that was lifted with one hand cannot be lifted again with the other hand in the same animation. The tab says so instead of moving the wrong arm.

## New in 0.13.79

- **Switches hands.** Write "switches hands", "takes it in the other hand" or "passes it from one hand to the other" after a thing was picked up. The two hands meet before the chest and the other hand has the thing from then on.
- **The new hand does what comes next.** After the switch, "drops it", "throws it", "swings it" and "holds it to the ear" are done with the hand that has the thing now, also in the saved Blender copy.

## New in 0.13.78

- **A kick goes on with "then".** "kicks the ball, then cheers" and "jumps, then kicks the ball, then jumps" now work in **Act it out**, and so does "kicks the ball to" somebody "then waves". Before, a kick had to be the whole sentence.
- **Behind the ball first.** When the character is beside the ball or already past it, it goes behind the ball, turns to it, and kicks it from there. This takes a few seconds.
- **Walks up to a ball.** "walks to the ball, then looks around" stops right before it. The list under the text box shows the new sentences.
- A ball that was picked up before can't be kicked after that yet. AssetLoom says so.

## New in 0.13.77

- **Act it out finishes your sentence.** Type a word in the text box of the Animation tab, like `ball`, and a list shows whole sentences for it: "kicks the ball", "picks up the ball, then throws it". Click one, or choose it with the arrow keys and Enter, and it goes into the box. Press **Act it out** to do it.
- **Wrong spelling and other words.** `piks up teh bal` shows "picks up the ball" first, `soccer` finds kicking the ball, `upstairs` finds the stairs. A mistyped sentence is no longer acted out by half: AssetLoom shows what you probably meant, and does what you wrote when you press Enter again.
- **It knows your scene.** The list speaks of the things, clothes and characters that are there. A sentence that needs something else says so, and a click looks for it in the side menu.
- **After "then".** Write `waves, then` and the list shows how it can go on.
- **Ideas…** above the box shows all of the more than 200 sentences by kind: falling, moods, gestures, things, doors, clothes and more. What you acted out before is offered again.
- **Fixed:** "opens the hands" and "relaxes the hands" were not understood.

## New in 0.13.76

- **Somebody stands where it would pick the thing up.** When another character stands at the spot a character would take a thing from, it now takes the thing from another side. Before, it walked around that character for ever and the pickup "did not happen in time".
- **No walking in circles.** A character that cannot get onto the spot it was sent to stops after a few seconds as near as it got, and does there what it came for.

## New in 0.13.75

- **The hand goes down onto the thing.** For a thing on the ground the character now bends deeper, so the hand is on it before it is lifted. Before, the arm was stretched out and still 25 to 40 cm away, and the thing snapped into the hand.
- **It steps up to a thing that lies straight ahead.** A runner that braked for a thing in front of it picked it up from where it came to a stop, up to a metre short. Now it takes the last steps to it first. This takes about two seconds longer.
- **Things on a seat, and things with an odd anchor point.** A thing whose own anchor point lies far from it, as with some balls, is taken where it really is and at its real height. A ball on a chair seat is picked up with both hands.

## New in 0.13.74

- **The character goes all the way to a thing before it picks it up.** A runner that passed a thing close beside it bent down where it was, up to 1.5 m away, and the thing jumped into the hand. Now it stops, walks back and stands right at it.
- **Things on a table or a shelf.** A thing that does not lie on the ground is taken at its height: the character stays upright, or bends only as far as it needs. Before, it bent down to the floor for it.
- **A ball in both hands says why it stays there.** "Holds the ball over the head" or "to the ear" searched for 20 seconds and then gave a wrong reason. Now it says at once that both hands carry it.

## New in 0.13.73

- **Swing, hammer and shake what is in the hand.** "Swings the hammer", "hammers on it" and "shakes the bottle" are done with the hand that has the thing, also the left one, and the thing stays in the hand. The three are in **Gesture…** too, and work with an empty hand.

## New in 0.13.72

- **A cup is taken with one hand.** In 0.13.70 the Coffee Mug on its saucer was still carried between both hands, so no sip was possible. A hand now takes anything it can close around somewhere, and only a ball, a box or a wide tray takes both hands.
- **"Picks up the phone" takes the Smartphone.** It did the phone-call gesture instead. A thing is also known by the end of its name: "phone" for a Smartphone, "light" for a Flashlight.
- **"It" is what is in the hand now.** "Takes a sip" or "holds it up" meant the thing that was picked up first, also after it was put down again.
- **Written too early, done at the right moment.** "Holds the flashlight up" while the hand still reaches for it is done at the first moment the hand has it.
- **More time by itself.** A sip near the end makes the animation go on. A thing that lies far behind a runner gets the time the walk to it takes; before, "did not happen in time" was the answer.

## New in 0.13.71

- **Socks, gloves and one-piece suits come off too.** In the Animation tab a character can take off socks, gloves, jumpsuits and rompers, lay them on the ground and put them on again. Socks wait until the shoes are off.
- **The body stays covered in deep bends.** On a Genesis 8 Male skin came through the plain shorts from behind.
- **Pants stay whole** when the legs cross while they go down.
- **Fixed: a body that spun for a split second.** It happened with mirrored animations.
- **Clothes go straight to the hand and the floor**, also when the character stands far from the middle of the scene.

## New in 0.13.70

- **Fixed: a bottle is carried in one hand again.** Since 0.13.67 a long thing like a bottle, a hammer, a flashlight or an umbrella was carried between both hands like a ball, and could not be lifted to the ear or the mouth then. AssetLoom now looks at how wide a thing is where the hand goes around it: a ball or a box takes both hands, a bottle one.
- **Hold a thing over the head.** "Holds the umbrella over the head", "holds the flashlight up" or "raises the bottle", and **Hold … over the head** under **Things in the scene…**. The arm and the shoulder go up, and in a walk or a run the thing stays over the head. "Lowers it" brings it down.
- **Short names.** "Picks up the mug" finds the Coffee Mug: a thing is known by any word of its name from three letters on.
- **More words.** "Puts it on the ground" and "lays the bottle on the floor" put it down. "Drops everything" or "drops both" lets go of the things in both hands.
- **"Not understood" says your own words back.** It said "ball" where you had written the name of a thing.

## New in 0.13.69

- **A thing held up to look at stays in front of the face.** In a run the hand now goes with the head, as it does at the ear and the mouth, so a phone the character looks at no longer touches the chest when the body leans.
- **"Drops it" with a thing in each hand** lets go of the one that was picked up last. Naming it, as in "drops the bottle", still chooses.

## New in 0.13.68

- **Worn stone steps count as stairs.** A character goes up and down steps without a flat, clean top, like the AP Citadel stairway, one step at a time. Before, AssetLoom only found stairs with flat steps. Write `goes up the stairs` in **Act it out**.
- Going down such steps, the character no longer sinks into them: the worn edge of a stone isn't taken for a step of its own.
- Tried with a dressed Genesis 9, up and down, also where the first step is as high as a knee.

## New in 0.13.67

- **A big thing is carried with both hands.** A character that picks up a ball or another thing too big for one hand now takes it with both hands and carries it in front of the body. It can drop it, put it down or throw it from there. A thing picked up "with the left hand", or while the other hand already carries something, stays in one hand.
- **A caught ball stays between both hands.** Who catches a big ball keeps it in front of the body with both hands, and can throw it back from there.
- **Gravity on: the saved Blender copy has the ball in the hands.** With **Physics** on, a ball that was carried or caught could sit more than a metre above the hands in the saved Blender copy, because its rolling was lost there. It is where the tab shows it now.

## New in 0.13.66

- **Characters take off their clothes like a person would.** Shirts and sweaters go over the head, pants and skirts slide down and the character steps out of them, and shoes and boots come off one foot at a time. Dresses go over the head too.
- **On the ground and back on.** The character holds the piece, lays it on the floor or on a table with room for it, and later goes back to it, picks it up and puts it on again. Write it in **Act it out**: `takes off her shoes and puts them on the ground`, then `picks up the shoes and puts them on`. Or choose it under **Things in the scene…**.
- **The body stays covered.** AssetLoom shows a plain undershirt and shorts under what comes off. Nothing comes off unless you name it, and underwear stays on.
- **The order makes sense.** A jacket or hat comes off before the shirt, and shoes before pants. AssetLoom says so when something is in the way.
- The exported Blender copy has the whole movement.
- Tried on dressed Genesis 9 and Genesis 8 Female figures with two shirts, two pairs of pants, a skirt, a dress, sneakers and boots. Suits in one piece, gloves and socks can't be taken off yet.

## New in 0.13.65

- **One thing in each hand, and the right one is let go.** With a phone in the right hand and a bottle in the left, "drops the bottle", "puts the bottle down" or "throws the bottle" now lets go of the hand that has the bottle. Before, the right hand always let go, so the phone fell. Without a name, as in "drops it", it is the right hand's thing as before.
- **A thrown thing is caught with the hand that is free.** Who catches while the right hand already carries something takes the thing with the left hand and carries it there.

## New in 0.13.64

- **A thing at the ear or the mouth stays there in any motion.** The hand now goes with the head itself. In a run the chest leans far while the head stays up, and a phone at the ear used to drift up to half a metre away. Now it stays at the ear. Elbow, shoulder and wrist stay inside what the joints allow.
- **A picked-up phone sits in the fingers.** A flat thing that a character picks up lay on the open palm and went through it when the hand hung down. Now the fingers close around its edges.
- **The same pose every time.** Arm sliders that turn one joint in two ways were put on in an order that changed from one start of AssetLoom to the next, so a saved arm pose could look different the next day, and a lifted thing could miss the ear. The order is fixed now. An arm you set with several sliders can look slightly different than before.

## New in 0.13.63

- **A picked-up thing goes from one place to the next.** "Picks up the phone, then looks at it", and later "holds it to the ear": the arm goes straight from in front of the face to the ear, without coming down in between. Ear, mouth and in front of the face can follow each other in any order, and "lowers it" brings the arm down from wherever it is.
- Before, a picked-up thing could go to only one of these places in an animation.

## New in 0.13.62

- **Give with the left hand.** A character that picked a thing up with the left hand now also gives it away with that hand. Before, the right arm reached out while the thing was in the left hand.
- Catching a thrown thing still ends in the right hand.

## New in 0.13.61

- **Pick a thing up with the left hand.** Write "picks up the phone with the left hand", or choose **Pick up … with the left hand** among the things. The character stands so that the thing is in front of its left hand, takes it, and carries it in that hand.
- From then on the left hand does the rest too: "holds it to the ear", "takes a sip", "looks at it", "puts it down", "drops it" and "throws it" all use the hand that has the thing. Also in the saved Blender copy.
- Giving a thing away and catching one still use the right hand.

## New in 0.13.60

- **Lift a thing with both hands.** A thing that the character holds with both hands can now go to the mouth, be held up to look at, or be lifted for a sip. Before, AssetLoom said that one hand was needed. The second hand stays on the thing all the way, in the tab and in the saved Blender copy.
- Holding a thing to the ear still takes one hand, and AssetLoom says so.

## New in 0.13.59

- **Degrees in Advanced Rig Controls.** A slider that turns one joint shows its angle, such as 84° for the elbow. Sliders that turn several joints at once, like Grip or Bend forward, stay in percent.
- **Type an exact number.** Double-click the number beside a slider and type the degrees or percent you want. It never goes past the end of the slider.

## New in 0.13.58

- **Mirror a pose.** Advanced Rig Controls has a new **Mirror…** button. It copies what the left side does to the right side or the other way round, for the tab you are on or for the whole body, or swaps the two sides. A swap also turns the body's own twist, lean, head turn and eyes to the other side.
- Measured on Genesis 9 and Genesis 8 Female: with every control that has two sides, the mirrored side comes out exactly opposite. Twists are mirrored with the other sign, as they turn the same way on both sides.

## New in 0.13.57

- **A phone or a book faces the eyes.** When a flat thing is held up to look at ("looks at the phone"), the hand turns palm up and tilts it so that its open side looks at the face. Before, it could end up under the hand.
- Seen in the tab on Genesis 9 with a phone and a bottle. AssetLoom can't tell a screen from a back: it shows the side that the hand doesn't cover.

## New in 0.13.56

- **Two characters on the same stairs.** When one comes down while the other goes up, the one who gets there later waits until the stairs are free. At the top it makes room first. Before, they bumped into each other, and one could step off the side and never arrive.
- **Sent to the same place.** A character no longer ends up inside another one that already stands there. It goes next to them, or stops behind them where the landing is too narrow to pass.
- Checked with a dressed Genesis 9 and Genesis 8 Female. The saved Blender copy of a character on stairs moves exactly as in the tab, on three staircases.

## New in 0.13.55

- **Looking at a thing in the hand.** Write "looks at the phone", "reads it" or "checks her phone", or choose **Hold … up to look at it** / **From here: look at …** under **Things in the scene…**. The hand brings the thing up in front of the chest and the head turns down to it. "picks up the phone, then looks at it" works as one sentence, and "lowers it" brings it down again.
- **The character looks at what it picks up** while the hand goes down for it.
- A lift goes away together with its pick-up when that step is removed or switched off.
- Tried in the tab on Genesis 9 with a phone. The thing lies in the palm as it was picked up: it isn't turned so that a screen faces the eyes.

## New in 0.13.54

- **One sentence for picking up and lifting.** Write "picks up the phone, then holds it to the ear", "picks up the bottle and takes a sip" or "picks up the cup, then lifts it to the mouth". The thing goes up at the first moment it is in the hand.
- **The arm comes down by itself.** A thing that is at the ear or mouth "from here on" is lowered before the character puts it down, drops it, throws it or gives it away. Before, the arm stayed up without it.
- "lowers it" at a moment where nothing is up now says so.
- Tried in the tab and in the saved Blender copy on Genesis 9 with a phone: at the ear from the moment it is in the hand, down again before it is thrown.

## New in 0.13.53

- **A thing that is picked up lies in the hand by its shape.** After "picks up the phone" or **Pick up …**, the phone, bottle or cup sits in the hand the way a held thing does, with the fingers closed around it, and turns with the hand. Before, it hung at the wrist. This is also in the saved Blender copy.
- **Then it can go to the ear or the mouth.** Go to a moment after it was picked up and write "holds it to the ear", "lifts it to the mouth" or "takes a sip", or use the new **From here: …** lines under **Things in the scene…**. The arm goes up from that moment on. "lowers it" or "hangs up" at a later moment brings it down again.
- Tried with a phone and a bottle on Genesis 9, in the tab and in the saved Blender copy. "Picks up the phone, then holds it to the ear" in one sentence doesn't work yet: write the second part at a later moment. After the thing is put down or thrown, write "lowers it" before that moment, or the arm stays up.

## New in 0.13.52

- **Stairs, one step at a time.** Characters already walked up stairs, but too fast and two steps at once. Now they slow down, set each foot flat on the next step, and keep away from an open side. It works for stairs that turn around halfway too.
- **Ask for it.** Write `climbs the stairs` or `walks down the stairs` in **Act it out**, or press **Go up the stairs** in the Nearby bar. AssetLoom finds stairs in a scene by their shape. Steps of rough stone without a flat top are not found.
- **A closed door is closed.** A character no longer walks through a door that was closed earlier. It takes another way if there is one. If not, it stops in front of the door, and the Nearby bar offers to open it.
- Tried with three staircases from a library and a dressed Genesis 9 and Genesis 8 Female.

## New in 0.13.51

- **A thing at the ear or the mouth goes after the head.** When the head turns, nods or leans while a phone is at the ear, or during a sip, the elbow and the upper arm follow, so the thing stays where it belongs. Before, it stayed where the ear or the mouth had been when you set it.
- Measured in a saved Blender copy of an animation that moves the head a lot: a phone stayed within 1 cm of its place at the ear for the whole take (before: up to 4 cm off), a bottle within 1 cm of the mouth during a sip (before: up to 7 cm off).
- For a thing you lifted before this version, lower it and lift it again to get this.

## New in 0.13.50

- **A shirt no longer comes through the back of a jacket.** AssetLoom tucks it under the jacket when the jacket is put on, also where the shirt is wide and hangs out at the hem. Hoods and collars stay outside. When the jacket comes off, the shirt gets its own shape back.
- Tried with five jackets on Genesis 9 and Genesis 8 Female. While the arms bend far back, a little of the shirt can still show at the elbows.
- A scene that was saved before keeps its old fit until something is put on again.

## New in 0.13.49

- **Jackets come off and go on again.** The character stands still, opens the jacket, lets it slide off both arms, and holds it folded in one hand. It can lay it on a table or the floor, take it back and put it on. Write it in **Act it out**: `takes off the jacket, puts it on the table, then puts it back on`, or choose it under **Things in the scene…**.
- **Only jackets that are open in front, and only with something under them** that covers the chest and back. AssetLoom says why when a jacket stays on. Nothing comes off unless you ask for it.
- The shirt under the jacket gets its own shape back when the jacket is off. The exported Blender copy has the whole movement.
- Tried with three jackets on a Genesis 9 and two on a Genesis 8 Female, all dressed.

## New in 0.13.48

- **A sip.** With a thing in one hand, write "takes a sip", "drinks" or "takes a bite" in **Act it out**, or choose **Take a sip from … here** under **Things in the scene…**. From that moment the arm brings the thing to the mouth, holds it there and comes down again, in about two seconds. Then the animation goes on as before.
- **As many sips as you like**, at other moments of the animation. **No more sips from …** takes them all away, and Undo takes back the last one.
- A thing that a character holds at the ear or the mouth now also stays there when you direct another character of the scene.
- Tried with a bottle on Genesis 9, in the tab and in the saved Blender copy. The arm goes where the mouth was when the sip was set: in an animation that moves the head a lot, the thing ends up some centimetres beside the mouth.

## New in 0.13.47

- **A held thing goes to the ear or to the mouth.** With a thing in one hand, **Things in the scene…** offers **Hold … to the ear** and **Lift … to the mouth**, and **Lower …** brings the arm back to where it was. In **Act it out** you can write "holds the phone to her ear", "makes a call", "drinks", "takes a sip", "lowers it" or "hangs up".
- AssetLoom finds what the arm has to do for this character and this thing: the upper end of the thing, a phone's earpiece or a cup's rim, goes there and the thing stays out of the head. When the arm can't bring it there, nothing changes and the tab says so.
- While the thing is up there, that arm no longer swings with the animation, so a phone stays at the ear while the character walks. The arm is set with the sliders of **Advanced Rig Controls**, so you can change it there. It is in the saved take and in the saved Blender copy.
- Tried with a phone, a bottle and a cup on Genesis 9. The head doesn't turn or tilt toward the thing, and the other characters of a scene can't do this yet.

## New in 0.13.46

- **Hats and glasses come off and go on again.** The character takes the hat by its brim, lifts it off, holds it in front of the body, lays it on a table or the floor, takes it back and puts it on. Choose it under **Things in the scene…**, or write it in **Act it out**: `takes off the hat, puts it on the table, then puts it back on`.
- **Only when you ask for it.** The Nearby bar never offers to take something off. AssetLoom offers only what sits on the head alone and has a name that says it is a hat or glasses.
- The hat of the saved character stays as it is. The exported Blender copy has the movement.
- Tried with a Genesis 9 (hat and glasses) and a Genesis 8 Female (hat), both dressed. Jackets and other clothes can't be taken off yet.

## New in 0.13.45

- **Shoes stand on the floor.** With **Use the scene's ground** on, a Genesis figure stood 7 to 9 cm deep in the floor. AssetLoom now measures the soles, with the shoes the figure wears.
- **It sits on the seat**, not in it. How high the hips have to be is measured on each body. The seat gives way by about 3 cm.
- **The hand lies on the handle of a door** instead of going through it.
- Tried with Genesis 9 and Genesis 8 Female, both in shirt, trousers and shoes. The shoes of the Genesis 8 figure still go about 2 cm into the floor in the animation that was used.

## New in 0.13.44

- **Hips and knees keep their size when they bend.** A body that is moved by its bones alone swells at the hip when it sits: a Genesis 8 Female of 62.5 litres gained one and a half. AssetLoom now measures each character once, when it is loaded, and gives it a shape that follows the bend and takes that back. Sitting, she is 62.5 litres again. Standing, nothing changes, and no bone moves differently.
- **It is measured, not made for one figure,** so it works for any Genesis body, and it never takes away more than the bend added. A body that gets no bigger when it bends gets nothing: a Genesis 9 with DAZ's own joint corrections, plain or a character of your own, is left as it is. Elbows and shoulders were measured too and keep their size.
- **Clothes follow it.** Jeans put on in the tab stay as far off the skin as before, sitting and in Slippery spot. Characters are loaded once more for this, so the first animation on each takes longer.
- **A folded umbrella is held around its body,** with the hook above the hand. Before, the hand stayed open beside the hook. The same goes for any thing whose handle is a hook, a loop or a strap.
- Tried with clothes on Genesis 8 Female and Male, Genesis 3 Female and Male, a plain Genesis 9, 3DU Lyra and April. Sitting, each Genesis 3 and 8 body is within 0.1 litre of its standing size (before: 1.5 to 1.7 litres more). Not tried: a body with a shape of its own far from the base figure.

## New in 0.13.43

- **The character uses doors.** It walks to the door, takes the handle, opens or closes it, and can walk on through. Choose it under **Things in the scene…**, or write it in **Act it out**: "opens the door, walks through, then closes the door".
- **Doors of your library work too**, when the door has a leaf of its own. Of 20 real ones 18 do; two have leaf and frame in one piece and are not offered. AssetLoom's **Living room** has a real door now, with a hall behind it. Build it again to get it in an older scene.
- **"Sits at the table"** finds the nearest chair that looks to the table and that nobody else has. A chair that stands too close is moved back to make room.
- **Nearby.** A small bar in the view offers what the character can do where it is: open or close the door, walk through, sit at the table, sit on a chair. Nothing happens until you press one.
- **It finds its way.** A character that walks somewhere goes through doorways and around furniture. One with an animation that already walks still steers as before.
- **Chairs, lamps and plants that a library scene shows several times** were missing in the picture, and one could be "sat on" where nothing was. They are there now.
- Tried with Genesis 9 in the living room, at one library door and in The Blue Loft. Not done: a character can still walk through a door that it closed itself, and a hand pushes flat on a handle rather than turning it.

## New in 0.13.42

- **Eyes closed and Wink on Genesis 3, 8 and 8.1 too.** Those models have three small bones along each lid, and the sliders now use them. 0.13.41 said they had none, which was wrong. Seen on Genesis 8 Female: eyes closed, wink, smile, sad mouth and raised brows all show.

## New in 0.13.41

- **A face in Advanced Rig Controls.** The **Face** tab has new sliders: **Eyes closed**, **Wink** (left, right or both), **Brows down / up**, **Inner brows down / up** and **Mouth corners down / up** for a smile or a sad mouth. Like every slider they hold for the whole animation, or from a moment on with **Keyframe pose**, and they are in the saved Blender copy.
- **With words.** In **Act it out**: "smiles", "looks sad", "frowns", "closes her eyes", "opens her eyes", "winks", "raises her eyebrows", "looks surprised", "opens her mouth", "neutral face".
- They move the bones of the face, so they need no morphs. Genesis 9 has all of them. Genesis 3, 8 and 8.1 close their eyes with morphs and have no lid bones, so **Eyes closed** and **Wink** are greyed out there; brows and mouth corners work.
- Seen on Genesis 9 only. The smile is small, because only the corners of the mouth and the cheeks move.

## New in 0.13.40

- **Hold a thing with both hands.** **Things in the scene…** has a new choice, **Hold … with both hands**, for things of 20 cm and more. A big thing dragged from the side menu onto the character is taken with both hands by itself.
- **Where the other hand goes.** On something long, like a broom, it takes the shaft further along. On something wide, like a big ball, a box or a tray, it goes to the far side, and both palms look at each other. When the thing is narrow, or the other hand cannot reach, it is held with one hand as before.
- **It stays there.** The other hand follows the thing through the whole animation, also in the saved Blender copy. **Let go** frees both hands.
- Tried with test shapes on Genesis 9 only. The turn of the other wrist is not limited to what a wrist can do.

## New in 0.13.39

- **Skirts keep their folds when the character moves.** The layers of a pleated skirt used to go through each other in a walk, and more when the character sat down. They now move in one piece, stay outside of the body, and slide along the lap. It works in the view and in the saved Blender copy.
- **Checked by itself for every skirt and dress.** When you put one on in the Animation tab, AssetLoom tries it in a few steps and sitting. It changes the skirt only where that is better. Trousers and shorts stay as they are. The line at the bottom says which skirts it changed.
- **Skirts are no longer squeezed when they are put on.** Fitting one over a shirt or a wider hip moves all of its layers together, so the pleats stay as their maker made them. This also goes for clothes you send to a character in Blender.
- Measured with the skirt of Back to school Ultimate Bundel 9: places where it goes through itself went from about 500 to about 37 in a walk, as many as its maker's own file has, and from about 940 to 90 when sitting. Three other skirts got better too. With the legs bent up very far (90 degrees or more), a skirt can still fold into itself.

## New in 0.13.38

- **Smart holding, tried with real props.** A bottle is now taken around its body with the neck up, not by the neck. A cup on its saucer, a bowl or a plate lies upright on the open hand, and the forearm turns so the palm looks up. A phone lies on the palm in front of the chest, not at the face. Fingers that already lay against the thing close with the others.
- Tried on a dressed Genesis 9 with a claw hammer, a smartphone, a bottle, a coffee cup, a flashlight and a folded umbrella from a DAZ library. (The umbrella was not right then; it is since 0.13.44.)

## New in 0.13.37

- **Smart holding.** A character takes a thing in the hand the way that thing is held. Add a thing to the scene, then choose **Hold … in the right hand** or **in the left hand** under **Things in the scene…**. Or drag a prop from the side menu onto the character: it goes straight into the free hand.
- **Found from the shape.** AssetLoom looks at the thing itself: a grip that hangs under a barrel (a water pistol) is taken by the grip with the barrel ahead, a hammer or sword by its handle, a bottle around its middle, a phone flat in the hand, a ball in the open hand. The name helps where the shape leaves a doubt. Something too big for a hand is refused, and nothing is changed.
- **Arm, hand and fingers set themselves.** The arm goes to where that kind of thing is held, and each finger closes until it lies on the thing, not through it. All of it shows as sliders in **Advanced Rig Controls**, where you can change it. The thing follows the hand through the whole animation, also in the saved Blender copy.
- **Let go** under **Things in the scene…** puts the thing back, opens the hand and gives the arm back to the animation. **Undo** works for both.
- A toy such as a water gun is only held ready. AssetLoom never aims it at anybody by itself.
- Tried with simple test shapes on Genesis 8 and a dressed Genesis 9, not with real props of a library and not on a Windows PC. The thumb closes with the fingers but does not wrap around yet, both hands on one thing are not built, and a thing can still pass through the body or clothes when the animation brings the hand close.

## New in 0.13.36

- **Advanced Rig Controls.** A new button in the Animation tab, under **Direct the character**, opens a panel that floats in the picture at the right. It has tabs for **Face**, **Body**, **Arms**, **Hands**, **Legs** and **Feet**, a choice of left, right or both sides, and a slider for each control: grip, every finger, finger spread, wrist, elbow, shoulder, spine, head, jaw, eyes, thigh, knee, foot and toes. The sliders turn the real bones of the model and are added to what the animation does, so the character keeps running while its hand makes a fist. Double-click a name to set it back.
- **For Genesis 3, 8, 8.1 and 9.** Each motion is worked out from the rest pose of the model itself: which way a finger points and where the palm faces. The same slider does the same on every generation and on both sides. A control the model has no bones for is greyed out.
- **Hand poses and T-pose.** In the Hands tab, **Open**, **Relaxed**, **Fist**, **Point**, **Pinch** and **Flat** set all fingers at once. The Body tab has a **T-pose** slider. Writing "t-pose" or "makes a fist" in **Act it out** does the same.
- **Keyframe pose.** What you set holds for the whole animation. **Keyframe pose** keeps it from this moment on instead: before it the character moves as it did and goes over into the pose in half a second. Keep another pose later to change it again. **Kept poses…** goes to one or removes it, **Reset controls** sets the shown sliders back, and Undo takes a change back.
- **Search.** The box at the top finds a control by its name or by the name of a bone, and offers to turn any single bone with the mouse.
- **Saved and exported.** The controls are saved with the take, and the saved Blender copy has them baked in.

## New in 0.13.35

- **Outfits fit as they were saved.** An outfit is saved with settings of its own pieces, such as a shirt's "vest on" or a vest's "short". They were ignored, so the shirt came through the vest and hung over the skirt. They are now set on each piece when it is put on, in the Animation tab and everywhere else clothes go to Blender.
- **The fit is checked by itself.** Each time something is put on a character in the Animation tab, AssetLoom looks at every pair of pieces. A patch of the inner piece that shows through the outer one is tucked under it. A collar, a sleeve or a hem that comes out at an opening stays. The line at the bottom of the tab says what was set and tucked in. Outfits loaded before are rebuilt once.

## New in 0.13.34

- **Move whole character is smooth.** The model goes with the mouse at once and stays under it. Before, every small step waited for Blender to work out the whole performance again, so it moved in jumps, and the view slid along with it. Blender is now asked once, when you let go.
- **The side menu adds anything.** The list at its top shows **Animations**, **Clothing**, **Hair**, **Accessories**, **Props**, **Environments**, **Scenes**, **Sets of objects**, **Characters** or **Everything**. Drag clothes or hair onto a character and that one wears them; double-click puts them on the character you direct. A prop or a place goes into the scene. A character comes in and plays the animation that is open. What the characters already do stays. The button is now called **Hide side menu**.
- **The thigh correction works for Genesis 8 too.** The correction that lowers the top of the thigh when a character sits was only made for Genesis 9. A Genesis 8 or 3 figure now gets it as well, driven by each hip's own bend, also when no DAZ joint corrections are installed for it. Clothes take the correction over from the body. Characters loaded before are rebuilt once.
- **Your changes from the PC are in.** The Design appearance in the Animation tab, the joint corrections on import and the thigh correction for Genesis 9 are now part of AssetLoom on GitHub. The "…" and "‹" signs in the animation cards are readable again.

## New in 0.13.33

- **A website as a catalog, with the shops that sell each item.** For a website that lists items it doesn't sell, tick **Use as a catalog** in *Add website...* or *Edit...*. AssetLoom reads the website's whole public list once a week and matches the names with the products of the DAZ store, Renderosity and RenderHub. Each card names its shops, and its buttons open the item there. An item no shop has shows its picture and title with **Couldn't find**. The list next to the search shows all items, those sold by a shop, or those it couldn't find. Search looks through the whole list at once. The website's own pages are never opened.

## New in 0.13.32

- **From a card to the shop that sells the item.** Click a card of one of your websites that isn't a shop: AssetLoom looks for the item at the DAZ 3D store and RenderHub, and **Open at DAZ 3D** or **Open at RenderHub** opens its page there, with the price. A double click does the same when the card has no price of its own. Only a page with exactly the same name counts; otherwise **Search the shops** looks in all the shops of your settings.

## New in 0.13.31

- **Your own websites in the Online tab.** Press **Add website...** and type the address of a shop, a category page or a blog feed. Its items show as cards with picture, name, maker and price, and the website stays in the list next to Poly Haven and ambientCG. Search looks for your words on that website, **Show more** gets its next page, and **Edit...** and **Remove** change your list. A card opens its web page, or looks for the item in your library. Nothing is downloaded from there.
- **For websites that don't let programs read them** (or that build their page in the browser, like the search of the DAZ shop): **Open website to take cards** opens the website in a window of AssetLoom. Search or browse there, then press **Take the cards on this page**. Those cards stay in the Online tab.

## New in 0.13.30

- **Switch the model inside the animation view.** The new **Model…** button next to the scene lists your own models that fit the animation, and the plain character. Choose one and it takes over, without going back to the cards: the cues, the cuts and the place you gave the character stay. It works while the animation is alone in its scene, before another character, a thing or a world is added.
- **A Textures switch.** **Textures** next to it shows the characters with their skin, hair and clothes textures, as the Design tab does, and takes them off again.
- **Full mesh opens again.** With **Full mesh**, a character whose mesh is divided finer for the picture (most Genesis models) failed to open with an error. It opens now.

## New in 0.13.29

- **All the models of your folders.** **Your models** under **Played by** now also lists the other characters saved in the folders your models are in, from every such folder, and each only once: a copy of the same file is not shown twice.
- **A character has its skin colour.** A model whose first surface is its nails was drawn all red in the Animation tab. It now has the colour most of it is made of.

## New in 0.13.28

- **Your own models play the animations.** The models the Design tab knows, like April, now play the animations of the Animation tab by default: a female model plays those for women, a male model those for men, each for its own Genesis generation. An animation nobody of yours fits still plays on the plain character. **Played by** shows **Your models** next to **Plain character**: its menu says who plays what, lets you change it, and adds another character you saved from DAZ Studio.

## New in 0.13.27

- **The feet follow a world from the start.** When you build a world or bring an environment of your library into the Animation tab, the character walks on its ground at once: up a kerb, over steps, onto a floor. You no longer press **Use the ground** for that.

## New in 0.13.26

- **Tinted surfaces.** A surface that colours its texture (a red wall made from a grey texture, a darker wood) is drawn in that colour in the Animation tab, as Blender shows it. Before, the texture was shown without its tint.

## New in 0.13.25

- **Every texture of a thing.** A wall, a floor or a piece of furniture that is painted from several textures now shows all of them in the Animation tab. Before, such a thing kept one colour.
- **Characters with their textures.** Tick **Show the characters with their textures** under **World…** and the skin, hair and clothes of the characters are drawn with their textures too, while they move. Without the tick they keep one colour, which is a little faster.

## New in 0.13.24

- **Things and worlds with their textures.** What stands still in the Animation tab (a chair, a house, a whole environment of your library) is now drawn with its own texture instead of one colour: the tiles of a floor, the lines of a court, the pattern of a quilt, bricks and windows. Leaves and wire fences have their gaps. A texture is shown up to 1024 points wide, and only for a part that is painted from one texture; other parts keep their colour, and so do the characters. Nothing has to be added again for this.

## New in 0.13.23

- **Rooms of your library open by themselves.** **Look through what is in front of the character** is ticked from the start, so a bedroom or a kitchen of your library shows its inside instead of the top of its ceiling. Untick it under **World…** to see everything.
- **Detailed sofas count as seats.** A seat with very many faces (a sofa with cushions) was passed over. It is found now.

## New in 0.13.22

- **Sit on the seat you click.** A world with more than one seat has **Sit on a seat of … that you click** under **Things in the scene…**. Choose it, then click on the ground at the bench, sofa or chair you mean: the character walks there and sits down. The way of directing you had before comes back by itself.

## New in 0.13.21

- **Sit down in a world.** A bench of a street, a sofa or a chair of a room can be sat on, also when it is part of a whole environment of your library: **Things in the scene…** → **Sit on the nearest seat of …**, or write "sits on the bench". The character walks to the seat that is nearest, turns its back to it and sits down. In a set of your library, a seat is a part of its own that has a back or is called a bench, sofa, chair or stool; bins, crates and tables are left alone.
- **To a chair at a table.** Coming from behind, the character now steps in beside the chair instead of walking a wide curve in front of it, where the table stands. The chairs of the built living room are pulled out from the table.

## New in 0.13.20

- **Look through what is in front of the character.** A new tick under **World…** leaves walls, roofs and trees that are between you and the character out of the picture, so you can look into a room or past a tree from any side. Only big things are opened, only above the shins and only in front of the character: the floor, a chair and a bench stay. Everything is still in the scene and in the saved Blender copy.
- **The colours of textures are as bright as they should be.** In 0.13.19 the colour a thing got from its texture was shown much too dark. Bricks are red-brown and leaves light green now. Add a thing again to give it the right colour.

## New in 0.13.19

- **Your own environments as worlds.** **World…** → **From your library** now opens the cards straight on your environments (scenes are in the list beside them), and the one you double-click comes around the character instead of beside it. A DAZ environment has the same measure as Genesis, so its size is right as it is.
- **A whole set fits in the picture.** What stands still is read once and then only drawn, so the Animation tab now shows up to 1.6 million points of it. A street of 120 parts used to lose 70 of them ("meshes omitted"); now all of it is there. When something still has to be left out, small things you added and the big parts of a world stay.
- **Things have the colours of their textures.** The picture in the Animation tab has no textures, and a set often paints many things from one sheet, so everything had one colour. Each thing you add now gets the colour its texture has where the thing uses it: trees are green, asphalt is dark, wood is brown. Things added before this version keep their colour until they are added again.

## New in 0.13.18

- **Worlds around the character, at its size.** The new **World…** button in the Animation tab builds a city street, a park, a living room or a basketball court around the character: a door is 2.03 m high for somebody of 1.72 m, a seat 0.45 m, a kerb 0.15 m, a storey 3 m, a rim 3.05 m, and all of it is made as much bigger or smaller as your character is. **From your library…** takes one of your own environments or scenes, which come in at the character's size because both use DAZ's measure. Every world in the scene is listed in the same menu with a tick: switch it off and on at any time, it stays in the scene. Drag a world by the ring under the character, and press **Use the ground** so the feet follow its kerbs and steps.
- **Bring it back.** A thing that was taken out of the scene is listed under **Things in the scene…** as **Bring … back**.

## New in 0.13.17

- **Back and forth as often as you like.** A third throw of the same thing gave an error ("maximum recursion depth exceeded"). Each throw of a thing is now kept apart, so it can go there, back and there again.

## New in 0.13.16

- **Throw it back.** Who caught something can throw it on: click that character's name in the picture and choose **Throw what it carries to …, who catches it** (or at them, or drop it, or put it down). A catcher who is walking gets the time to stop and turn around, and the caught thing goes around the body into the carrying hand.

## New in 0.13.15

- **Throw it to somebody who catches it.** Under **Together…** choose **Throw what it carries to …, who catches it**, or write "picks up the ball, then throws it to Genesis 9". The other character stands still, turns to the one who throws, takes the thing out of the air with both hands and carries it on. "Throws it **at** …" still hits them.

## New in 0.13.14

- **Softer cuts, the hips too.** Where a part of the animation is cut out, the hips now come from the height they had instead of jumping there: a jump that is cut to its landing comes down, and somebody who was sitting comes up.

## New in 0.13.13

- **A thrown ball turns.** A ball that a character carried and then throws or drops turns again once it has left the hand: a little while it flies, and fully when it rolls out on the ground. In the saved Blender copy too.

## New in 0.13.12

- **A cleaner kick.** The feet of the one who kicks no longer push the ball aside before the kick, and only the kick you asked for with **Kick … to** is aimed: when the ball then meets the other character's own stepping feet, they send it on the way they move.

## New in 0.13.11

- **Kick it again, or back.** A ball that was kicked, thrown or dropped is now kicked or picked up where it lies at the moment you choose **Kick …** or **Pick up …**, not where it was put first. Click the other character's name in the picture and choose **Kick … to** to send it back.
- **Room for the walk.** When the character has to walk to a ball or a chair and the animation is nearly over, the take gets longer by itself.

## New in 0.13.10

- **A ball that is kicked to somebody gets there.** In 0.13.9 it went where the foot happened to swing and passed beside the other character. Now the kick sends it to where they stand, and it bounces off their legs and feet as well as their body.

## New in 0.13.9

- **Kick the ball to somebody.** With more than one character in the scene, **Things in the scene…** offers **Kick … to** each of the others, and **Act it out** reads "kicks the ball to Genesis 9". The character goes around the ball to the side that is away from the other one, and kicks it their way.

## New in 0.13.8

- **Kick the ball.** **Kick …** under **Things in the scene…**, or "kicks the ball" in **Act it out**: the character goes to the ball from where it is and on through it, and its foot kicks it away. Physics is switched on for that, so that the ball flies, bounces and rolls.

## New in 0.13.7

- **Cuts go over softly.** Where a part of the animation is cut out, the pose no longer changes at once: within a third of a second the body turns from how it was before the cut into what follows, in the tab and in the saved Blender copy.

## New in 0.13.6

- **Sit on: it walks there.** **Sit on …** under **Things in the scene…**, or "sits on the chair" in **Act it out**, no longer puts the character in front of the chair. It walks to it from where it is, around it when it comes from behind, turns its back to the seat, sits down, gets up again and goes on with its animation. Make the cue longer to keep it sitting.
- **Physics: the ball turns while it rolls.** A ball that rolls or is kicked turns as far as it goes, also in the saved Blender copy.

## New in 0.13.5

- **Physics: hang it from a hand.** Take a hand and pull it up: the arm stretches above the head first, then the whole body leaves the ground and hangs from that hand. The head and the chest work as before.
- **Physics: the ball meets what stands around.** A ball that falls onto a chair or a table lies on it, one that rolls against a big thing comes back from it, and it bounces off a character that is in its way.

## New in 0.13.4

- **Fixed: Physics while you hold the character up.** From 0.13.0 to 0.13.3 the body came up with your hand, but its legs kept walking or running in the air and its animation went on, until you let go. Now, as long as you hold it, the legs and the arms that you do not hold hang loose and the animation waits.

## New in 0.13.3

- **Write what happens with your things.** In **Act it out**, "picks up the ball, then throws it" takes the ball you added in place of a rock: write its name, a word of its name, or just "ball" when there is one. "Sits on the chair" sits down on the chair you added.

## New in 0.13.2

- **Pick up a thing you added.** **Things in the scene…** has **Pick up …** for a small thing like a ball: the character goes to it, picks it up and carries it. From then on it is in its hand like a rock: **Put it down**, **Drop it** and **Throw** among the gestures, **Give what it carries** and **Throw what it carries at …** under **Together…**. It holds in the saved Blender copy.

## New in 0.13.1

- **Physics moves the small things too.** With **Physics** on, a small thing you added, like a ball, falls to the ground from where it is, bounces and comes to rest. A foot that reaches it kicks it: it flies off the way the foot goes and rolls out. Big things, like a chair or a house, stay where you put them. It holds in the saved Blender copy.
- The ring of a thing stays on the ground under it while the thing is in the air.

## New in 0.13.0

- **Physics.** The **Physics** button in the Animation tab turns gravity on for the characters of the scene. Take one by the hips or the chest with **Grab like a doll** and lift it: the whole body comes up and hangs from your hand, legs loose, and its animation waits. Let go, and it falls. From a little height it lands on its feet and the knees give. From higher it goes down, lies there, gets up and goes on. Everything else works as before with Physics on: gestures, animations from the side menu, things, cuts. It is saved with the take and holds in the saved Blender copy.
- **Sit on a thing you added.** **Things in the scene…** has **Sit on …** for a chair, a bench, a box: the character stands in front of it, its back to it, and sits down on its seat. **Keep in place** is switched on, so that it stays there.
- The ring of a thing now lies under the thing itself, also when the thing was saved away from its own middle.

## New in 0.12.99

- **Add a thing to the scene.** **Add a thing…** in the Animation tab shows the props, environments and scenes of your library: a chair, a ball, a car, a house. Double-click one and Blender loads it into the scene that is open, next to the character. Drag it by the ring under it to where it belongs. **Things in the scene…** turns one a quarter or takes it out again. Where the things are is saved with the take and holds in the saved Blender copy. **Use the ground** lets the feet step on them.

## New in 0.12.98

- **Cut the animation.** In the Animation tab, go to where a part begins and press **Cut starts here**, then go to where it ends and press **Cut ends here**. That part does not play any more, and the character goes on from where it was. Cuts are listed below the buttons: untick one to bring the part back, tick it to cut it again, or press **Remove this cut**. Nothing of the animation is lost. Each character has its own cuts, and they are saved with the take and hold in the saved Blender copy.

## New in 0.12.97

- **Throw it at somebody.** Write "picks up a rock, then throws it at Genesis 9", or choose **Throw what it carries at…** under **Together…**. The character looks at the other one and the rock flies there, also when the other one is walking.
- **Fixed:** in the saved Blender copy, a character that only played its animation was not hit by a thrown rock. It is now, as in the tab.

## New in 0.12.96

- **A thrown rock hits.** A rock that is thrown and meets another character on its way stops there and falls down. Who is hit stumbles, finds their balance, looks what happened and goes on. A harder throw (**Strength**) hits harder. It also holds in the saved Blender copy.

## New in 0.12.95

- **Drag the whole character.** With **Move whole character** on, take the character with the mouse and drag it over the ground, like picking up a doll and putting it somewhere else. It stays under the mouse. A click on the ground still puts it there, and Shift-click turns it.

## New in 0.12.94

- **Move the whole character.** **Move whole character** in the Animation tab, then click on the ground: the whole character stands there. Shift-click turns it to look that way. (This was in the list as "Choose where it starts".)
- **Keep in place.** A switch next to it. On, the character stays where it is and walks or runs on the spot. Off, its animation carries it along again. It is kept for each character, saved with the take, and holds in the saved Blender copy.

## New in 0.12.93

- **A carried rock moves in the saved Blender copy.** Since 0.12.90 the rock was carried, thrown and handed on in the window, but in the saved Blender copy it stayed where it lay. Now the copy has it in the hand, in the air and where it lands.
- **Who was given a rock can let go of it.** After one character has handed the rock to another, that one can throw it, drop it or put it down like anybody.

## New in 0.12.92

- **Giving a thing to somebody.** A character that carries a rock can hand it to another one: write "gives it to" and the other character's name, or choose **Give what it carries** under **Together…**. They walk up to each other, one holds the rock out, the other takes it and carries it from then on.

## New in 0.12.91

- **Putting a thing down, dropping it, throwing it.** A character that carries a rock can let it go again: write "puts it down", "drops it" or "throws it", or choose **Put it down**, **Drop it** or **Throw** among the gestures. Put down, the rock lies at the character's feet. Dropped, it falls from the hand. Thrown, it flies ahead and lands; **Strength** sets how hard.

## New in 0.12.90

- **Picking a thing up.** Write "picks up a rock" (or stone, ball, thing), or turn on **Picks it up** for a rock in the list of cues. From that moment the character goes to the rock, stops, bends down, takes it with the right hand and carries it along. Drag the rock to another place and the character goes there. The saved Blender copy has the rock moving with the hand.

## New in 0.12.89

- **Characters step around each other.** With several characters in a scene, nobody walks or runs through anybody any more. Who has somebody standing in the way goes around them and returns to their own path. Two who come towards each other both step to their right and pass. A faster one overtakes. Characters side by side, and two who shake hands, hug, high five or push, are left as they are.

## New in 0.12.88

- **Going on in the direction the character faces.** An animation that a character goes on with now starts turned the way the character faces at that moment, so a walk after a turn leads on in the new direction. This also holds for **Continue** with a clip of the Blender scene.
- **The same animation again.** The menu next to the scene also lists the animation that is open, so a character can go on with it once more.

## New in 0.12.87

- **A character goes on with another animation.** Drag an animation from the menu next to the scene onto a character, and that character continues with it when their own animation ends, from the place where they are then. Dropped anywhere else in the scene, it still brings in another character. The new part is in the list of cues, where you can move or remove it.

## New in 0.12.86

- **Animations next to the scene.** After you open an animation, a menu on the left shows the other animations of the same set first and all your other animations after them. Drag one into the scene, or double-click it, and another character comes in with it. **Hide animations** in the bar above closes the menu and **Show animations** brings it back; AssetLoom remembers which you chose.

## New in 0.12.85

- **One character pushes another.** Choose **Push** under **Together…**, or write "pushes Genesis 9" or "shoves her over". The first one walks up and pushes with both hands, and the other one stumbles back, catches themself and takes a moment, or falls and gets up again. *Falls down*, *Strength* and *Pause after* in the list change how it ends.

## New in 0.12.84

- **Hugs that fit the two bodies.** AssetLoom measures chest and back of both characters, clothes included, so that they really touch and the hands lie on the back. With different heights the taller one hugs over the shoulders and the smaller one around the waist.
- **Both get to their place.** Somebody who already looked the right way stopped a little too early in a handshake, hug or high five.

## New in 0.12.83

- **Hands that really hold each other.** In a handshake the fingers close around the other hand, in a high five the palms meet, and in a hug one arm goes over the shoulder and the other around the side.

## New in 0.12.82

- **Several characters in one scene.** *Add a character…* in the Animation tab brings the cards back: double-click an animation, and somebody else comes in with it. One can walk while another runs. Click a name in the picture to direct that character. *Choose where it starts* puts it somewhere else (Shift-click: where it looks).
- **Shake hands, hug and high five.** Choose it under *Together*, or write "waves, then hugs Genesis 9". The two walk up to each other, the first one waits, and their hands meet. Drag the ring to change where.
- **The exported Blender copy has everybody in it.**

## New in 0.12.81

- **Sit down and jump in the Animation tab.** Write "sits down for 4 seconds" or "sits on the ground" in *Act it out*, or choose it under *Gesture*. The character uses a chair or bench behind it, if there is one. Switch on *Jumps over it* for a rock, and the character jumps in time, wherever you drag it.
- **Keep a hand somewhere, and use your own moves again.** *Keep a hand here* holds a hand on a spot. *Repeat here* plays chosen actions again, and moves you save can be used on another animation and in a sentence. *Go on now* and *Wait +1 s* set how long a pause takes.

## New in 0.12.80

- **Choose who plays the animations, and what they wear.** *Played by* above the animation cards shows your characters, *Wears* your clothes, hair and accessories. Double-click to choose, or to take something off again.
- **Hair for another figure is ready sooner.** The *Upgrade* tab fits dense hair up to twice as fast.

## New in 0.12.79

- **Pick an animation from its card in the Animation tab.** The tab shows all animations of your library, with a search and a choice of character and length. Double-click one: it plays on its character and the cards make way for it. *All animations* brings the cards back. The first time a character is used takes longer.
- **Tell the character what to do.** Give it a mood from any moment on (tired, scared, limping and more), or write what happens, for example "trips on a rock, looks around, then limps on". It can also wave, point, cheer, bow or pick something up.
- **The character minds its surroundings.** With *Use the ground* on, it goes around walls and furniture, or bumps into them and staggers back. It stops at deep edges, and its feet lie on slopes. A rock that a foot hits rolls away.
- **Very dense hair for another figure.** The *Upgrade* tab needs much less memory for hair with over a million points. It says so when an item is a second skin that can not be changed.

## New in 0.12.78

- **Skins for another Genesis figure work far more often.** The *Upgrade* tab took many skins, make-ups and clothing styles for facial expressions. It now knows them, also skins that come in one file with the eyes and lashes, and items in folders such as "Genesis 9 Toon". Make-up for the face no longer changes the skin of the body.
- **Walk to a place and up the stairs in the Animation tab.** A standing character walks to where you click. With *Use the ground* the feet step up and down on the stairs, ramps and curbs of the scene.

## New in 0.12.77

- **More props can be changed for another Genesis figure.** The *Upgrade* tab now also takes swords, rings and other hand props that do not say which figure they were made for. It reads the name ("G8F", "G8M"), or looks whose hand the prop lies in.
- **The Animation tab listens to more.** Click on the ground to send the character there, let it look at something, jump, stop and wait, slip, or go faster and slower. Playback with hair and clothes is faster.

## New in 0.12.76

- **Animation tab: characters can really fall.** Switch on *Falls down* for a rock or a push, and the character goes to the ground, lies there for a moment and gets up again. Pull a part hard, and the whole character staggers that way.
- **Swords, bags and food made for older Genesis figures go into the hand in Blender**, also on Genesis 9. A pair, such as two pompoms, goes to both hands, and things for the neck or wrist are attached there.

## New in 0.12.75

- **Animation tab: act it out like with a doll.** Open a Blender scene with an animated character, press *Play*, and pull any part of it: the whole body follows. Push the character, or drop a rock in its way: it trips, catches itself, looks what happened and goes on from there. Drag the rock and everything after it changes. *Keep going +5 s* lets the motion run on after its end. *Export* writes it all into a copy of your Blender file.

## New in 0.12.74

- **Folders open faster.** A small folder of a big library shows at once, and right-clicking many items no longer stops the window for a moment. The details of an item load in the background.
- **Rings, swords and other hand props go onto the right finger or hand in Blender**, when their file says where they belong, also while a chair or another prop is selected.
- **Clearer answers from Blender** when a pose is for a chair, when an expression needs dials the character does not have, and when a file is only a heading in the library. Layers of makeup are counted too.

## New in 0.12.67

- **Items that keep their shapes in their own file arrive sooner in Blender.** Some hair and toon items store everything in one big file, which was read again for every shape in it. Now it is read once: one hair of 23 MB took 32 seconds instead of 57.
- **Simulation settings (dForce) say why they do nothing in Blender.** Before, sending one only answered "No material changed".

## New in 0.12.66

- **Hair made of single strands now shows up in Blender.** dForce hair, beards, eyebrows and body hair are thin lines in their files, and Blender left those out of every picture. *Send to Blender* now gives each strand its real thickness and its color from root to tip, and adds the extra hairs that DAZ Studio only makes when it renders.
- **That hair follows the character.** Hair of this kind that only lies on the skin stayed in place when the character moved. It follows every pose now.
- **Hair colors work on it too.** Send a color for such a hair while the character wears it.

## New in 0.12.65

- **AssetLoom keeps a history of its own program files.** When they change, by an update or by your own coding, a copy is kept two minutes after the last change. Click *Update* in the toolbar and then *Earlier files...* to see what changed when, and to go back to any of the newest 40 copies.

## New in 0.12.64

- **Very detailed clothing and hair arrives in Blender sooner** when it is made for another figure than your character. A pair of heels with 1.3 million points took under 3 minutes instead of nearly 4 in a test.

## New in 0.12.63

- **Starting AssetLoom twice brings the open window to the front.** Before, a second window opened on the same library. The two got in the way of each other: settings could get lost, and only one window heard Brave. When the files of AssetLoom itself changed in the meantime, the open window restarts with them.

## New in 0.12.62

- **A pose only shapes the outfit it comes with.** Other outfits of the same maker have poses with the same names, and wearing one of those could give the clothing the wrong shape.

## New in 0.12.61

- **Clothing follows the pose it was shaped for.** Some makers, such as StudioRQL, keep a shape of the dress next to each pose, so a skirt lies over the legs when someone sits. Send the pose while that clothing is on the character: the clothing takes its shape by itself, in DAZ Studio and in Blender. The next pose takes it off again.
- In Blender, such shapes of clothing work when you send them yourself too. Many did nothing before, two could add up, and *Reset* did not take them off.

## New in 0.12.60

- **Clear many saved Brave cards at once.** Pick a filter in the Online tab, such as *Already in my library* or *Downloaded*, or type a word. Then press *Remove these...*. You first see which cards go, and *Undo remove* brings them all back.
- Undo now also remembers that a card was marked as downloaded.

## New in 0.12.59

- **Your saved Brave cards say when you already have the item.** In the Online tab a card is marked *Already in your library* when the same product is there, also when you added it by hand and only the folder has its name. A new filter shows only those cards, or only the ones you still miss.
- Saved cards no longer run out of the window on the right when a website has a long name.
- Pictures that miss their last bytes are now read, as DAZ Studio and Blender do. Before, a tattoo or texture like that could be left out of the 3D view.

## New in 0.12.58

- **Presets that show or hide parts work in Blender now.** Swap the heel type of a boot, open a car window, hide the feet inside a shoe or let the blades of a helicopter turn: send the preset, and the part changes on the item in your scene. If the item is not there yet, it comes along.
- A preset that only changes settings of DAZ Studio itself, such as smoothing, now says so. Before, you only read that nothing was imported.

## New in 0.12.57

- **Scenes keep their daylight in Blender.** Many DAZ scenes are lit by the sun and sky of DAZ Studio. They arrived in Blender in the dark, and now get the sun and sky of Blender, at the same time of day.
- **A missing file no longer looks like a failure.** When one file of a prop, scene or light set is missing, everything else still arrives in Blender. AssetLoom now names the missing file instead of saying that the send failed.

## New in 0.12.56

- **Layers of clothing stay apart in a pose, too.** In Blender, clothes that lie under other clothes now bend the same way as those. So a swimsuit no longer shows as a patch through the shorts when a leg is raised. A thin strip can still show between the legs.

## New in 0.12.55

- **Layers of clothing stay apart in Blender.** Underwear no longer comes through the dress or shorts on top of it, and a dress no longer comes through a top. When you send a piece to a character that already wears something, AssetLoom sees which one is on top and gives both a little room. A strong pose can still make some of the lower layer show. If Blender is open, restart it once to get the new add-on.

## New in 0.12.54

- **An outfit puts the feet in its high heels.** With one person in the outfit bar, the foot pose that comes with the shoes is sent along, to DAZ Studio and Blender. A line in the bar says so, and lets you leave it out.
- Blender finds the foot pose of more shoes, also when the maker keeps it in another folder of the product.

## New in 0.12.53

- **Genesis 9 clothing and hair fit Genesis 8 characters in Blender by themselves.** Before, only the other way around worked. Very dense hair is fitted about three times as fast.
- Tattoos made for another texture layout of the same figure lie at the right place in Blender. One that is made for another figure is refused with a reason.

## New in 0.12.52

- **Colors for face markings, tattoos and other layers on the skin work in Blender.** The marking gets the new color, metal or glow; before, the skin of the whole face was changed.
- Belts, ties and other pieces with bones of their own are put on the character in Blender. Before, they were refused as made for another figure.

## New in 0.12.51

- **Tattoos, cuts and bruises can be sent to Blender on their own.** They go onto the skin of the character in the scene, as part of its material, and stay when you give the character another skin.
- **Flowers, hair clips and other small things are attached to the head by themselves** when you send them to a character in Blender, also those made for Genesis 8 on a Genesis 9 character.
- Hair for Genesis 9 with many bones of its own is no longer refused in Blender, and no invisible cap stays behind. Very dense hair is shown without smoothing while you work; the render keeps it.

## New in 0.12.50

- **Characters with a lot of hair open about three times as fast the first time** in the Tailor and Design tabs. When clothing arrives in Blender, the message names it, also when it has buttons.

## New in 0.12.49

- **Your character opens much faster the first time** in the Tailor and Design tabs, most of all one that wears many things.
- Closing an item while the character is still loading no longer leaves an error in the log.

## New in 0.12.48

- **Tattoos, cuts, bites and bruises are part of the skin.** On your character in the Tailor and Design tabs they are never a second mesh. Cuts and scars bring their relief, tattoos made for another texture layout lie at the right place, and what lies on clothes or on the eyes shows too. Each character is read again once, so the first opening takes up to a minute.
- **Open a tattoo in the Design tab** and it is on the body of your character, in its shape and pose. Before, it was a flat sheet.

## New in 0.12.47

- **The model's underwear is real cloth now.** In the Tailor and Design tabs it follows the hips, waist, seat and legs of your character, standing and in poses, with smooth edges. It also follows your character's own body shapes. The front stays plain and smooth.
- **Save and send to Blender** from the Tailor and Design tabs. The new fit, with your design on it, goes on the character in your Blender scene. When there is none, the character you chose comes along, with its bones, skin and body shapes.
- **Hips, knees and elbows bend without a pinch.** The figure in the Tailor tab now bends the way DAZ Studio does it, with DAZ's own joint corrections from your library, and the clothes go along.
- **Character parts.** Press *Model* in the Tailor or Design tab to switch single clothes, shoes, accessories or the hair of your character on and off. It is remembered for each character.
- **Skin no longer comes through clothes in Blender.** Clothing you send is moved off the skin, and stays off it in every pose and in animations. The add-on in Blender updates itself (version 0.10.42).

## New in 0.12.46

- **Your own changes to the model show right away.** When a zip of yours changes how AssetLoom reads a character, characters you opened before are read again, too. The first opening then takes up to a minute.

## New in 0.12.45

- **More high heels and boots sit right on your character**, in the Tailor and Design tabs. Also when its feet were left flat in the file.
- **Body shapes from full-body shape packs count for your character.** They were left out before. Each character is read again once, so the first opening takes up to a minute.

## New in 0.12.44

- **Tattoos and high heels on your model.** In the Tailor and Design tabs, tattoos and body paint show on your character, and high heels sit right on its feet. Each character is read again once, so the first opening takes up to a minute.

## New in 0.12.43

- **Update AssetLoom with your own zip.** Click *Update* in the toolbar and drop your zip in the window. The new version is started once out of sight first, so a mistake in it changes nothing. A zip made from an older AssetLoom gets a warning, and *Go back* brings back the version before.

## New in 0.12.42

- **Your model wears what it wears in its file.** Clothes, shoes, jewelry and accessories that are on your character now come along to the Tailor and Design tabs. What is worn at the same place as the item you work on is taken off, and the rest stays under it. Private body parts are not shown.

## New in 0.12.41

- **See your designs in any pose.** The 3D view of the Design tab now has the same pose list as the Tailor tab, so you can place and move a design while the model walks or sits. The pose itself is not saved.
- **Clothes stay clean when the model sits.** Far less skin comes through the cloth in both tabs.
- *Another pose from my library* answers much faster in a large library.

## New in 0.12.40

- **Clothes lie smoother on your character** in the Tailor and Design tabs: no more small streaks beside the armpits, and a softer line down the chest.

## New in 0.12.39

- **The Design tab shows clothes on the body of your own character.** Before, it put your character’s head on the plain Genesis body. The item is now fitted to the character as in the Tailor tab; what you save does not change.
- **Underwear on or off.** A new box beside *Model* in the Tailor and Design tabs. Without it the body is smooth, like a figure in a shop window. The underwear also has the right cut on Genesis 9 now: its legs were far too low.
- **Try clothes in any pose from your library** in the Tailor tab: *Another pose from my library* takes one that stands or walks, *Choose a pose...* any file. Cloth no longer crumples under the arms when the model moves.

## New in 0.12.38

- **Genesis 8.1 characters can wear Genesis 8 clothes in the Tailor and Design tabs**, and the other way around. The two bodies are the same, so nothing has to be converted. The model you chose for one of them also comes by itself for clothes of the other.

## New in 0.12.37

- **Clothes are converted by themselves for another Genesis figure.** In the Tailor or Design tab, choose a Genesis 9 character for a Genesis 8 shirt (or the other way around). The Upgrade tool makes a new item that fits, and you go on working on that one. Your changes and designs come along, and the original stays as it is.
- **Smooth edges in all 3D views.** The outline of the model and the clothes no longer has steps.

## New in 0.12.36

- **Your clothes are now worn by a real, sharp model.** The Tailor tab and the 3D view of the Design tab show a character with skin, hair and eyes. *Model* lets you take any character of your library.
- **Auto fix: skin no longer comes through the clothes** in the Tailor tab, on your model and in the poses you try. What you save goes on with that in DAZ Studio.
- **Shape cloth by hand:** Pull, Smooth, Looser, Tighter and Put back, on one side or on both.

## New in 0.12.35

- **Links on your saved Brave cards open in Brave.** Every website a scan found opens in a new tab in Brave, not only the shops AssetLoom knows. It needs version 0.19.25 of Cross Reference Finder; with an older one, or while Brave is closed, only shop pages open.

## New in 0.12.34

- **Brave saved cards show their scan results.** In Online → My saved cards (Brave), each card now shows individual likely-match links and similar-result links, including websites outside the built-in shop list. Result titles, confidence scores, scan completion, and scan issues are shown. Results remain local to AssetLoom; older card backups still load normally. Requires Cross Reference Finder 0.19.24 or newer.

## New in 0.12.33

- **Go from a saved card to the same card in Brave.** "Show in Brave" on a card in the Online tab opens Saved Assets in Brave, scrolls to that card and marks it. It needs version 0.19.24 of the extension.

## New in 0.12.32

- **Your saved Brave cards are shown in full, and their buttons work.** Each card has its picture, artist, SKU, figure, website and download status. "Mark downloaded", "Remove" and "Undo remove" change the card in Brave too, and what you change in Brave shows here at once. Missing pictures are now fetched through Brave. It needs version 0.19.23 of the extension.

## New in 0.12.31

- **Outfit ideas come with a pose.** With one person in the outfit bar, *Surprise me* also picks a pose made for that figure. It only takes poses of the whole body in which someone stands or walks alone, so nobody sits on a chair that is not there. A pose that you put in yourself stays.

## New in 0.12.30

- **Upgraded items work better in DAZ Studio.** Some towels and other clothes did not show up at all; now they do. Expressions and shapes also work on a figure that is already in your scene. Characters keep their eye color and eyebrows, and their eyes fill the lids. If you upgraded something with an older version, upgrade it once more in the *Upgrade* tab, and the better one takes its place.

## New in 0.12.29

- **Outfit ideas come in different colors.** *Surprise me* in the outfit bar now also picks a color for the clothes and hair it adds, from the colors that belong to them. The pieces of a set get the same color where they have it, also with *Try another color* on several pieces.
- **Two items with the same name can be dragged into Blender together.** Before, only one of them arrived.

## New in 0.12.28

- **Blender no longer stops while you type in the AssetLoom panel.** In a very big library each letter held Blender for a second or more. The search now starts when you pause, and runs beside Blender. The panel says "Searching..." until the list is there. The add-on in Blender updates itself (version 0.10.41).

## New in 0.12.27

- **Your saved cards from Brave are in the Online tab.** Choose "My saved cards (Brave)" to see everything you saved with Cross Reference Finder, search it, open its page, or find it in your library. It needs version 0.19.22 of the extension. New cards then come in by themselves while AssetLoom runs.
- **Characters that are only a shape also come complete when you drag them.** Drag one like Ivie into Blender or onto DAZ Studio, and its head and skin come along with its Genesis figure, as they do with the send buttons. For DAZ Studio the AssetLoom Listener has to run, because DAZ Studio itself would take only the shape. To drag the shape alone, use the page of the character, or hold Shift.

## New in 0.12.26

- **Try colors on your outfit without looking for them.** Right-click a piece in the outfit bar and choose "Try another color": AssetLoom takes one of its own colors at random and puts it in place of the one it had. Choose it again for the next one, and Ctrl+Z goes back. With several pieces selected, each gets another color. Looks that only change buttons, shine or transparency are left out, and so are those of other pieces in the same folder.

## New in 0.12.25

- **A character that is only a shape now arrives complete.** Sending "Lissa 02Body Apply" gave a figure with the body of Lissa, but not the head and not the skin, because those are files of their own. Now they go along when their names say what they are. Send the character from its own page to get only the shape, and add a skin yourself to use that one instead.
- Fixed: a skin sent to an empty scene could bring the character of another maker along. It now brings the character of its own product, or else the plain Genesis figure.

## New in 0.12.24

- **Characters that are only a shape bring their Genesis figure along.** Some characters, such as "Ivie Full Apply", are not a person of their own but a shape for a Genesis figure. Sent to an empty scene, DAZ Studio and Blender had nobody to put them on. Now the right Genesis figure is loaded first. A person who is in the scene already is used instead.

## New in 0.12.23

- **Get outfit ideas from your own library.** Put a person in the outfit bar and press "Surprise me": it adds hair, clothing, shoes and a standing pose that fit, and that have no missing files. Press again for others. What you picked yourself stays, and Ctrl+Z brings back the idea before. The buttons of the outfit bar also wrap onto a second line in a narrow window, so its text is no longer cut off.

## New in 0.12.22

- **Pick a color for the clothes in your outfit.** Double-click a piece in the outfit bar to open its page with colors, styles and poses. Click the one you like and press O to add it to the outfit.

## New in 0.12.21

- **Add a piece to an outfit you sent already, and send only that piece.** Before, the person and all clothes were loaded a second time. The outfit bar now asks whether to send only what is new, or everything for a new scene.

## New in 0.12.20

- **"Fits" above the list shows everything that fits.** "Genesis 8 Female" left out what is made for Genesis 8.1 Female, or for Genesis 8 without saying who, although she can wear it. The list and the numbers in the box now include it. "By figure" in the sidebar still shows one figure alone.

## New in 0.12.19

- **Find what fits the person in your outfit.** "Find more" in the outfit bar lists hair, clothing, shoes, accessories, poses or expressions for that person. `fits:g8f` in the search box does the same: it also finds what is made for Genesis 8.1 Female, which `figure:g8f` leaves out.

## New in 0.12.18

- **Blender keeps dressing the same person.** With several people in the Blender scene, clothing sent after a chair or another prop went on the first person, or on the chair when it has bones of its own. It now goes on the person you were dressing.

## New in 0.12.17

- **An outfit goes on the person you sent with it.** With someone in the DAZ Studio scene already, the hair and clothing could go on that person, or on nobody. The new person is now selected and dressed, also when a chair or another prop comes in between.

## New in 0.12.16

- **The outfit bar warns when an outfit is too much for your graphics card.** When all pieces together take more than three quarters of its memory, it offers to use the lighter copies you have, or to make them. It takes the best looking ones that fit.

## New in 0.12.15

- **The outfit bar says what could go wrong before you send.** It names pieces that still have missing files, and pieces that were made for another Genesis model than the person in the outfit. DAZ Studio fits those when it loads them; with one click you can make a version for the right model in the *Upgrade* tab instead.

## New in 0.12.14

- **Put a whole outfit together and send it at once.** Press **+ Outfit** beside *Send to DAZ* (or the O key) to put an item in the outfit bar under the list. Search for the next thing and add it too: a person, hair, clothing, colors. The bar shows how much graphics memory it all takes and sends everything together. **Save...** keeps the outfit under *Collections* in the sidebar; right-click it there to open it in the bar again. The bar is still there after a restart.

## New in 0.12.13

- **A lighter copy in your DAZ Studio scene keeps its small pictures.** Send a color from the page of the original, too: when the item in the scene is its lighter copy, DAZ Studio takes the color with small pictures. Before, that only worked from the page of the copy.

## New in 0.12.12

- **Colors for a lighter copy are lighter too.** Open the page of a lighter copy and send a color from there: its pictures are first made as small as those of the copy. Before, the color brought its pictures back in full size. The color itself is never changed; the small version lies with the other small pictures in `Runtime/Textures/AssetLoom/Lighter`.

## New in 0.12.11

- **AssetLoom asks before a very heavy item goes to DAZ Studio.** When its pictures take a quarter of your graphics card or more, you choose: send its lighter copy, make one, or send it as it is. *Don't ask again* switches it off, and *Offer the lighter copy of very heavy items* in the details on the right brings it back.

## New in 0.12.10

- **See which items have a lighter copy, and send it with one click.** Click an item: the details on the right say *Send its 2K copy to DAZ Studio* with the graphics memory it takes, and right-click has the same. On a lighter copy, *Show the original* goes back. In *What needs the most graphics memory?* the cards say *has a 2K copy*, so you see which heavy items are done.

## New in 0.12.9

- **Sky pictures (.hdr) count for the graphics memory.** One of 16384 x 8192 pixels, the largest kind in many DAZ sets, takes 1.5 GB in a render, and AssetLoom counted it as nothing. Scenes and environments are measured again by themselves, once.

## New in 0.12.8

- **Saved searches remember your filters.** The star beside the search box now saves the category, figure, folder, collection, sorting and every other filter together with the words. Before, only the words were kept. It also works without words, for example for a folder with a filter.
- **Change a saved search.** Right-click it in the sidebar to rename it or to change it to what the list shows now. Click it again to bring its filters back.
- **Ctrl+Z also takes back** adding to a collection, and deleting a collection or a saved search.
- **Names that are taken:** renaming a collection to a name in use failed without a word. AssetLoom now says so.

## New in 0.12.7

- **Filters in the search box do what they say.** `type:prop` lists props; before, AssetLoom did not know the word and showed everything. `author:red` lists only authors with "red" in their name; before, it also found every item with that word in its other details.
- **Leave out what a filter finds.** Put a minus before any filter: `-cat:pose`, `-in:Downloads`, `-tag:old`, `-is:fav`.
- **New filters:** `maker:meshed` (author, store or folder of the maker), `is:missing` and `is:complete` (missing files), `memory>1gb` (graphics memory in a render), `is:adult` and `-is:adult`. `size:>50mb`, with a colon, works too. The window behind the question mark beside the search box lists them all.
- **"Files: Complete" keeps to main items** when *Show: Main items* is chosen.

## New in 0.12.6

- **Lighter copies of many items at once.** Select several items, right-click and choose *Make lighter copies...*. You pick one size for all, and AssetLoom makes the copies one after the other. Items without large pictures, and items that have such a copy already, are left out, and you are told which and why. *Show them* lists the new copies. Up to 200 items at once. It goes well with *Sort by > Graphics memory*: select the first ones in the list.
- **Stop** ends it after what is finished: whole copies stay, a half one is taken away. AssetLoom looks at the free space on your drive before each copy.

## New in 0.12.5

- **Find what needs the most graphics memory.** *Tools > DAZ Studio > What needs the most graphics memory?* lists your library with the heaviest items first, and each card says how much its pictures (textures) take in a render, such as "1.5 GB". The same is under *Sort by > Graphics memory*, so it works with any search or filter. For an item that is too heavy, *Make a lighter copy...* makes one with smaller pictures.
- AssetLoom measures your clothing, hair, props, characters and scenes once, quietly in the background. On a large library that takes about half an hour, and it goes on where it was after a restart. New items are measured after each scan.

## New in 0.12.4

- **Undo works for any number of items.** With more than 50,000 items selected, a rating, a favorite or a mark could not be taken back, and a stray key (0 to 5, or F) was enough to change them all. Now Ctrl+Z always takes back the last step, also one on your whole library.
- **Changing very many items is quick.** On a library list with 290,000 items, rating a selection of 131,000 items takes under 2 seconds instead of 27, and favorites under 2 instead of 10. Removing 60,000 items from your view takes about 2 seconds instead of 17.
- **The card of a pack shows its new stars right away** when you rate it or add it to your favorites.

## New in 0.12.3

- **A right-click no longer freezes the window when very many items are selected.** With the whole list selected (Ctrl+A), AssetLoom read every selected item before it showed the menu. That took about 7 seconds in a list of 27,000 cards, and half a minute with *Show: Everything*. Now it takes one to three seconds. With more than 2,000 items selected, the menu leaves out *Upgrade* and the lists of the *Design* and *Tailor* tabs.

## New in 0.12.2

- **Products that you unpacked yourself can be installed too.** *Install downloads* only listed zip, rar and 7z files. It now also finds the folders in your downloads folder that hold DAZ content, compares them with your library and installs them like the others, with Undo. Your folder is only read and always stays. A folder is left out when the download it came from is still beside it.

## New in 0.12.1

- **See what a smaller size does before you make a lighter copy.** The window *Make a lighter copy* shows a close-up of the finest details, such as lettering, as they are now and with the size you choose. It shows none when the pictures have no fine details to lose.

## New in 0.12.0

- **What is new, in short, after many updates at once.** The window starts with the new things you can do and where to find them, then one line for each other change. *Show these updates in full* has the rest.
- **Lighter copies look at the free space of both drives:** the one with your library, and the one with the scene when that is another. Nothing is written when less than 1 GB would stay free.

## New in 0.11.99

- **Make a lighter copy of an item or a scene.** Right-click a DAZ item, or press *Make a lighter copy...* in *What does this scene use?*. AssetLoom saves a copy with smaller pictures beside the original, so that a full scene fits on your graphics card. Choose 4K, 2K or 1K and see beforehand what it saves. The original and its pictures stay as they are.

## New in 0.11.98

- **See how much graphics memory an item needs.** The details of a DAZ item now say what its pictures take in a render, such as "7 pictures, up to 4096 x 4096: 176 MB". A small JPG can take 40 times its file size there. When a scene does not fit on your graphics card, DAZ Studio renders without it, which is much slower.
- **What does this scene use?** (Tools menu) shows it for each product and for the whole scene, next to what your NVIDIA card has, and names the product that takes the most.

## New in 0.11.97

- **An install that was cut off can be finished or taken back.** When AssetLoom or the PC stops in the middle of an install, AssetLoom asks at the next start whether to finish it, take it out again or leave it. It now knows which files had come in by then, also those that replaced an older one.
- **A lost connection no longer counts as a finished download.** A picture or model from Poly Haven or ambientCG that arrived only in part was kept as if it were whole. Now the download says that the connection was lost, and nothing half done stays in your library.

## New in 0.11.96

- **One bad item no longer crashes Blender at every start.** When Blender crashes or is closed while it loads something you sent, it skips that item the next time, loads the rest, and AssetLoom says which one it was. Send it again to retry. DAZ Studio already worked this way. The Blender add-on is now 0.10.36 and updates itself.

## New in 0.11.95

- **See and cancel what still waits for DAZ Studio or Blender.** What you send while the program is closed waits for it, and loads into whatever scene is open next. The line at the bottom now shows that also after a restart of AssetLoom. Click it to see what waits and since when, and choose **Don't send** to take it back.

## New in 0.11.94

- **The library list gives unused room back.** After big scans up to a third of that file was empty. When it is worth it, AssetLoom makes the file smaller before the window opens, which takes seconds and is needed only now and then.

## New in 0.11.93

- **AssetLoom warns before your drive is full.** With less than 10 GB free on the drive that holds its list, the bottom bar says how much is left; click it for what to do. When a star, a tag or a scan could not be saved because the drive is full, it says so instead of staying silent.

## New in 0.11.92

- **A drive that is off leaves no blank cards and no false "missing files".** When a library could not be reached, the stand-in picture for an item was kept for good, and items that share files with that library were marked as missing files. Pictures now come back by themselves, and the check waits until the drive is there and says so.

## New in 0.11.91

- **A drive that drops out no longer empties your list.** When the drive with your library went off during a scan, or a folder could not be opened for a moment, AssetLoom took its items for deleted. They now stay in your list, and a note at the bottom says which folder can not be reached. A file that could not be read keeps its category too.

## New in 0.11.90

- **A damaged library list repairs itself.** A power cut or a failing drive can damage the file that holds your list, and AssetLoom would then no longer open. It now notices this at the start, keeps everything that can still be read, scans for the rest, and takes lost tags, stars and collections from the daily backup. Your asset files are never touched, and the damaged list is kept for 14 days.

## New in 0.11.89

- **New files are ready sooner.** After a scan found something new, AssetLoom needs less time to update its counts and lists.

## New in 0.11.88

- **No more pause shortly after opening AssetLoom.** In a big library the window stood still for one to two seconds about 15 seconds after the start. That check now runs in the background.

## New in 0.11.87

- **Undo a move or a new name.** Ctrl+Z (Edit > Undo) now also puts back items and folders that you moved or renamed in AssetLoom, with their pictures and marks. When something else has the old name by then, nothing is touched and AssetLoom says so.
- **Quicker with many items selected:** the right-click menu opens sooner.

## New in 0.11.86

- **Searches for a figure are faster.** "genesis 9 dress" or a choice under the figure filter no longer holds the window, and typing on after "genesis 9" is almost instant.

## New in 0.11.85

- **AssetLoom notes what it was doing when its window stands still** for more than two minutes. The next start says so, and the cause can be looked up in `logs/crash.log`.

## New in 0.11.84

- **Cloud and team sync run in the background.** The window stays usable, also when the folder is on a slow network drive. AssetLoom says so when a sync folder cannot be reached.

## New in 0.11.83

- **Copying, moving and deleting files no longer holds the window.** Also asset packs and copies to a team or cloud folder. A bar at the bottom shows how far it is, and AssetLoom does not close or restart in the middle of it.
- **Refresh folder** looks at that folder only, so it takes less time in a big library.

## New in 0.11.82

- **Rename, move and delete without waiting.** The list shows the change at once. Before, the window stood still until the whole library was read again.
- **A renamed or moved item keeps your marks**: favorite, rating, tags, notes and collections go along with it, also when you rename or move its folder.
- **Nothing is deleted for good.** Windows skips the Recycle Bin on network drives and for very big files. AssetLoom now stops there and tells you.
- **A question before you rename, move or delete a folder that DAZ Studio looks for by name**, such as "data", "Runtime" or "People".

## New in 0.11.81

- **Find duplicate files is safe for DAZ libraries.** It ticked every file that exists twice, also pictures and presets that several items need. In a DAZ library it now lists only the copies Windows makes, such as "Shirt (2)" beside the same "Shirt", and only such copies are ticked for you. The window no longer freezes while it looks or moves files.
- **Help texts name the right menus** again.

## New in 0.11.80

- **New items show up sooner.** After you add files to the library, new clothing, hair, props and pictures are in the list within seconds, while the scan still works out the products, styles and names of the rest.

## New in 0.11.79

- **Toes no longer show through shoes in Blender.** Some shoes, gloves and suits say which skin is not to be seen while they are worn. DAZ Studio hides it, and now Blender does too, with a Mask modifier on the body that you can switch off.
- **The Blender add-on** is now 0.10.35.

## New in 0.11.78

- **3D models arrive in Blender in the right size.** An OBJ made for DAZ Studio counts in centimeters, so a chair came in 90 meters high. AssetLoom now makes such a model 100 times smaller and says so.
- **Models find their pictures.** Many ask for a picture on the computer of their maker, or in a folder that was moved. AssetLoom now looks for the same name near the model, for Blender, the cards and the 3D view. The cards of all models are drawn again once.
- **A .blend file brings only its model**, without the cameras and studio lights that its maker used. Parts that lie outside of any collection come along too.
- **The Blender add-on** is now 0.10.34.

## New in 0.11.77

- **Searches for what someone does find more.** Makers write "Squat 01" or "Smile", so "squatting" found nothing and "smiling" very little. Both forms count now, for about 60 such words. "Blonde" also finds "blond", and "ankle boots" also finds booties.
- **When nothing has all your words, you see what comes close.** The empty list now says how many items there are without one of the words, and a click shows them.
- **The Blender add-on** is now 0.10.33, with the same words.

## New in 0.11.76

- **Use older items on newer models, and newer ones on older models: a new Upgrade tab.** Pick a dress, hair, a pose, a character or a skin that was made for another Genesis model, choose your model, and press *Upgrade*. You see it before and after. The new item is in a folder called *Upgraded* on your model's shelf; the one you have stays as it is.

## New in 0.11.75

- **"g9 hair" finds what "genesis 9 hair" finds.** The short names g9, g8f, g8m, g8, g8.1f and g3f now mean the figure an item is for, in any spelling. Before, "g9" only found items with those letters in their name, and "genesis 9" also listed items for other figures. What fits Genesis 8 Female includes Genesis 8.1 Female.
- **The search in Blender does the same.** The Blender add-on is now 0.10.32.

## New in 0.11.74

- **Hair, eyebrows and jewelry are found under their own category.** Many makers save them as clothing, so the Hair and Accessory categories missed them. AssetLoom now also goes by what the name says: "Selena Hair" is under Hair, "Diana Eyebrows" under Anatomy and "Creekside Hat" under Accessory. They stay under Wardrobe too.

## New in 0.11.73

- **Cards of 3D models are drawn properly.** Large models had holes and dark ones could hardly be seen. They now fill the card, are drawn whole, light enough to see and with their textures. The cards of your models are drawn again once, in the background.
- **Blender files show their own picture.** When Blender saved a small picture inside the file, its card shows that instead of a colored tile.
- **3D view: large models open faster.** A model whose file has no surface directions could take minutes; it now takes about a second. Damaged points no longer hide the whole model.

## New in 0.11.72

- **More pictures and clips show properly.** 16K textures, height maps with decimals, photos taken sideways and downloads that were cut off had a blank, black or turned card, and an empty preview. *Quick look* (Space) shows EXR and HDR pictures large and sharp instead of a small blurry one.
- **Clips next to each other all get a picture.** With several clips on screen, their cards could block each other and stay empty. A clip that starts black gets a picture from further on.

## New in 0.11.71

- **Light sets, cameras and Poser poses and materials are packs too.** Those without an item of their own are one item in the list now, like packs of poses. Poser folders with a name that says little ("Mats") also show the folder above it. Searches and categories still show every single one.

## New in 0.11.70

- **A pack of poses, tattoos or shaders is one item in the list now.** Double-click it to see everything in it, with buttons for each kind and a list of its folders. The list used to show every single pose between your clothing, hair and props. A search, the categories and the folder of a pack still show every single one. *Show: Everything* lists it all as before.

## New in 0.11.69

- **Characters without a file of their own are one item now.** Some characters are only shapes and skins for the figure in your scene, such as "Venya 01 Apply All". That shape now stands for the character: it is in the *Character* category, and a double-click shows its skins, make-up and other shapes. They no longer fill the list.

## New in 0.11.68

- **Search forgives more typing mistakes.** When nothing has all your words, it now looks at them together: "dark princess boos" finds the boots, although "boos" is a word in your library too. In 600 mistyped searches on a real library, 6 found nothing useful instead of 55.

## New in 0.11.67

- **See everything in the Design and Tailor tabs.** They show all your clothing on pages of 120, also when you search.
- **Choose what is in each list.** *Add items...* puts in anything that was left out, *Remove items...* takes items out. Nothing is deleted from your library.

## New in 0.11.66

- **Search finds names whether their words are written together or apart.** "genesis9 dress" found nothing and now finds the same as "genesis 9 dress". "heels" also finds "HighHeels", "chair" finds "DeskChair", and "gold bikini 009" finds "GoldBikini_009". The Blender add-on searches the same way.
- After this update AssetLoom writes the search words of such items again, once and in the background.

## New in 0.11.65

- **No more short freeze after the start.** About 45 seconds after opening, the window could stand still for up to 4 seconds on a big library, while AssetLoom looked which items it still had to check for missing files. It looks in the background now.
- **Only main items right away after an update.** The list showed every style and pose of the library for a few seconds until the main items were worked out again. Now it starts with what was known before.

## New in 0.11.64

- **Items that are all called the same now have their product's name in front.** "OutfitFull" is "SherryG9 OutfitFull", and the color "Aqua" of a bikini is "CuteBikini03 Aqua". AssetLoom finds such names itself: when four or more products of your library use a name, it says nothing alone. Your files are not renamed. The library is read again once after this update.

## New in 0.11.63

- **A room's page has its cameras, lights and render settings.** Double-click a room or scene and the cameras and lights that its maker added are there with their own buttons. They stay in the main list as well. The render settings that come with characters and clothing ("4K Portrait") are now only on the page of their item.
- **A search no longer fails now and then.** That could happen when AssetLoom improved its database in the background at the same moment.

## New in 0.11.62

- **Simulation settings, dForce settings, tips and scripts are on the page of their item.** Double-click a dress and the settings that its maker added ("Sim Along Timeline", "Smoothing ON") are there next to its colors, with their own buttons, and no longer between the main items.

## New in 0.11.61

- **A character's page shows its own skins, makeup, shapes and poses, also when the maker put them in another folder.** Many makers put the character itself loose in "Characters" and its parts in a folder with its name. Those parts now show on the character's page and no longer fill the main list.
- **After a stop, the log says when and how it ended.** AssetLoom notes every minute that it runs, so the next start can tell a crash, a shutdown of Windows and being ended by hand apart.

## New in 0.11.60

- **The search knows more everyday words.** "xmas" also finds Christmas items, "trainers" finds sneakers, "undies" finds panties and "pajamas" finds PJs.
- **It understands words that belong together.** "bathing suit" finds swimsuits, "cell phone" finds smartphones and "torn jeans" finds ripped jeans. The same goes for the search in the Blender add-on.

## New in 0.11.59

- **The Tailor tab lists only clothing you can reshape.** Makeup, jewelry, bags and shoes are left out until you search for them.

## New in 0.11.58

- **Change the shape and fit of clothing: a new Tailor tab.** Make long sleeves short, shorts into long pants, a long shirt end at the belly button, or a tight top loose. Drag the orange rings on the item or use the sliders.
- **Add a zipper, buttons, pockets or cords** to clothing that has none. A zipper can stand open.
- **It stays with the person.** The new item keeps its design, bones and body shapes, and is saved in a *Custom Fits* folder beside the original.

## New in 0.11.57

- **A color dragged from an item's page into Blender** goes to that item too, as it does when you send it.

## New in 0.11.56

- **A color picked on an item's page goes to that item.** Many colors only say "Cloth 2" and fit several things of a product; AssetLoom then chose one itself, such as another top of the same wardrobe. Now the item whose page is open comes first. On the page of a whole outfit, a color goes on the piece it is named after, or on all pieces with that fabric. A color for a whole set still goes on the set.

## New in 0.11.55

- **A whole outfit's page shows the colors of all its pieces.** Outfits and hair styles saved as one file often showed no colors, because each color was counted for one of the pieces only. The same goes for a thing that comes in several places, such as a towel on the head or on the floor.

## New in 0.11.54

- **The main list leaves out colors sold separately**, once the item they are for is in your library: they are on that item's page. Searching for their own name still finds them.

## New in 0.11.53

- **An item's page also shows colors sold separately for it.** Add-ons such as "Trendy for dForce Lounge Tee and Panty" lie in a folder of their own, and only their files say which item they are for. AssetLoom now reads those files once in the background after a scan, and lists the colors with the item. Skins are left out.

## New in 0.11.52

- **The search knows other words for the same thing.** "Sofa" also finds couches, "gray" finds "Grey", "purse" finds handbags, "phone" finds smartphones and "tshirt" finds "T-Shirt". A general word finds its kinds: "footwear" finds shoes and boots, "necklace" finds chokers. The line above the list says which words were added, with a link to search for only yours.
- **A word in quotes** finds exactly that word: "sofa" with quotes leaves the couches out.
- The search in Blender does the same.

## New in 0.11.51

- **Shapes for a pair find both items.** A shape for earrings ("Faidra Earrings Style 07") was left to whatever you had selected, because the left and the right earring have the same sliders. It now brings both, or changes the ones you wear.

## New in 0.11.50

- **A color for a pair goes on both sides.** Earrings, shoes, socks and gloves that come as a left and a right item: a color that says no side used to change only one of them. When just one is in your scene, that one changes and nothing is added. You can still pick one side in the window before sending.
- **Things made for either hand** (bracelets, rings, cups): AssetLoom still brings one, and now recognizes the other one when that is already in your scene.

## New in 0.11.49

- **The add-on in Blender is always kept up to date.** AssetLoom now compares its files, not only its version number. Because of that number, Blender had missed the last two changes: searching by length (`length>10s`) and colors for joined body parts.

## New in 0.11.48

- **Colors for body parts that are joined to a person work in Blender too.** The add-on now knows which part such a color is for, instead of refusing it.

## New in 0.11.47

- **Colors for body parts that are joined to a person work.** Some makers save them from the person, with the name of the part in front of the surface. AssetLoom now brings the part along and puts the color on the person.

## New in 0.11.46

- **The window before sending says what to get.** When a color or style belongs to an outfit that is not installed, it names that outfit and has a link to its product page, not only searches.
- **The missing list shows a product once**, also when its files use two spellings, such as *Victoria9* and *Victoria 9*.

## New in 0.11.45

- **The missing list names the right product.** When an add-on is installed but the outfit it is made for is not, the list now names that outfit, and presets that use the skin of a DAZ character name that character instead of the set the presets came with.
- **More direct store links**: all Genesis 8.1 characters, and more hair, outfits and sets.

## New in 0.11.44

- **Professional drawing tools in the Design tab.** Brushes that smooth a shaky hand, clean shapes when you hold still, a pen tool, mirror and circle symmetry, gradients, shadows and a worn-print look. You can draw right on the 3D item too.
- **Arrange like in a design program.** A list of all parts, groups, alignment, snapping and repeats, the usual shortcut keys (`?` lists them), and six layouts to start from.

## New in 0.11.43

- **Find animations by how long they last.** Pick the category *Animation* and a *Length* filter appears beside it. Or type it: `length>10s`, `length<1m`.

## New in 0.11.42

- **Design Studio: a new Design tab.** Draw your own design with brush, shapes, text and pictures and see it on the clothing at once. Look at the item in 3D, flat in 2D, both together, or from all four sides. Put as many designs on it as you like, on the front, back, sides and sleeves.
- **"What do I need to get?" names the right product.** When you have a texture add-on but not the outfit it is made for, the list used to name the add-on too, although you have it. Now it names the outfit.

## New in 0.11.41

- **Typing a category finds everything in it.** "animation", "red clothes" or "lights" now also find items that don't have that word in their name or folder.

## New in 0.11.40

- **Categories open at once.** Picking a category, a type, or "Recently added" no longer reads the whole library, so the window doesn't pause on a big one.

## New in 0.11.39

- **Animations are recognized by their movement.** Many are saved as an ordinary pose. AssetLoom reads such files once in the background, lists what moves under Animation too, and shows how long it is.

## New in 0.11.38

- **What the list leaves out is readable in a narrow window too.** "+ 12 in other categories" and "+ 40 styles and poses" have a line of their own, with their links.

## New in 0.11.37

- **Categories are complete right after an update.** They no longer wait for the next scan of your library.

## New in 0.11.36

- **A category shows everything that belongs in it.** Makers save the same thing in different ways: an animation as a pose or as "properties", a shape as a morph, a necklace as clothing. AssetLoom now also looks at the folder, DAZ's Smart Content and the name, and lists an item under each category that fits. "Prop" no longer brings "Properties Preset" along.
- **A filter that hides results of a search says so,** such as "12 in other categories", with a link that shows them.
- **The list of categories says what DAZ's names mean,** such as "Properties Preset: saved slider settings of an item".

## New in 0.11.35

- **Move, resize and partly remove logos and designs.** Drag a design on the 3D item, drag a corner of its frame to change its size, or turn it with the round handle. *Move or resize this logo* does the same for the maker's own logo, and *Remove parts...* erases what you don't want.

## New in 0.11.34

- **The print on tops with a dark hem comes off completely again.** In 0.11.33 the tips of the letters could stay.

## New in 0.11.33

- **Logos come off more kinds of clothing.** Worn prints go with all their splashes, prints over the whole front are found, and patterned fabric is no longer mistaken for a logo. Taking them off is also faster.
- **The listener in DAZ Studio updates itself.** *AssetLoom Listener (stay running)* used to go on with the old version until you stopped and started it. From this version on it changes to the new one by itself after an update. Two of them can no longer run at the same time.

## New in 0.11.32

- **Designs on clothing are saved where DAZ Studio finds them.** When a product had been unpacked one folder too deep, and left a second "Runtime" folder in "People", the pictures of a new design went into that one. The figure an item was made for is found in such a library too.

## New in 0.11.31

- **Take text off clothing and put your own design on it.** Right-click a shirt and choose *Remove text or add a design...*. AssetLoom finds the print and fills the place with matching fabric. Add your own picture, text, or one of ten examples, and drag it where you want it on the 3D item. It is saved as a new style on the item's page; the maker's files stay as they are.

## New in 0.11.30

- **The files DAZ Studio complained about are repaired first.** The first check of all morph files is also several times faster, and goes on where it was when the app is closed in between.

## New in 0.11.29

- **Clothing and hair made for another figure go on the person in your scene by themselves.** DAZ Studio used to open its Auto-Fit window, ask which figure the item was made for and what type of item it is, and wait. AssetLoom now reads that figure from the item's own file and fits it directly, for example a Genesis 8 top on Genesis 9. This also works for items that lie in the folder of the wrong figure. When a person has no shape to fit such an item with, it is added on its own and the message says so.
- **"Duplicate Formulas Found" is repaired.** DAZ Studio shows this when a morph file sets the same value twice, and then it ignores one of the two, so the shape is not quite right either. AssetLoom checks the morph files of your Genesis figures after the start and after every scan, adds the two values up into one, and keeps the original file. *Tools > DAZ Studio* has the switch for it, a button to check right away, and one to put the originals back.

## New in 0.11.28

- **The list shows main items, and each item has its own page.** Outfits, hair, props and characters are in the list; their colors, materials, shapes and poses are not mixed in between any more. Double-click an item to open its page with everything that belongs to it. Buttons filter by kind (materials, shapes, poses...), there is a list of its folders, and the search box searches on the page. Double-click a color there to send it. **Back** brings back the list as you left it.
- *Show: Everything* lists all presets as before. Packs of shaders, poses or make-up without an item of their own stay in the list, and materials are listed when you ask for them: with a category, a folder that has nothing else, or *Missing files*. A last button on the page, *Rest of its product*, has what is for the other pieces.
- **Hair sent without a person in the scene no longer makes DAZ Studio hang.** With only a pair of earrings in the scene, DAZ Studio tried to fit the hair to the earrings and asked a question that its own progress window blocked. The hair is now added on its own. If DAZ Studio is closed in the middle of loading something, that item is not loaded again by itself at the next start. When DAZ Studio is busy for minutes, AssetLoom says that it may be waiting for an answer.

## New in 0.11.27

- **Properties presets go to the right piece of an outfit.** Presets like "Slipping Sleeve" or the colors of one kind of earring were sometimes sent to another piece of the product. They now go to the piece whose sliders they move, also when the preset was saved with all sliders of the whole outfit.

## New in 0.11.26

- **The list of an item's styles opens faster.** What each material and preset is for is now remembered, so from the second time on a product with hundreds of styles is not read from the drive again. Presets that changed are read again. Looking up the other presets of a product no longer goes through the whole library, which also makes clicking on an item quicker.

## New in 0.11.25

- **An item lists its own shapes, not those of the other pieces.** The boots of an outfit no longer show the shapes of the skirt, and shapes that are kept in another folder of the product show up with the piece whose sliders they set. A shape that several pieces have is shown with each of them.

## New in 0.11.24

- **Shape presets find the piece they are for.** "Skirt Up" or "Style 05" only sets sliders, and does nothing when the item with those sliders is not in the scene or not selected. AssetLoom now looks up which item has them, so that the right piece of an outfit is sent along, or used when it is in the scene. Shapes for the body, such as the pressure of a strap on the skin, still go on the person.

## New in 0.11.23

- **Materials and positions for bandages, water drops and other shells find their item.** DAZ Studio calls every new shell "Geometry Shell 1", so AssetLoom could not tell them apart and left them out. It now goes by the name the maker gave the shell. After the update AssetLoom reads these items once in the background.

## New in 0.11.22

- **The pose of a hair or an object now brings it along.** A pose that sweeps a hair to one side or lays down a surfboard does nothing in DAZ Studio when that item is not in the scene. AssetLoom now sends the item with it, as it does for materials. If the item is in the scene already, that one is posed. This only happens when it is clear which item is meant; other poses, and poses for people, work as before.
- **The check after an install no longer reports twice.** When a second scan came in between, the install window could say "0 new items" after the right result.

## New in 0.11.21

- **Makers' tip cards are no longer sent as if they were items.** Some products have files like "!INFO" or "Hover Tip" between their items: only a picture or a line of text, with nothing to load. When you send one, AssetLoom now says so and shows what is written in it. When you send it together with real items, only the items go.

## New in 0.11.20

- **More materials find the item they belong to.** Some hair, clothing, blood, bandages and other shells carry their mesh inside the .duf file itself, and AssetLoom took those items for empty. It now reads them, so their materials come with the right item when you send them, and are listed with it. After the update AssetLoom reads these items once in the background.

## New in 0.11.19

- **Assets you copy in yourself, or install with DAZ's own installer, are checked right away too.** When some of them miss files, an orange line at the bottom says how many. Click it to see them, with what each one needs and where to get it. Items leave that list by themselves when their files come in.

## New in 0.11.18

- **AssetLoom checks what you just installed right away** and tells you in the install window if something is still wrong: how many of the new items miss files, which product they need, and links to see them, to find where to get it, or to fix them without a download. When all is well it says so too.

## New in 0.11.17

- **Older items that were converted from Poser are no longer marked as missing files without reason.** DAZ Studio writes down which Poser file such an item was made from, but it never loads that file.

## New in 0.11.16

- **AssetLoom is better at telling what a missing file belongs to.** An item that lies directly in a shared folder, such as `Characters` or `Poses`, no longer gets the name and store link of another product in that folder. Missing body and head morphs now name the morph pack that has them.
- **Fewer false alarms:** "Plate01 (2)" is a second copy of "Plate01" in the maker's scene. When you have the original, **Put them in place** adds what DAZ Studio asks for.
- **Remove add-ons you can't use, all at once.** **What do I need to get?** shows how many items are only extras for a product you don't have, and removes them from your view with one click. Nothing is deleted, and you can bring them back.

## New in 0.11.15

- **A cleaner look for every window.** AssetLoom has its own icon in all title bars and in the taskbar. The title bar and the menu bar are one dark surface (on Windows 11), and the menus have more room, clear groups and shorter names. The buttons on the left and at the top have simple line icons.

## New in 0.11.14

- **Install the saved downloads for all your items at once.** Next to "You have this in your saved downloads" there is now **Install them for all my items**, and **What do I need to get?** has **Install them all**. Both open the install window with every download ticked that has files your items are missing.

## New in 0.11.13

- **A saved download with one zip that can't be opened still shows what its other zips hold.** The log says which zip it was and why.

## New in 0.11.12

- **The new look into packed zips starts right away**, and not only the next day.

## New in 0.11.11

- **AssetLoom also finds missing files in a zip that is packed inside another zip or rar** in your saved downloads. While you are not using it, it unpacks the ones whose name fits a product you are missing, in its own temporary folder, notes what is in them and deletes the temporary copy. Your saved downloads are only read.

## New in 0.11.10

- **AssetLoom looks through your saved downloads by itself**, once a day while you are not using it. A missing item then names the zip on your server that has its files, with an **Install it** link, and a green line at the bottom tells you when something was found. It only reads the zips. You can switch it off in **Tools > Look in my saved downloads for missing files**.

## New in 0.11.9

- **The search for a missing file also covers Props, Environments and all other library folders** of its maker. *data*, *People* and *Runtime* still come first.

## New in 0.11.8

- **A missing file is searched in all folders of its maker.** When a file is not where the item asks for it, AssetLoom looks through everything by the same maker in *data*, *People* and *Runtime*, and also knows folder names with swapped letters. It is careful: a name that every product uses, such as "Bottoms_diff01.jpg", only counts in the item's own product, so that you never get the texture of another product.

## New in 0.11.7

- **Files are also found when the maker renamed a folder below "data".** The metal materials of *FK Artissane Jewelry* ask for "ZERO-PendantComplete", but the product brings "ZERO-PendantComplete1". AssetLoom finds the file, also with "Iray" or another figure version in the new name, or with a letter that broke while unpacking, and **Put them in place** adds the copy.

## New in 0.11.6

- **"Put them in place" fixes the whole product with one click.** It also copies what the other items of that product need, so that you don't have to click it on each of them. The question before it says how many items need the files.

## New in 0.11.5

- **Renamed texture folders are also found when a library is known by two paths**, for example once from AssetLoom and once from DAZ Studio's own settings. Before, the two paths were taken for two products.

## New in 0.11.4

- **Textures are found when the maker renamed their folder.** The red-eye materials of *AC Upside Down Tears* ask for the folder "AC Tears", but the product brings "AC Upside Down Tears for G8F_G9". AssetLoom now says that the file is on your drive and offers **Put them in place**, so that DAZ Studio finds it.

## New in 0.11.3

- **More missing products open their own store page.** Among them are Fantasy Crowns, Boyfriend Shirt Megapack, dForce Midnight Angel, DieselPunk World and Victoria 7. Before, AssetLoom could only search the stores for them.
- A UV set that a maker put into DAZ's own figure folder is listed under that maker, not as a missing Genesis figure.

## New in 0.11.2

- **The bottom of the window says when missing items can be fixed without a download.** Their files are on your drive, in a folder where DAZ Studio does not look. One click copies them to the right place, after you confirm. If you say no, the line comes back only when there are more such items.

## New in 0.11.1

- **Install downloads finds zips in folders you unpacked yourself.** It looks four folders deep now, not only one. While the rar or zip that a folder came from is still beside it, the zips deeper in that folder are not listed a second time.

## New in 0.11.0

- **Missing files show when you already have the download.** Once AssetLoom has looked through your saved downloads (Tools > *Look in my saved downloads for missing files*), the details of an item and each product in *What do I need to get?* name the zip or rar that has the missing files, with an **Install it** link.

## New in 0.10.99

- **Templates go into your Templates folder.** A zip with "Templ", "Template", "Tmpl" or "UV Maps" in its name is installed into the library's *Templates* folder, in a folder named like the zip. This also works for template folders and pictures beside a product's own files. Before, such a zip counted as not installed, and the download stayed in the downloads folder.

## New in 0.10.98

- **Find missing files in the downloads you kept.** *Tools > Look in my saved downloads for missing files* looks through the zip, rar and 7z files in a folder, for example on your server, and lists the ones that have files your library is missing. Tick them and press *Install*. Your saved downloads are only read, and stay where they are.
- The first look can take a while. AssetLoom remembers what is in each file, so later it only reads new ones.
- A download that has other zips or rars packed inside can't always be looked into. It is listed as *May hold* when its name fits a product you need.

## New in 0.10.97

- **Downloads that come in several parts are one download.** *Install downloads* lists `Coat.part1.rar` and `Coat.part2.rar` once, installs them together, and copies and clears all parts together. When a part is missing, it says which one.
- The *Blender add-on* window says when the newest add-on is installed and there is nothing to do.

## New in 0.10.96

- **Installed downloads go to your server first.** In *Install downloads* you can choose a folder, for example on a server. When a download is completely in your library, AssetLoom copies its zip or rar there, compares the copy, and only then moves the download to the Recycle Bin. If the server can't be reached, the download stays where it is and the window says why. Files on the server are never overwritten.
- DAZ animations load completely in Blender. They stopped at frame 250 before, and played too slowly in a scene with 24 frames a second. The scene's start and end are set to the animation when nothing else in it moves.

## New in 0.10.95

- **Clothing moves with an animation in Blender.** Give your character an animation, then press *Drape the Animation* in the *DAZ Character* part of the AssetLoom panel. dForce clothing swings and folds in every frame of the scene. It takes a few seconds for each frame, so set the scene's start and end first. Esc stops it.
- The result is saved in a *drape* folder beside your .blend file, or in AssetLoom's folder if you haven't saved the file yet. The X beside *Drape Clothing* removes it from the character.

## New in 0.10.94

- **Draping clothing in Blender is twice as fast**, with the same result.

## New in 0.10.93

- **Drape clothing in Blender.** dForce clothing now falls and folds in the pose your character has. Pose the character, then press *Drape Clothing* in the *DAZ Character* part of the AssetLoom panel in Blender. A skirt hangs over the knees instead of sticking out, and a sweater stays outside the top under it. It takes about 10 to 60 seconds for each piece, and Esc stops it.
- The draping is a shape key called *Draped* on the clothing: turn it down for less, or press the X beside the button to remove it. Press *Drape Clothing* again after you change the pose. For clothing without dForce, click the piece first.

## New in 0.10.92

- **The Blender add-on updates itself while Blender is open.** It keeps your search and settings, and waits while Blender renders or a tool is in use. The update to this version still needs Blender closed once; later ones don't.
- A window you left open no longer keeps a new version of AssetLoom waiting: after 15 minutes without use it is closed for the restart, unless it is working on something or you typed text in it.

## New in 0.10.91

- **Shoes with heels sit on the feet in Blender.** Put them on a character and the feet go into the foot pose that comes with the shoes. This also works for Genesis 8 heels on a Genesis 9 character. If the feet are posed already, they stay as they are.
- Heels that are modelled for a bent foot no longer bend twice when the foot pose is applied.
- More Genesis 8 poses work on Genesis 9 in Blender: "hierarchical" poses did nothing before.

## New in 0.10.90

- **Better fit for clothing of another figure in Blender.** The body no longer shows through where Genesis 9 is wider than the figure the clothing was made for, such as a man's shirt on a woman. Clothing that keeps its mesh in its own file is fitted now, too.

## New in 0.10.89

- **Genesis 8 clothing and hair fit a Genesis 9 character in Blender.** Until now they were only imported next to it. AssetLoom fits them with the same shapes DAZ Studio uses for that, which come with Genesis 9, and they follow the character's poses and body sliders. This works for Genesis, Genesis 2, 3 and 8, female and male. Shoes with heels still need their foot pose, and very tight or layered clothing can show small spots of what is under it.
- After clothing that can't be put on, the next item you send goes to your character again, not to that clothing.

## New in 0.10.88

- **Blender finds the pictures that come with DAZ Studio itself.** Many lighting presets use DAZ Studio's default HDRI, and a few materials use its textures. They are in the program's folder and not in your library, so Blender didn't find them.

## New in 0.10.87

- **DAZ Studio's sun and sky works in Blender.** Render settings with DAZ Studio's own sun and sky now light the scene in Blender with Blender's sky. The sun's height and direction come from the date, time and place in the preset. The brightness is Blender's own, so it can differ from DAZ Studio.

## New in 0.10.86

- **The log says what happens to the Blender add-on.** Up to date, updated, or waiting until Blender is closed.

## New in 0.10.85

- **The Blender add-on updates itself.** After an update of AssetLoom, the add-on in Blender gets the same version, too, as soon as Blender is closed. Blender's own settings stay as they are. You can switch it off under **Settings > Blender**.

## New in 0.10.84

- **HDRI lighting from DAZ Studio works in Blender.** Many DAZ render settings are HDRI lighting. Send one to Blender, and its picture lights the scene with the same strength, color and direction. Presets with DAZ Studio's own sun and sky, or only render quality, still can't be used there, and AssetLoom says why.
- The Blender part needs **Update Blender add-on** once.

## New in 0.10.83

- **A DAZ camera sent to Blender becomes the scene's camera.** Press 0 on the number pad to look through it. A camera that comes along with a room or a set only does that when your scene has none.
- **Clear answer for another figure's expressions and shapes.** When a Genesis 8 expression can't change a Genesis 9 character in Blender, AssetLoom says so.
- The Blender part needs **Update Blender add-on** once.

## New in 0.10.82

- **Make-up, wounds and tattoos keep the character's own skin in Blender.** These layered images are saved with a skin or a blank picture underneath, and Blender showed that one. Now only the layers go on the skin the character has, and a second one goes on top of the first. To take them off, send a skin material of the character again.
- The Blender part needs **Update Blender add-on** once.

## New in 0.10.81

- **Poses for another figure work in Blender, also for one hand, arm or leg.** A Genesis 8 pose for the whole body already fitted a Genesis 9 character, but a hand, arm or leg pose did nothing. Now both work, in both directions between Genesis 9 and Genesis 8. Genesis 3 poses, made for arms held straight out, get much closer to the right arm position too.
- The Blender part needs **Update Blender add-on** once.

## New in 0.10.80

- **Expressions and shapes bring their sliders along to Blender.** An expression, pose or shape preset only turns sliders. When the character in Blender didn't have them yet, nothing happened. AssetLoom now loads the ones it needs from your library first, also from parked morph packs, and also for clothing and hair (a longer shirt, a shorter fringe).
- **Clear answer for settings files.** Render and simulation settings of DAZ Studio sent to Blender are answered with why Blender can't use them.
- The Blender parts need **Update Blender add-on** once.

## New in 0.10.79

- **Color styles keep the fabric in Blender.** Many materials only change a part of a look, such as "Cloth 2 Color Navy". In Blender they replaced the whole material, so the fabric's pictures were gone. Now they are laid over the look the item has, as in DAZ Studio.
- **DAZ shaders work in Blender.** Select a piece of clothing or any object and send a fabric or metal, or drop it on one part.
- **Colors for a wardrobe find a piece that has the fabric.** They were linked to the first piece, also when it lacks that fabric. In Blender, a piece that is already in the scene comes first.
- The Blender parts need **Update Blender add-on** once.

## New in 0.10.78

- **Materials picked inside Blender bring their clothing or hair along too.** In the AssetLoom panel in Blender, a DAZ material now asks AssetLoom which item it is made for, and that item is put on the character first if it isn't there. With AssetLoom closed, the material still goes on clothing that is in the scene. This needs **Update Blender add-on** once.

## New in 0.10.77

- **Drag DAZ items onto the character you mean.** With several characters in the Blender scene, clothing, poses and materials now go on the one you drop them on, not on the selected or first one. A dragged material also brings its clothing or hair along, as sending it does. This needs **Update Blender add-on** once.

## New in 0.10.76

- **A material sent to Blender brings its clothing or hair along.** If the item isn't in the scene yet, it is loaded and put on the character first, as AssetLoom already does for DAZ Studio. If it is there, only its look changes. A material for clothing that isn't in the scene no longer ends up on the body. This needs **Update Blender add-on** once.

## New in 0.10.75

- **"Show all styles for this item" finds the styles of many more items.** It only looked in the item's own folder. Now it looks through the whole product, so an outfit in *Outfit Presets* shows the colors in *MATS* next to it, and Genesis 9 clothing shows the styles whose files still name the Genesis 8 version.

## New in 0.10.74

- **More materials bring their own item.** For about 1 in 20 materials AssetLoom could not tell what they belong to, so you had to pick it yourself. It now finds the hair for the FeSoul colors, the right figure for makeup and skin that names only parts such as "Head", and the men's version of a shirt or scarf for the men's materials.
- About 80 materials and props that their makers filed as "Support" are listed under their real type. AssetLoom reads your library once after this update.

## New in 0.10.73

- **Items listed under the right figure and product.** Clothing in a *Genesis 8 Female* folder was listed for Genesis 9 when its product folder is called "... for Genesis 9, 8.1 and 8". And products that were unpacked one folder too deep were called "Genesis 8 Female" instead of their own name, such as *Blair HD*. AssetLoom reads your library once after this update.

## New in 0.10.72

- **Materials go to the item for the right figure.** Many products come for Genesis 9 and Genesis 8, and their product file names the Genesis 8 item for the Genesis 9 materials too. The AssetLoom window in DAZ Studio then loaded the Genesis 8 sandals for a Genesis 9 style, and the details said *Made for* the wrong item. AssetLoom now takes the item of the same name for the figure of the material. It reads your library once after this update.

## New in 0.10.71

- **See how heavy an item is before you send it.** Click a hair, clothing, prop or scene, and *Size* on the right also says how many faces it has. From 250,000 faces on it says *heavy for Blender*: such items are a common reason why posing gets slow there. A Genesis 9 figure has about 25,000.

## New in 0.10.70

- **Smoother DAZ characters in Blender.** The *Lighter Scene* panel has a new switch, *Normal Maps Off*. Blender works out normal maps again in every frame in which a character moves, so posing and animating in Material Preview gets smoother without them. Press it again before the final render, and every connection is back as it was. Needs the new add-on: click *Update Blender add-on*.

## New in 0.10.69

- **Damaged downloads are repaired.** Many damaged downloads have one single wrong byte. When it is in a product zip inside a .rar or .7z, AssetLoom now works out which byte it is, puts it right, and checks the result against the checksum in the zip. Install such a download again, and nothing is left out.
- **Downloads that never finished are listed** in *Install downloads*, with the date, so you can start them again.

## New in 0.10.68

- **Removing a big library folder no longer stops the window.** The folder leaves the list on the left at once, and its items are taken out in the background while you go on working. No files are deleted, and your stars and tags come back when you add the folder again.

## New in 0.10.67

- **Rate, tag and favorite while a scan is running.** While a big scan saved what it found, the window could stop for 5 seconds and lose the change you had just made. The scan now saves in short steps, so your change goes through in about half a second.

## New in 0.10.66

- **Product pages for 11 more products** that missing files need, such as Outline by Lilflame, dForce Pixie Top by Sveva and the Invicta Couture Lingerie Set. *What do I need to get?* and the *Missing files* panel open them directly.

## New in 0.10.65

- **Sorting is quick right after an install.** The first sort by type, product, date or size took up to six seconds in a library of 280,000 items. These lists are now made ready in the background after a scan.

## New in 0.10.64

- **Undo with Ctrl+Z.** It takes back the last 30 changes to your items: removed from your view, taken off the missing files, ratings, favorites, tags, 18+ marks, items taken out of a collection, and since 0.11.87 also files and folders you moved or renamed. *Edit > Undo* says what comes next.

## New in 0.10.63

- **See what changed after an update.** AssetLoom updates and restarts by itself, so a blue *New: ...* link at the bottom now says what is different. Click it for the full list, or open *Help > What's new* at any time.

## New in 0.10.62

- **Remove a whole folder from your view.** Right-click a folder in the list on the left and choose *Remove this folder from my view*. Items that are added to it later stay out too. Nothing is deleted, and *Tools > Items I removed from my view* brings items back.

## New in 0.10.61

- **The search box in Blender understands the app's filters.** `figure:g9`, `tag:hero`, `cat:hair`, `coll:"Client X"`, `res:4k`, `bikini or swimsuit` and `-word` work in the AssetLoom panel too, and it says when a filter only works in the app. Update the Blender add-on (now 0.10.5).

## New in 0.10.60

- **Search for one thing or another.** `bikini or swimsuit` finds items with either word, and `black|white dress` finds black and white dresses. `tag:hero,villain` finds items with one of the tags.

## New in 0.10.59

- **See whether it arrived.** After *Send to DAZ Studio* or *Send to Blender*, the line at the bottom says when everything is in your scene, or why something is not. Click it for the details.
- **It also says when nobody is listening**, and how to start that. What you sent is kept until then. For Blender, update the add-on (now 0.10.4).

## New in 0.10.58

- **Product pages for 14 more products** that missing files need, such as G2 Corset Lingerie Set, The Alchemy Chasm, Faertara and KrashWerks Olivia. *What do I need to get?* and the *Missing files* panel open them directly.

## New in 0.10.57

- **A quicker AssetLoom panel in Blender.** The list opens four times faster in a library of 280,000 items, starts with real names instead of items called "!", and the search finds the same spellings as the app ("swimsuit" and "swim suit").
- **Categories in the Blender panel:** characters, clothing, hair, accessories, props, poses, expressions, materials and shapes.
- **Items with missing files are marked in the Blender panel**, so you see it before you import one. Update the Blender add-on (now 0.10.3) to get all this.

## New in 0.10.56

- **Send a whole outfit or collection in one go.** Select a character with its clothing, hair, props and pose (or right-click a collection and choose **Send all**), and they arrive in an order that works: in DAZ Studio the pose and skin go on the person before a prop is selected, in Blender the character is dressed before it is posed.

## New in 0.10.55

- **Clicking an item with missing files opens its details at once.** AssetLoom looked through hundreds of folders for your DAZ libraries at each click, which could take a second. It now remembers them.

## New in 0.10.54

- **New products show up much faster after an install.** AssetLoom now stores and counts only what the new items change. The product cards and the words for typing corrections are renewed afterwards, in the background.
- **Two installs right after each other** no longer risk stopping the background work halfway.

## New in 0.10.53

- **The AssetLoom panel in Blender shows what the app shows.** Items you removed from your view and "(2)" copies no longer appear there, and it follows your 18+ setting: blurred items have no picture, hidden ones are left out. Update the Blender add-on (now 0.10.2) with the *Blender add-on* button.
- **AssetLoom tells you when Blender has an older add-on:** the button in the toolbar then says **Update Blender add-on**.

## New in 0.10.52

- **Install again instead of buying again.** *What do I need to get?* now says so when the folders of a product are there with other files in them, and only some files are missing. Then the product may be installed but not complete.
- **Product pages for 16 more products**, such as Fads Summer Romper, Elegant Kitchen and CruX Rogue Raven.

## New in 0.10.51

- **Product pages in more stores.** For 19 products that many missing files need, *What do I need to get?* and the *Missing files* panel now open the product's own page at Renderosity, RenderHub or DAZ instead of a search.
- **Sharper pictures** in the online library and the DAZ compatibility window when Windows shows everything larger.
- **Less work after a restart.** AssetLoom reads all flagged items again once a day, and always when new files came in, not after every start.

## New in 0.10.50

- **Full product names in the missing list.** Some makers shorten names in their data files: "SS09" is sold as *Secret Style 09*. AssetLoom now takes the full name from the folder the item is in, shows it, and searches the stores for it.
- **Each product is listed once** in *What do I need to get?*, also when its files spell the name in two ways, such as "dForcePixieTop" and "dForce Pixie Top".

## New in 0.10.49

- **More missing files link straight to the right product.** An add-on names the outfit or hair it is made for, but not its number in the DAZ store, so AssetLoom could only offer a search. For 30 such products it now opens the product page itself, in the *Missing files* panel and in *What do I need to get?*.

## New in 0.10.48

- **From a material to its item.** Click a material and then **Show its item and all styles** in the panel on the right: the list shows the clothing item, hair or prop it belongs to, with all its other styles. For skins and make-up it shows the presets of the same folder.
- **Several selected items stay selected** when the list refreshes, for example after tagging or an install. Another search or filter still starts with nothing selected.

## New in 0.10.47

- **All styles of an item with one click.** Open a clothing item, hair or prop and click **Show all styles for this item** in the panel on the right (or right-click, *Find*). The list shows only its materials and other presets, ready to send to DAZ Studio. When a top and a skirt share a folder, each gets its own styles.
- **A new version starts sooner by itself:** after two minutes without use instead of five.

## New in 0.10.46

- **Ratings, favorites and 18+ marks show at once.** AssetLoom used to search the whole list again after each one, which took up to a second.
- **Your selection stays.** Rate several items, then favorite them or tag them, without selecting them again.

## New in 0.10.45

- **Uses less memory over a long day.** Windows such as *Install downloads*, *Products I never use* and *Settings* stayed in memory after you closed them, 5 to 10 MB each time. They are removed now, and the pictures kept in memory take half the room (about 400 MB at most).
- **Sorting by newest or by size is faster** the first time after a start or an install.

## New in 0.10.44

- **A new version also starts by itself when AssetLoom was left open in front.** It used to wait for you to go to another window. Now five minutes without mouse or keyboard are enough (with *Do this by itself when I'm not using AssetLoom* on).

## New in 0.10.43

- **Larger or smaller text.** *Settings > General > Text and button size* makes the whole app 90% to 175% as large, from the next start on. DAZ Studio and Blender keep their own size.
- **Sharper previews on screens that Windows shows larger** (125%, 150%...). The preview in the details panel and Quick Look now use every pixel the screen has.

## New in 0.10.42

- **See what a .rar or .7z holds before you unpack it.** *Install downloads* now reads its list of files (with 7-Zip or WinRAR), so it shows right away if the product is installed, partly installed or new, and how many of your missing files it has. A download with other archives inside still has to be unpacked first.
- **The "new downloads to install" link says how many of your missing files are in them**, and leaves out downloads that are in your library already.

## New in 0.10.41

- **Add a missing asset, and every item that was waiting for it is cleared at once.** After an install, a scan or files copied in by hand, AssetLoom looks for all files on the missing list within seconds. It used to read all flagged items again first, which took minutes, and skipped the check when another install came in meanwhile.
- The *Missing files* list, *What do I need to get?* and the install window show the result right away, with the number of items that are complete now.

## New in 0.10.40

- **Shorter menus.** The Tools menu had 35 entries in one list. The ones for every day are on top now, the others are in groups such as *Missing files*, *Pictures*, *DAZ Studio* and *Blender*. The right-click menu starts with sending, keeps what belongs together in groups (*Find*, *Copy*, *File*, *Share*), and has Delete at the end, away from the rest.
- Fixed: short stops of about a second after a scan in 0.10.39.

## New in 0.10.39

- **Fixed: AssetLoom could close by itself** while it checked items for missing files in the background.

## New in 0.10.38

- **The Products view opens at once.** In a library of 280,000 items the first look took about ten seconds, again after every install and after every removed item. The product cards are now made in the background when a scan ends.

## New in 0.10.37

- Fixed: sending a pose, expression or shape preset to a character in Blender set all its other body and face sliders back to zero. The character keeps its shape now. **Update the Blender add-on (now 0.10.1)** with the Blender add-on button.
- **Expressions have their own place.** DAZ gives a facial expression the same file type as a pose, so AssetLoom listed them under Poses. Pose files in an "Expressions" folder are now under Expression. Your library is updated the first time you open it, without a scan.
- **Find items that look like this.** Right-click one item, and AssetLoom compares its picture with others of the same kind: the shape, where the colours are, shared words in the name, and where DAZ files the item ("Props/Weapons/Blades"). For shaders and materials the colour counts more. The best matches come first, at most a few per product, and the item's own product is left out because you see that already. Add words to narrow it down, such as `like:"red dress" figure:g9`. It works on your PC, without AI or internet, and never changes your files.
- **See how much disk space unused products take.** *Products I never use* has an "On disk" column now: library files, meshes, morphs and textures together. Click it to put the biggest on top, or select products to see their total. Every DAZ library in AssetLoom is measured, whichever way you added it. Folders that other products use too are left out where AssetLoom can tell. The first time takes a minute or two for a large library, after that it is there at once. Nothing is removed.

## New in 0.10.36

- **Text in the details panel can be selected and copied:** the title, maker, folder, product, and the missing files. Drag over it and press Ctrl+C, or right-click for **Copy all of this text**. Links still open with a click. Copied folders are clean and can be pasted in File Explorer.
- **Clearer note when only a few files are missing.** An item with 67 of its 68 files no longer says that its whole texture folder is missing. It says which other folder the missing file comes from.

## New in 0.10.35

- **See what an install fixed.** When files come in that other items were missing, a green line at the bottom says how many items are complete now. Click it to see them.
- **DAZ files with stray spaces after their packed part are read.** DAZ Studio accepts them, but AssetLoom could not read them and tried again after every scan.

## New in 0.10.34

- **Square .exr textures are listed as images, not HDRIs.** Room and window textures for shaders were offered as scene lighting. A real 360° picture is about twice as wide as it is high, or has "hdri" or "360" in its name. AssetLoom reads the library once after the update to sort this out.
- **All .exr textures get their picture**, also the loose ones that 0.10.33 passed over.

## New in 0.10.33

- **EXR files have pictures.** HDRIs and textures saved as .exr showed a grey stand-in, because AssetLoom had no reader for them. The first start installs one (OpenEXR) and makes the pictures in the background. Tiling and `color:` work for them too.
- **An update without internet still starts.** When something new can't be installed, AssetLoom starts without it and tries again next time.
- **Deleted items no longer count** in the number of items with missing files.

## New in 0.10.32

- **Related assets keep the adult blur.** Their small pictures were shown sharp even with **All, blur adult content**. They now also load in the background, so an item with many related ones opens without a wait.
- **The log tells what was deleted.** Files and folders that AssetLoom moved to the Recycle Bin are written down.

## New in 0.10.31

- **What do I need to get? shows every product.** The list stopped at 200 without saying so. It now has them all, a search box, and says how much the first 25 would solve. Click the number of items to see them in the library, with a way back to the list.

## New in 0.10.30

- **Opening an item with missing files is quick.** For each such click AssetLoom searched for your DAZ libraries again, by going through all items and hundreds of folders: about 2 seconds in a library of 284,000 items.

## New in 0.10.29

- **Missing files searches the asset's whole main folder**, every subfolder at any depth, for a file that is not where DAZ Studio looks, and offers **Put them in place**. The small picture next to a preset is its preview and never counts as the texture.
- **Empty label files stay out of the library.** Some makers add an empty "!!Info.duf" to show a note in a folder. DAZ Studio can't use it, so it is no longer shown as a material. AssetLoom reads the library once after the update to do this.

## New in 0.10.28

- **Clicking an item of a small product is quick.** "Related assets" read the whole library for each such click, up to 4 seconds with 284,000 items. It now takes a few thousandths of a second.

## New in 0.10.27

- **The missing-files check gets along with a scan.** Results that came in while a scan was saving its items were lost with "database is locked", and the window stood still for 5 seconds each time. They now wait for the scan.

## New in 0.10.26

- **"01" is now "Hx Shorts 3 G8 01".** Items whose file name is only a number, a colour or a word like "Style", "Pose" or "Bikini" show the name of the product folder they are in, and are found by it: "Bikini" and "Top" in "Hx Micro Bikini" are "Hx Micro Bikini" and "Hx Micro Bikini Top". The files keep their names, and Rename shows the file's own name. AssetLoom reads the library once after the update to do this.
- **Fewer false alarms in Missing files.** Some makers rename a product's data folder and forget the materials, which then ask for a file under the old name. When the item is installed next to them, by the same maker and with the same surfaces, nothing is missing. Sending such a material to DAZ Studio now also brings its item along.
- **Files in another folder are found.** Missing files looks around the item, and in Runtime or data when the maker saved a path one folder too deep, and offers **Put them in place**.
- **Refreshing the list is faster** while an item is open: its pictures and files are not read again.

## New in 0.10.25

- **Remove items from your view.** Right-click one or many items or products and choose **Remove from my view**: they no longer show up in searches, filters, product cards, related items, missing files or the AssetLoom window in DAZ Studio. The files stay on your drive. **Tools > Items I removed from my view** lists them and brings them back.
- **Installed it and it is still listed as missing?** The Missing files panel offers the same, or **Keep it, but take it off my missing files**. Both also work for a whole product in **Tools > What do I need to get?** and stay after new checks, restarts and updates.
- **Lists stay in memory** (64 MB instead of 2 MB), so a refresh after a check or a scan does not have to wait for the drive.
- **The Online page remembers your search** after a restart or an update: the website, the type and the words.

## New in 0.10.24

- **`.blend` files open in a Blender that can read them.** With an older Blender in Settings, 3D previews, rendered thumbnails and the texture repair failed on files saved in a newer one. AssetLoom now looks at the version that saved the file and uses another installed Blender when needed.
- **Settings > Blender** offers the newest Blender on the PC with one click when an older one is set.

## New in 0.10.23

- **Lists fill faster with the 18+ blur on.** AssetLoom read every item of the library to find the ones to blur, up to two seconds each time in a large library. That now takes a hundredth of a second.

## New in 0.10.22

- **Missing files explains itself better.** When you have a preset but not the texture of the same name it uses, AssetLoom says so. When a whole texture folder is missing, it points out that many makers give the textures as a second download of the same product.
- Wolfie's "Touchable" textures are named after their product ("Touchable Lynna", not "WindField") and link to its page.
- **A file whose name differs only in spaces, hyphens or underscores is found.** DAZ Studio only takes the exact name, so AssetLoom offers to add a copy with that name.

## New in 0.10.21

- **New products show up about twice as fast after an install** in a large library, and the window stays smoother while AssetLoom reads it. In a library of 283,000 items, working through it went from 18 to 7 seconds, with the same result for every item.
- **Show what was added** now shows the new items whatever filter was on, says so while they are still being read, leaves your search box alone, and has a link back to what you were looking at.

## New in 0.10.20

- **Installing copies over files of the same asset.** When a download holds a file you already have under the same name in the same folder, and that folder belongs to this asset, the download's file is taken. The old one is kept, so Undo brings it back. AssetLoom still leaves a file alone when another product put it there or shares the folder; tick *Also copy over* for those.
- A good file is never swapped for a broken one, and an empty or broken file of yours is always repaired.

## New in 0.10.19

- **A few broken files no longer cost you the product.** When a download is damaged, AssetLoom installs everything in it that is fine, names the files that are broken, and keeps the download. Install a good copy later and only the missing files are added.
- **Readable results.** *Install downloads* explains each download that needs attention on its own: what happened, which files, and what to do.
- Preview pictures and folder icons that several products share no longer count as "different", so those downloads are cleared away too.
- **Quick checks of a large library are many times faster** and leave the window free. An install is followed by one check instead of two.

## New in 0.10.18

- **AssetLoom comes back the way you left it**, after closing it, a restart or an update: search, filters, sorting, the folder you were in and the ones you opened, the item you were looking at, the place in the list, and the window's size and layout. It is saved every few seconds, so even a crash loses next to nothing.
- **Installing a download no longer changes what you are looking at.** There is no "added:1h" in the search box any more; *Show what was added* in the install window lists the new items when you want them. The list also stays in place when a scan finds something new.
- Texture templates, guides and manuals packed with a product no longer keep its download in your folder.
- **Settings can't get lost.** They are saved while the app runs, a damaged settings file is replaced by the last good copy, and a virus scanner that has the file open for a moment no longer stops saving.
- Opening a window for the first time between an update and the restart no longer fails.

## New in 0.10.17

- **Downloads inside downloads.** A bundle with several product zips, zips packed in zips, and .rar or .7z inside them: AssetLoom looks up to five deep and installs every product it finds. When one inside is damaged, the others are still installed, its line names that one with the reason, and the download stays in your folder.
- **"Not sold any more?"** next to a missing product. It looks for the download on your drive, links to your DAZ Product Library (products you own usually stay there), to other shops of the same maker, and to similar items in your library and in the stores. Tick that a product is no longer sold, and your lists show this in place of a dead store link.

## New in 0.10.16

- **One downloads folder.** *Install downloads* opens with the folder you save your downloads to and lists what is in it. Click its name to open it, or choose another with *Change* (also in Settings > General). New .rar and .7z downloads are announced too.
- **Every download has its own line.** Waiting, unpacking, installing with a percentage, installed, or failed with the reason and what to do. One that failed does not stop the others and can be tried again.
- **The folder tidies itself.** When every file of a download has been checked in your library, the download moves to the Recycle Bin. One that failed or is only partly installed stays. You can switch this off in the window. *Clear out* does the same for downloads you installed earlier.
- A bundle is no longer listed under the name of one of its products, and .rar downloads no longer fill the log with errors.

## New in 0.10.15

- **Bought characters look like themselves in Blender.** Most characters are one dial that turns a head shape, a body shape and the size. A direct import could not follow that, so they arrived with the plain figure's face and body. AssetLoom works the shape out from the character's files now, joints and height included. Shapes in parked morph packs count too.
- **Genesis 9 characters bring their eyes, mouth, lashes, tears and brows.** DAZ Studio adds those with a script, which Blender can't run. AssetLoom reads the same list and puts them on, with the character's own materials.
- The hourly check for a backup of your tags no longer stops the window for a few seconds in a big library.
- Both are in the Blender add-on: update it with **Blender add-on** in AssetLoom. For a posed or dressed character, or the finest HD details, sending the scene from DAZ Studio is still the way.

## New in 0.10.14

- **Faster start, and no short freezes after a scan.** A scan that found nothing new still made AssetLoom throw away its saved counts and sort orders, and work them out again in the window: seconds in a big library. They are kept now until something really changes.

## New in 0.10.13

- **Characters sent to Blender bend properly right away.** Their joint corrections load by themselves now. That takes under a second and does not slow posing. Switch it off in the add-on's preferences in Blender. Face sliders stay a button: they make a character slower to pose.

## New in 0.10.12

- **Face sliders and joint corrections for DAZ characters in Blender.** A character arrives in Blender without its expressions, and its elbows and knees lose their shape in strong poses. The AssetLoom sidebar in Blender has two buttons for that now, under *DAZ Character*: **Load Face Sliders** and **Load Joint Corrections**. They use Diffeomorphic and DAZ's own morph files from your library, also the ones that are parked for a faster DAZ Studio; those stay parked. Update the add-on with **Blender add-on** in AssetLoom to get them.

## New in 0.10.11

- **No scan after every update.** A new version writes its DAZ scripts again, and AssetLoom took that for a change in your library and scanned it. It leaves its own folder out now, so real changes are not held back by that scan either.
- The window opens sooner on the first start of the day: what the sidebar needs is read from the drive while the program is still loading.

## New in 0.10.10

- **Lighter DAZ characters in Blender.** The AssetLoom sidebar in Blender has a new section, *Lighter Scene*. **1K** or **2K** swaps big textures for small copies while you work, and **Original** brings the full ones back for the final render. Your own files are never changed. **Low Subdivision** turns off smoothing in the viewport only. The section also lists the pieces with the most faces, often hair and brows, with a button to switch each one off in the viewport. Update the add-on with **Blender add-on** in AssetLoom to get it.

## New in 0.10.9

- **Restart button for updates.** When a newer version is put in AssetLoom's folder while it runs, a bar at the top says so, with **Restart now**. You no longer have to close it and start `run.bat` yourself. It can also restart by itself after five minutes without use: tick the box in that bar. It never does so during a scan, a render or a send to DAZ Studio or Blender.

## New in 0.10.8

- Files missing from DAZ's own characters link straight to the character's product page, for about 180 Genesis 8 and 9 characters and morph sets. Every address comes from DAZ's own lists; other products keep the store search.

## New in 0.10.7

- **The Blender add-on has an Install button.** Click **Blender add-on**, then **Install** (or **Update**). AssetLoom lets Blender itself install and switch on the add-on, and checks that the new version is really there. Close Blender first; the window tells you when it is still open. Dragging the zip still works.

## New in 0.10.6

- Missing files name the right product more often. Textures of DAZ's characters say *Victoria 8.1* or *Michael 9* instead of "Characters". Morphs that a product puts in a figure's folder name that product and its maker, not the figure. Files in a folder one level too deep are recognised too.

## New in 0.10.5

- *What do I need to get?* no longer lists products because of checks made by older versions. Those took a pose's old file name for a missing file, so pose sets you already have were listed. Such items are checked again first, and the window says how many are still waiting.
- Store searches turn a folder's name into words: `HighLegOnePieceSwimsuit` is looked up as *High Leg One Piece Swimsuit*, `dforce-SoleMioG8F` as *dforce Sole Mio*. A shop page rarely has the exact folder name on it.

## New in 0.10.4

- Fixed: the first *Recently added* sort froze the window for up to 18 seconds in a big library. It takes about 1.5 seconds now.
- The words for spelling correction are collected during a scan, so the first mistyped search doesn't wait for them.
- *Products I never use* follows your adult content filter.

## New in 0.10.3: scans read less

- DAZ's product files (`Runtime/Support/*.dsx`) are remembered between scans. Only new and changed ones are read again. A big library has thousands of them, hundreds of MB.

## New in 0.10.2: changes show up sooner

- **Quick look instead of a full scan.** When files in a library change, or after *Install downloads*, AssetLoom opens only the folders that changed and takes the rest from its last scan. The result is the same as that of a full scan. When only support files changed, it stops there. The first scan after this update is still a full one, and *Rescan all* (F5) always is.
- Working out products from folder names during a scan is about 4 times faster.
- The log says how much of a scan was reading.

## New in 0.10.1: dress the character in Blender, and a faster library

- **Send clothing or hair to Blender and the character wears it.** With a DAZ character in the Blender scene, *Send to Blender* puts a clothing item on it: it follows the poses and the body sliders the character has in Blender. Select a character first when the scene has more than one. Clothing made for another figure is imported next to it, and AssetLoom says so. A body shape that was made in DAZ Studio, without a slider in Blender, is worked out from the figure's own file, and the clothing is fitted to it. For merged geografts and HD bodies that isn't possible: dress the character in DAZ Studio for those.
- **Poses, expressions, shapes and materials** go on the character in the scene with *Send to Blender* too.
- Fixed: a material for one part, such as the lips, took the materials of all other parts away. It also goes on the right mesh now when clothing and body have a surface with the same name.
- Tested with the real Diffeomorphic 5.3 in Blender 5.3, on a small test figure. **Reinstall the Blender add-on (now 0.6.0).**
- Measured on a copy of a library with 283,000 items: the window opens in 0.7 s instead of 3.1 s, the sidebar is rebuilt in 0.15 s instead of 1.2 s, and sorting by last used, the "Files" filter and short searches take 0.3 to 0.6 s instead of 2 to 2.5 s. The Products view opens at once after its first use, until a scan changes something.
- A scan no longer closes the folders you opened in the sidebar.

## New in 0.10.0: use what you already own

- **Products I never use** (Tools menu). Lists every product that is in none of your saved scenes and that you never sent, rated, favorited or put in a collection. Put the ones worth another look in a "Try these" collection. Nothing is removed. Add the folders where you save your scenes for a useful answer.
- **In scenes**: the panel on the right shows which saved scenes use the selected item.
- **Notes.** Write a note on any item. The search finds words in it, `note:word` searches notes only and `has:note` lists every item with one. Notes are in the daily backup.
- **Surprise me** sort order, and `is:unused` or `used:30d` in search.
- **Export a catalog for my phone**: a page with a picture of every product you own, with search and filters. It works without internet, so you can check it while shopping. Copy the whole folder to the phone.
- **New zips in Downloads**: AssetLoom can say in the status bar when a DAZ product was downloaded but not installed yet. Switch it on or off in the menu.
- **Your library in Blender's own Asset Browser** (Tools menu, or right-click items). A hidden Blender turns materials, models and HDRIs into Blender assets with pictures, tags and catalogs such as Materials/Wood. Drag them into any scene, also when AssetLoom is closed. Run it again after adding things: only new and changed items are done. Reinstall the Blender add-on (now 0.5.0) and the AssetLoom library shows up in Blender by itself.
- Fixed: one damaged .duf file stopped the scan of the whole library.

## New in 0.9.0: from download to scene, faster

- **Install downloads** (File menu, Ctrl+I, or drop them on the window). AssetLoom finds the part of a download that belongs in your DAZ library, however the store packed it, and unpacks it there. Point it at your Downloads folder and it lists every download with what is installed already, partly, or not at all. Textures and models go to your AssetLoom downloads folder. A file of the same asset that you already have is copied over; one that belongs to another product is kept unless you tick *Also copy over*. **Undo** takes a product out again (files go to the Recycle Bin) and puts replaced files back. It also has everything the 0.8.23 window did: .rar and .7z files (with 7-Zip, WinRAR, or the tar that comes with Windows), and how many of your **missing files** a download holds. Loose DAZ scripts go to the library's Scripts folder, and Blender add-ons are recognized instead of installed.
- **What does this scene use?** (Tools menu, or right-click a DAZ item > Find > What does it use?). Lists every product in one or more saved scenes, the library items behind them and what is missing, with store searches. Turn the list into a collection, or copy it for the credits of a render.
- **Do I already own this?** (Tools menu, Ctrl+Shift+O). Paste product names, store links or a whole wishlist, and see what is in your library, also when you only have it for another figure. Links are not opened. It knows what is installed, not what you bought and never installed.
- **Search forgives spelling.** "scifi", "sci-fi" and "sci fi" find the same items, so do "swimsuit" and "swim suit", "boots" and "boot". When nothing matches because of a typing mistake, the closest words are searched and the line above the grid says so.
- **Daily backup** of favorites, ratings, tags, collections and saved searches (File > Backups). The last 14 are kept, and they also fit when a library moved to another drive.
- **Recently added** sort order and `added:7d` in search: what is new in the library, whatever date the files have.
- Fixed: Ctrl+L did nothing, because "Show in list" and the Online page both used it. Online is now Ctrl+Shift+L.

## New in 0.8.22: missing files, with the right link

- **Far fewer false alarms.** Many DAZ files carry the name they had on their maker's computer. That old name was read as a needed file, so complete items (mostly poses) were flagged. Pictures that point to a folder on the maker's own computer are noted, not counted. Flagged items are checked again once after the update.
- **Files you already have, in the wrong folder.** A product unpacked one folder too deep (`<library>/Props/Runtime/...`) is found, and **Put them in place** copies its files to where DAZ Studio looks. Nothing is moved, replaced or deleted, and *Tools > Undo the last install* takes the copies back.
- **The product's own page.** When an item's DAZ product data says which product it is made for, or which one it came with, AssetLoom names that product and links to its page and file list. Without a product number it searches the store for the exact name. Items without product data still get the store searches by folder name.
- *Tools > What do I need to get?* lists the same, most needed first, with **Copy list**.
- The background check no longer reads the same 100,000+ items again after every start.
- Settings: part of the settings can no longer replace the whole file, and a copy of the last day's settings is kept (`settings.json.bak`).

## New in 0.8.21: render a picture again in DAZ Studio (up to 4K)

- Right-click DAZ items > Fix picture > **Render it again in DAZ Studio** > 4K, 2K or 1K. AssetLoom starts its own DAZ Studio in the background (an open DAZ Studio is not disturbed), loads the item and renders a new, sharp picture with Iray. The detail is real, not made up by an AI.
- A material or style preset brings the item it belongs to. Clothing, shoes and hair are fitted to their figure, which is then hidden, so the picture shows the item itself. A character or skin gets a portrait.
- Your files are never changed; Restore original picture brings the old one back. About 4 minutes per item at 4K, 1 minute at 1K. Poses, morphs and similar items can't be rendered. An item whose own files are missing renders empty or without its textures, and is marked as failed when nothing was drawn.

## New in 0.8.20

- **New looks show at once in DAZ Studio 6.** A material was applied on the first click, but DAZ Studio kept drawing the
  old one until you moved the view. AssetLoom now makes it redraw after every send, and your view stays where it was.
  If you look through a camera from your scene and are not on frame 0, move the view yourself: AssetLoom leaves that
  camera alone so it does not add a key to its animation.

## New in 0.8.19

- **One click changes the clothing, every time.** When the same piece was added to a figure more than once, a style
  went to the older copy and the one you see stayed as it was. Now every visible copy on that figure gets the style.
- **Send without the window.** Tick "Don't show this window again" and materials go to DAZ Studio straight away. "Show
  what goes to DAZ before sending" in the right panel switches it back on. The window still opens when an item is not
  installed or not recognised.
- Clothing sent while something the figure wears is selected is fitted to the figure, not to that piece.
- What you had selected in DAZ Studio stays selected after a style is applied.
- Items whose picture is newer than their file are no longer read again after every scan.

## New in 0.8.18

- **Styles for clothing that is already on the figure.** With the person selected in DAZ Studio, a style now goes
  on the piece they wear that has its surfaces, instead of being applied to the person, where nothing happens.
- **The right version of an outfit.** Some outfits ship for Genesis 8 and 9 with the same style files. A style in the
  Genesis 9 folder now goes on the Genesis 9 piece, not the Genesis 8 one it was first saved from.
- **It says so when nothing changed.** AssetLoom compares the surfaces before and after, so the DAZ log and status
  line no longer read "Applied" when the item looks the same.
- **Old Listener check.** If DAZ Studio is still running the Listener from before an update, AssetLoom tells you to
  restart it and does not send.

- **Smoother first start after the update.** Reading which item each file loads now happens in a separate process, so
  very large files no longer make the window stand still. If the app ever stops by itself, the log says so.

## New in 0.8.17

- **A material or style brings its item to DAZ Studio.** When you send a colour, texture or style, AssetLoom works out which item it was made for and sends that item with it. The item is loaded first, fitted to your figure, and the styles go on it. If the item is already in your scene it is not loaded again.
- **You see everything first.** A window lists the base item, the styles you selected and why that item was picked. Untick what you don't want, or choose another version of the item.
- **Several colours for one item**: each gets its own copy of the item, so none replaces another. Copies after the first are hidden in DAZ Studio's Scene pane. Small settings such as an opacity go on every copy. You can switch this off in the window.
- **Not installed?** The style is held back, and the window names the product you need with store links.
- **Not sure?** When the files do not say which item a style is for, you can choose it. Otherwise it is only applied to an item in the scene that it names or that you selected.
- The match comes from the files themselves (UV map, item name, product file, surfaces), so texture add-ons from another vendor find their item too. For that, AssetLoom reads your loadable DAZ items once in the background after this update.
- The AssetLoom Browser inside DAZ Studio also loads the item, for styles whose product file says what they were made for.
- **After updating, run the AssetLoom Listener script in DAZ Studio again.** An older listener that is still running loads the item but not its styles.

## New in 0.8.16
- **Missing files are checked automatically.** The whole library is checked in the background, starting shortly after the app opens and again after each scan, so new items are covered too. Progress shows at the bottom right; what is done is saved as it goes, so closing the app loses nothing. Use the filter **Files: Missing files** or Tools > "What do I need to get?" to look through the results. Tools > "Check for missing files automatically" turns it off.

## New in 0.8.15
- Morph packs: journal entries now name products the way Smart Morph Loader (Studio Edition) does, and the "Open Smart Morph Loader" button finds the manager from its launcher script in the library.

## New in 0.8.14
- **Morph packs** (Tools > DAZ Studio > Morph packs): park the morph packs you are not using so figures load faster in DAZ Studio, and restore them any time. Parked packs are moved to a vault folder beside the library, never deleted. The vault has the same layout and journal as Smart Morph Loader (`SmartMorphLoader_Disabled`), so both tools see the same parked packs.
- AssetLoom knows what is parked: an item that needs a parked pack says so in its details (with "Restore it now") instead of being flagged as missing files.
- **Send to DAZ** checks first: if the item needs a parked pack it asks to restore it (or restores without asking, your choice), then sends.

## New in 0.8.13

- **DAZ Studio 6: new script "AssetLoom Listener (stay running)".** In DAZ Studio 6 the normal Listener stops watching when its script ends, so Send to DAZ only loaded when the Listener was run again. The new script keeps running in the background (DAZ Studio stays usable) and loads what you send right away. Run it again to stop it.
- The normal Listener now writes a line to the log when its timer is still alive a few seconds later, and the Self-Test reports what DAZ Studio's render settings contain, to finish HDRI support for DAZ Studio 6. A surface that isn't Iray Uber yet no longer counts as a failed check.

## New in 0.8.12

- DAZ Studio 6: the scripts run there (first Self-Test from DAZ Studio 6.25). Fixed the Self-Test's false "Library list" failure, and the Iray environment lookup used for HDRIs now tries every place the setting can be and reports what it tried.

## New in 0.8.11

- When several DAZ Studio versions are installed, AssetLoom now picks the newest one (DAZ Studio 6 before 4.x) wherever it needs DAZ Studio's folder. Set a different one under Settings > DAZ Studio if you want.

## New in 0.8.10

- Missing files: DAZ's own products are named correctly. Their files sit one folder deeper (`data/DAZ 3D/Genesis 8/Victoria 8_1 Eyebrows/...`), so the missing product now reads "Victoria 8.1 Eyebrows by Daz 3D" instead of "Genesis 8", and the store links search for that.

## New in 0.8.9

- Missing files: a `/resources/...` file (for example `resources/grunge_d.jpg`) comes with DAZ Studio itself and is named even by a vendor's own presets. It no longer counts as missing: the item shows as complete with a short note, and loses its red **!**. Items flagged by an earlier version are looked at again shortly after the app starts.

## New in 0.8.8

- Typing in the search box: after the first letter the app waits a little longer before searching, so a two-letter search no longer stalls on the one-letter result (which matches most of a big library and took about 3 seconds to list).

## New in 0.8.7

- Missing files: AssetLoom now also looks in DAZ Studio's own program folder, which holds the files that come with DAZ Studio itself (paths starting with `/resources/`). A missing `resources` file is explained as a DAZ Studio file instead of a product file.

## New in 0.8.6

- Missing files: a file that is not in a product folder (for example `resources/grunge_d.jpg`) is no longer named as a product called "resources", and its store links no longer search for that word. AssetLoom now says it can't tell the product from the path, and offers the product the item's other files belong to as the likely source.
- A flagged item is looked at again when you click it, and all flagged items are looked at again after each library scan, so the red **!** goes away once the product is installed.

## New in 0.8.5

- **Missing files.** A DAZ item often needs files from another product (a texture add-on needs the base clothing, for example). AssetLoom now reads which files an item needs and looks for them in your DAZ libraries:
  - Select an item: the details panel shows **Missing files** right under the send buttons, with the product and vendor the missing files belong to (for example "Club Wear by AF") and the files themselves. **Copy list** copies it, **Check again** looks once more after you install something.
  - Cards with missing files get a red **!** in the corner, and the **Files** filter shows only those, or only complete items.
  - **Tools > Missing files** checks the current list or the whole library in the background (about 30 items a second on a hard drive; it remembers what it checked, so it can be stopped and continued). **Tools > What do I need to get?** lists every missing product, most needed first.
- **Where to get it.** Beside each missing product are search links for stores: the DAZ 3D store and product index, Renderosity, RenderHub, CGTrader and others. **Settings > Where to get it** lets you add your own sites (a site name such as `renderosity.com`, or a search address with `{query}` where the product name goes), remove sites and change their order.

## New in 0.8.4

- When the list takes long to refresh, the log (Help > Open log) now says which view it was: sort order, filters, product view, and whether a search was used (not the words typed). This is to track down the remaining slow spots.

## New in 0.8.3

- **Show in list** (details panel, Ctrl+L): scrolls the list back to the selected item's card and puts it in the middle, however far you scrolled away.
- **Back** (details panel, Alt+Left): goes back to the item you looked at before, and to its place in the list. It remembers the last 50 items, also after jumping through Related assets.

## New in 0.8.2

- "All, blur adult content" now also blurs product cards (when at least half of the product's items are adult) and the large preview on the right. A **Show picture** button under the preview shows that one item unblurred.

## New in 0.8.1: Fix pictures keeps the design

- Fixed: on very small pictures the AI could change the design (a fabric pattern was smoothed away). Fixed pictures are now enlarged at most 4 times and then corrected until shrinking them gives the original picture back, so patterns, colours, shapes and proportions stay as they were.

## New in 0.8.0: fix blurry and badly cut pictures

- Select one or many items, right-click > **Fix pictures** (Ctrl+Shift+F). Each one goes on a list and is fixed in the background, one after the other.
- It uses a bigger picture the item already has, cuts empty borders away, and otherwise has **AI Motion Studio** (its Image Studio, through your own ComfyUI) sharpen and enlarge the picture, up to 1024 pixels. Blender doesn't need to be open. The AI only sharpens: it doesn't repaint or add anything.
- Models and materials without any picture are rendered in Blender. Clips get their black bars cut and small ones are enlarged (needs ffmpeg).
- Or pick **Use the product cover instead** or **Choose a better picture...**
- **Your library files are never changed.** Fixed pictures are kept in `~/.assetloom/fixed`; **Restore original picture** brings the old one back.
- The sidebar shows **Flagged for picture fix** and **Fixed pictures**. Tools menu: fix all flagged now, stop, and whether fixing starts by itself.
- Blender is also found when it is installed in an unusual folder or drive.

## New in 0.7.12

- Details panel: the wheel scrolls the Related assets or Files list only while the mouse is on that list's scrollbar or the strip right beside it. Over the rest of the list the wheel keeps scrolling the panel, so scrolling down no longer stops when the mouse reaches the box.

## New in 0.7.11

- A line under the card grid says which cards are on screen and how many the current view holds, for example "Showing 25 – 36 of 35,056 items". It follows scrolling, searches and filters.

## New in 0.7.10

- In the details panel, the wheel over the Related assets or Files list scrolls only that list. The panel no longer moves along when the list reaches its end; with the mouse outside the lists the wheel scrolls the panel.

## New in 0.7.9

- The mouse wheel moves the grid half a row of cards per step instead of three rows, and scrolling is smooth (by pixel).
- **Settings > General > Mouse wheel scrolls** sets your own speed, from 0.1 to 5 rows of cards per wheel step.

## New in 0.7.8

- Fixed: after a jump with the scrollbar, cards could stay blank while the hover picture showed. The app lost track of which rows were on screen (the corners of the grid are empty since the tiles are centred), and skipped their pictures. Cards now load wherever you scroll.
- A picture that could not be made at first (drive busy) is tried again twice.
- Adult filter: private body parts count as adult too (breasts, nipples, butt, DAZ "Anatomy" folders).
- New filter entry **All, blur adult content**: everything stays in the list, adult cards are blurred and their hover picture is left out. Product cards are not blurred yet.
- The library is read once more after this update to apply the new word list.

## New in 0.7.7

- Fixed: choosing an entry in the new adult content filter gave an error in 0.7.6.
- A copy of a library on another drive gets the same adult marks.

## New in 0.7.6

- **Adult content filter** beside the other filters: "Content: All", "Hide adult content" or "Only adult content". The choice is remembered between sessions and "Reset filters" leaves it alone.
- Adult items are recognised from the words in their name, folder, product, store and category. A product or vendor folder where at least half the items are adult counts as adult as a whole, so poses named only "01" inside an adult pack are caught too.
- It is a guess from words, so it can miss items or catch one wrongly. Right-click an item (or a selection) > **Adult content** to mark it as adult or not adult yourself; your mark always wins.
- The library is read once more after this update to fill this in (about a minute and a half on a 250,000-item library). Sidebar counts are not changed by the filter.

## New in 0.7.5

- **Tested with the real Diffeomorphic 5.2** in Blender 5.3: a DAZ figure imports, a morph
  arrives as a slider that moves exactly the vertices it should, a morph made for another
  mesh is refused with Diffeomorphic's own reason, a pose rotates its bones and a material
  preset changes the surface and loads its texture.
- Fixed from that test: a DAZ figure file lists every bone as a scene node, which made the
  compatibility panel treat the figure as several targets; Diffeomorphic can now be enabled
  by AssetLoom's background check when it isn't loaded yet; Blender error messages show
  the real error line.

## New in 0.7.4

- Items named only with a number ("01", "02") show their product in front on the card, for example "Stylized Walking Poses 01".
- Counts in the "Fits" and "DAZ category" filters use thousands separators.

## New in 0.7.3

- Long names on cards are shortened in the middle instead of at the end, so products whose names differ only in the last words can be told apart.

## New in 0.7.2

- Folder counts in the sidebar look like every other count: "Library (3,591)".

## New in 0.7.1

- Counts are easier to read: "244,013 assets shown" and "Genesis 9 (114,523)" in the
  sidebar, header and status bar instead of long runs of digits.

## New in 0.7.0: verified DAZ compatibility and the Diffeomorphic bridge

**Tools > DAZ Studio > DAZ compatibility and Blender transfer** (Ctrl+Shift+D), or right-click a DAZ
figure, character, clothing or hair item > **Find compatible morphs and modifications**.

- **What fits is checked, not guessed from names.** AssetLoom reads inside every DAZ
  file (gzip DSON): a morph must attach to the selected figure (its `parent`) *and* have
  been made for that figure's vertex count; a material preset's surfaces (and mesh id)
  must exist on the figure; a pose's bones (and expression dials) must exist on it; a
  shape or character preset's morphs must be installed and attach to it; clothing and
  hair must conform to it with its bones; geografts must match its vertex count. Every
  file an item references is looked up, so missing products are named.
- **Morphs, materials and other changes are told apart** and sorted into the categories
  Appearance and Materials, Body and Character Morphs, Clothing and Accessories, Facial
  Features, Animation and Movement (with sub-categories such as Eye color, Makeup, Face
  morphs, Height and proportions, Teeth, Facial expressions, Animations), using DAZ's own
  region / group / surface / bone data. Genesis 9's separate mouth and eyes are included.
- **Status beside every option:** Fully compatible, Needs another product, Partly
  supported, Can't transfer to Blender, plus whether it transfers through Diffeomorphic
  (HD detail, dForce, strand hair, 3Delight shaders and Puppeteer are flagged with the
  reason). Search, expandable categories with counts, a details pane with picture and
  reasons, an amount slider for morphs and one **Apply** button (DAZ Studio or Blender).
- **DAZ Studio checks it itself (Advanced):** AssetLoom starts DAZ Studio in the
  background with the new *AssetLoom Compatibility Probe* script; DAZ loads the figure,
  lists the morphs it attaches, applies each preset and reports what changed. 
- **Blender checks the transfer (Advanced):** a hidden Blender imports the figure with
  Diffeomorphic and applies each option; it only passes if a morph becomes a slider that
  moves vertices, a pose rotates bones, or a material changes surfaces and finds its
  textures. Diffeomorphic's errors are reported word for word.
- **Remembers results** in `~/.assetloom/compat.sqlite`; unchanged files are never read
  twice, new files are read after each library scan, and verdicts are rechecked when DAZ
  Studio, Diffeomorphic or Blender is updated.
- **Diffeomorphic setup check:** finds Diffeomorphic (add-on or 4.2+ extension), whether
  it is enabled, its version, and whether it knows your DAZ libraries; one button adds
  them to its settings (with a backup).
- **Send to Blender writes the .dbz fitting file** with Diffeomorphic's own export script,
  and the Blender add-on (now 0.4.0, reinstall it) picks the fitting mode by itself, so
  imports no longer fail when no .dbz exists. Diffeomorphic failures are no longer
  reported as success.

## New in 0.6.19

- **The grid uses the full width.** Columns are spread evenly across the grid instead
  of leaving an empty strip on the right, at every window and tile size. Names sit
  under their picture and the selection frame hugs the tile.

## New in 0.6.17

- **"Made for" names the real item.** When a product's item and some of its presets
  share one id, a preset's "Made for" could name another preset (a pose instead of the
  helmet), and a different one after each rescan. It now always names the item itself,
  so Send to DAZ targets the right thing and a rescan of an unchanged library reports
  no changes.

## New in 0.6.16

- **Morph data folders no longer show up as grey tiles.** Poser-era vendors keep
  figure morph data in `Runtime/Libraries/!Name` folders (hundreds of `InjDeltas`
  files with no picture). Such a folder is now treated as support files, like `!DAZ`
  already was, unless it has pictures. "Show support files" still lists them.
- The log now gives an example of what a rescan saw differently (file and which
  details changed), to make odd rescans easy to explain.

## New in 0.6.15

- **Found and removed the cause of the self-starting rescans.** Windows reports a file
  that was only *read* as an "attribute change". AssetLoom reads every picture when it
  builds thumbnails and colours, so it kept alarming itself. Those reports are now
  ignored; only files that are added, removed, renamed or written start a rescan.

## New in 0.6.14

- **The colour pass picks up where it stopped.** "Analyzing library" (which makes
  `color:` searches work) used to start only after a scan, so closing the app half
  way left it unfinished. It now carries on by itself shortly after start.
- **A hidden copy of a library is not analysed a second time.** With the same library
  on a drive and on a server, only the main copy's pictures are read.

## New in 0.6.13

- **No more rescans that start by themselves over and over.** On some PCs a scan was
  followed by "files changed" alarms from the same folders, which started the next
  scan, and so on every couple of minutes. Now a rescan that finds nothing new makes
  AssetLoom wait before it looks at that folder's changes again (10 minutes, then an
  hour, then longer), and real changes reset that. The Rescan button always works.
- **A rescan that finds nothing new leaves the window alone.** The sidebar and grid
  are only rebuilt when something really changed, so the window no longer freezes
  for a few seconds after each background scan.
- **The window stays usable during a scan.** A search during a scan could take a
  minute, because the list was fetched one row at a time while the scan was busy.
  It is now fetched in one step.
- The log (`logs/app.log` in the AssetLoom data folder) names the files that set off
  a "files changed" rescan, and how many items each scan changed.

## New in 0.6.12

- **Old Poser items have pictures.** Poser 4 era content keeps its thumbnail in a
  `.rsr` file instead of a `.png`. AssetLoom now reads those, so MAT poses, hair and
  props from that time show their real picture instead of a grey tile.
- **The library refreshes itself once after an update.** When a new version reads a
  library differently, it rescans once in the background a few seconds after start,
  so fixes show up without pressing Rescan.
- **Pictures that change are redrawn.** When a rescan finds a new or different picture
  for an item, its old thumbnail is thrown away instead of staying on the card.
- **The start view opens at once.** The "everything, by name" list is kept ready
  between runs like the sidebar counts are, instead of being sorted again at each start.

## New in 0.6.11

- **Rescan skips duplicate folders.** A folder that holds the same files as another one is no
  longer scanned again by Rescan, which halves the time when a library exists in two places.
  Right-click the folder and choose Refresh folder to scan it anyway.

## New in 0.6.10

- **The window no longer freezes while the sidebar counts.** On a 480,000-item library working
  out the sidebar's numbers took over 20 seconds, with the window frozen, at every start and after
  every scan. The numbers are now remembered between runs and refreshed by the scan in the
  background.

## New in 0.6.9

- **Problem log.** AssetLoom now writes `logs/app.log` in its data folder (`~/.assetloom`): when it
  started, each scan and how long it took, errors, and anything in the window that took long
  enough to feel stuck. Send that file when something is slow or breaks.
- **Smaller, faster database.** A temporary file next to the library database could grow without
  limit (700 MB on a 480,000-item library) and slow down browsing. It is now folded in after
  every scan and capped.
- **Manual pictures are not clips.** Animated GIFs that illustrate a manual (for example the
  DAZ Studio SDK docs) no longer show up under Clips & video.

## New in 0.6.8

- **No more endless rescans on Windows.** Windows reports a file as "modified" when it is only
  read, so AssetLoom's own scan and thumbnail pass could start the next rescan, over and over.
  Folder watching now reacts only to files that really changed, and never rescans back to back.
- **Big network libraries are not polled.** A server library with more than 20,000 items is no
  longer re-listed every 30 seconds; press Rescan after adding files there.

## New in 0.6.7

- **Sorting by name ignores "!" and "_" in front.** The grid no longer opens on a wall of
  "!" read-me tiles; a name that is only punctuation goes to the end.
- **Store names are tidy**: "https://www.renderhub.com/..." shows as "RenderHub" (after a rescan).

## New in 0.6.6

- **The same library in two places is shown once.** If you added your DAZ library from a new
  drive and from the server it was copied from, AssetLoom notices that the files are the same
  and hides the second copy (the local drive wins). The folder stays in the sidebar marked
  "same as ..."; right-click it and choose **Use this copy as the main one** to switch.
  Tools > Library folders > Hide duplicate copies shows everything again.

## New in 0.6.5

- **Presets know their item by name.** The details panel shows "Made for: Office Shirt", and
  Send to DAZ (and the in-DAZ Browser) puts the preset on that item in the scene.
- **Same product for two figures.** Two cards with one name are now labelled, for example
  "Love2 (Genesis 9)" and "Love2 (Genesis 8 Female)".

## New in 0.6.4

Checked again on a real 238,000-item DAZ library:

- **Products inside your own sorting folders are found.** `Make-up-Materials/ChangelingChick/CC Rozalina`
  is now the product "CC Rozalina" by ChangelingChick, not one giant "ChangelingChick" card.
  Sorting folders ("Top-Used-Items", "Shoes_Folder", "Make-up-Materials") are stepped over.
- **Fewer items without a product**: 113 of 238,000 (it was 275). Content outside the usual
  folders, such as `Vehicles/Maker/Yacht/Props`, now belongs to its product too.
- **Parked folders are skipped.** Folders a repair tool set aside ("_CodexDisabled", "_backup")
  no longer add a second "Genesis 9" to the library.

## New in 0.6.3

- **Sending DAZ content is smarter about where it lands.** Poses, shapes, expressions, material
  and shader presets need something selected in DAZ Studio. If nothing is selected and the
  scene has one figure, AssetLoom picks it for you; with several figures it asks you to select
  one instead of failing silently.
- **Presets made for one item go on that item.** Send "Red" for the Summer Dress and it is
  applied to the Summer Dress in the scene, whatever happens to be selected.
- **Wrong-figure warning.** Applying a Genesis 8 pose to a Genesis 9 figure still works, and the
  status line tells you it was made for another figure.
- **Sidebar counts match the grid.** With "Hide duplicate copies" on, the numbers beside types,
  categories, Smart Content and folders no longer include the hidden "(2)" copies.

## New in 0.6.2

- **Duplicate copies are tucked away.** Files Windows named `Something (2).duf` that sit next to the original are hidden by default (the status bar says how many). *Tools > Library folders > Hide duplicate copies* shows them again, and `is:copy` lists them so you can clean up. A copy keeps its original's picture, category, product and figure.
- **DAZ scripts update themselves.** After an app update, the scripts already installed in your DAZ library are refreshed to match.
- **Poser content.** The morph data under `Runtime/Libraries/!DAZ` (thousands of files with no pictures) is treated as support files. Poser copies get their original's picture.
- **Sharper categories.** Hierarchical material presets are filed as materials, not under their folder ("Wardrobe"). Vendor names such as "Starlight13" are no longer mistaken for lights.

## New in 0.6.1

- **Products for hand-installed content.** Items with no DAZ product file get a product from their folders, so the Products view shows one card per product instead of one per subfolder (on the test library: 6,400 folder cards became 1,740 products). Vendor folders and your own sorting folders (`Shoes_Folder/...`) are skipped. Files inside a real product's folder that its product file doesn't list join that product.
- **Faster first scan.** `.duf` files that the product data already describes are no longer opened one by one (71% of the test library).
- **DAZ Browser script handles huge libraries.** Its library list is 6x smaller (99 MB down to 16 MB for 250,000 items) and it filters as you type.
- **Background analysis no longer fills the disk.** Colours for DAZ items are read from their own pictures; thumbnails are only cached for what you look at.
- Figures glued onto vendor folders are recognised (`LeonRE9G9`, `SledgeHammerG8`).

## New in 0.6.0 (tested on a real 238,000-item DAZ library)

- **Reads DAZ's real product data.** Store, SKU, artists, Smart Content categories, tags and compatibility now come straight from the `Runtime/Support/*.dsx` files DAZ Install Manager writes.
- **Smart Content tree** in the sidebar (*Wardrobe > Shirts*, *Materials > Iray > Wardrobe*...), with counts. `smart:"Wardrobe/Shirts"` works in search.
- **Made for this item.** Select a shirt and the details list the colour and material presets made for that shirt. Select a preset and you see the item it belongs to.
- **Search finds more.** Plain words also match the product name, artist, SKU and DAZ tags.
- **Huge libraries stay fast.** With 250,000 items, browsing, filtering and sorting take under half a second (was 4 to 7 seconds), sidebar counts are instant, and a rescan only writes what changed (43 s down to 6 s).
- **Card images.** Thumbnails, promos and vendor textures inside a DAZ library never show up as fake "materials" any more. Copies named `Name (2).duf` use the original's picture, and items with no picture use the product cover.
- **Clips and video.** `.mp4 .mov .webm .mkv .avi .gif` files are indexed under *Clips & video*. The card shows a frame from the clip, and the clip plays in the preview and in Quick look (click to pause, **M** for sound). A video named like an asset (`Walk Cycle.duf` + `Walk Cycle.mp4`) becomes that asset's preview clip, marked with a play badge.
- More figure names are recognised (G8F, G8M, G9, G3F, V8, M8...).

## New in 0.5.2

- **DAZ category tree** in the sidebar, like DAZ's Smart Content: *DAZ Studio > Wardrobe > Shoe / Outerwear / Pants...* from each product's own data. `cat:"Wardrobe/Shoe"` works in search.
- **Daz Connect** installs (`data/cloud/...`) are recognised as products.
- **Big libraries:** tested with 27,000 DAZ items. Rescans are about 50x faster, there's no 20,000-item display cap, and thumbnails load for what's on screen first with capped memory.
- **Quick look:** press Space on a tile for a big preview (arrow keys step through). **F** favorites, **0-5** rates. *Help > Keyboard shortcuts* lists them all.
- **Tools > DAZ Studio > DAZ library report** shows how much product, figure, category and thumbnail info AssetLoom found.
- Double-click / Enter opens the page of an item that has its own colors, materials or poses. Anything else is sent and follows *Drag to*, so DAZ users get materials and HDRIs in DAZ.
- Works on smaller screens (1366 px laptops): the filter bar wraps and the details panel no longer cuts off buttons.
- *Create model* previews live as you change it. The Online page explains connection problems in plain words.

## New in 0.5.1 (DAZ first)

- **Products view.** Set *Show: Products* to get one card per DAZ product, with its product picture, item count, main category, store and figure badge. Content without product info is grouped by folder. Double-click a card to open its items. Right-click to rate, tag or favorite every item at once.
- **Fits and DAZ category filters** in the filter bar: pick a figure (Genesis 9, 8.1 Female, ...) or "Any female/male figure", and a category (Wardrobe, Hair, Pose, Character, Prop, ...). Categories come from DAZ's own product data, so hair is no longer mixed with clothing. Search with `gender:female` too.
- **Figure badges** (G9, G8F, G8.1F...) on tiles, and **big hover previews** using DAZ's large `.tip.png` images. DAZ's small icons now fill the tile.
- **Product details.** The product picture, store, SKU and artists, a "Show every item in this product" link, and related assets from the same product first.
- **In DAZ: Fits selected figure.** The AssetLoom Browser can follow the scene selection and show only content for the selected figure (or the figure a selected outfit is conformed to).
- DAZ `Runtime/Textures` images no longer show up as separate materials. They belong to their products; *Tools > Library folders > Show DAZ support files* brings them back.

## New in 0.5

- **DAZ product smarts.** AssetLoom reads the `Runtime/Support/*.dsx` files that DAZ Install Manager and DAZ Central leave behind. Each DAZ item shows its product, store, SKU, artists and the figure it fits (Genesis 9, Genesis 8/8.1 Female/Male, Genesis 3, ...). Items installed by hand get the figure from their folder path. The sidebar has a **DAZ content** section that groups items by figure, product and store. Search with `figure:"genesis 9"`, `product:12345` or `store:"daz 3d"`. The in-DAZ Browser has a figure filter too.
- **DAZ to Blender in one click.** Use **Send to Blender** on a DAZ item, or run the new **AssetLoom Send to Blender** script inside DAZ to send the whole saved scene. Blender imports it with the free [Diffeomorphic DAZ Importer](https://diffeomorphic.blogspot.com/), which must be installed and have your DAZ library folders set in its Global Settings. Settings > AI and updates chooses Easy Import or the manual importer.
- **Ratings and bulk tags.** Rate tiles 0 to 5 stars with the number keys, the right-click menu or the details panel. Search with `rating>=4` and sort by rating. **Tools > Tags and ratings > Tag / rate selection** adds or removes tags on many assets at once.
- **Auto-tags.** Offline tags come from colour, maps, resolution, tiling, DAZ figure, store and the name. They're free and nothing leaves your PC. Optional **AI tags** send each 256 px thumbnail to Claude for 5 to 10 descriptive tags. For AI tags, run `ant auth login` once, or put an Anthropic API key in Settings. Usage is billed to that Anthropic account.
- **Folder watching.** New downloads appear without a rescan. Local disks report changes instantly. Network drives are checked every 30 seconds.
- **Duplicate finder** (Tools menu). It finds byte-identical files across all libraries and shows how much space they waste. Ticked copies go to the Recycle Bin, and it never lets you tick every copy.
- **Missing-texture fixer** (Tools menu or right-click). It finds broken texture paths in DAZ `.duf` files (plain or compressed) and OBJ `.mtl` files, and relinks them to files with the same name in your libraries. It saves a `.bak` copy of each file before changing it. `.blend` files are fixed by background Blender, which keeps `.blend1` backups.
- **Figure previews.** Settings > AI and updates > *Material thumbnails on: Figure* renders materials on a mannequin instead of a ball, which suits skin and cloth. The 3D viewer has a *figure* shape too.
- **Easier DAZ debugging.** Everything the DAZ scripts do is logged to `~/.assetloom/logs/daz.log`. The new **AssetLoom Self-Test** script checks your DAZ setup and writes a report. Open both from the **Help** menu.
- **Installer and updates.** `packaging/` has a PyInstaller spec and an Inno Setup script. The GitHub workflow builds `AssetLoom-Setup-<version>.exe` on every push, and attaches it to a release when a `v*` tag is pushed. The app checks GitHub Releases for new versions on start. This works for a public repo, or a private one when `GITHUB_TOKEN` is set.

## New in 0.4: DAZ Studio gets the same features

- **AssetLoom Browser inside DAZ Studio.** Search your whole library from DAZ (name, folder, tag, type, library, favorites) with thumbnails. Then:
  - apply materials with the resolution you pick (1K/2K/4K);
  - choose selected surfaces or all, optionally convert to Iray Uber first, and set tiles and height as bump or displacement;
  - load .duf content, import OBJ models at the right scale (meters, cm or Poser units), optionally at the selected item;
  - set HDRIs as the Iray environment.
  The window stays open so you can apply one asset after another, and every apply can be undone.
- **Drag into DAZ.** Set **Drag to: DAZ Studio** in the toolbar and drop tiles anywhere on the DAZ window. Materials go on the selected item's surfaces; models and HDRIs load into the scene. .duf content drops straight in. (DAZ Script can't tell which surface is under the mouse, so materials use the selection.)
- **One-click install.** **DAZ scripts** in the toolbar puts the Browser, Listener and Import Queue (with icons) into your DAZ library's *Scripts > AssetLoom* folder.
- **DAZ options** in *Settings > DAZ Studio*: target surfaces, Iray Uber conversion, height as bump or displacement, tiles, OBJ units, placement. Send to DAZ and drag and drop use them. HDRIs and loose images can now go to DAZ too.
- **Works with filter.** Next to Type, Extension and Tiling: **Blender**, **DAZ Studio**, **Blender only** or **DAZ only**. In search: `for:blender`, `for:daz`, `for:daz-only`.

## New in 0.3

- **Drag and drop into Blender.** Drag a material onto an object in the 3D viewport and it lands on that object (on the material slot under the mouse). Drag a model and it's placed on the surface you dropped it on. Drag an HDRI and it becomes the world. Afterwards, the **Import AssetLoom Asset** panel (bottom left, or F9) changes mapping (UV, Box, Object), displacement (Normal only, Bump, Displacement), scale and **Reuse material**.
- **Your library inside Blender.** The N sidebar > AssetLoom tab now has search, type and library filters, favorites and thumbnails, with **Apply 1K / 2K / 4K**, **Import FBX/GLB/...** and **Set World** buttons.
- **One-step add-on install.** Click **Blender add-on** in the toolbar and then **Install** (Blender 4.2 or newer).
- **Resolution sets.** 1K, 2K and 4K files of the same texture are one asset ("Texture · 1K, 2K, 4K · 12 Files"). Pick the resolution in the details panel or in Blender.
- **Model previews without Blender.** glTF/GLB, OBJ, STL, PLY, OFF and 3MF models get a shaded 3D thumbnail automatically. FBX and .blend still use Blender.
- **New layout.** A Local / Online / Create rail on the left; breadcrumbs; asset counts on every folder; **Type**, **Extension** and **Tiling** filters; a separate **Search folder** box (the top box searches everything); tiles that say what they are ("PBR Material · 7 Files", "Model · GLB"); and a progress bar while assets sync and previews build.
- **Details panel.** Files listed with what they are ("Ambient Occlusion Map (2K) · 4.1 MB"), the maps an asset has, whether it tiles, cycling through all of an author's previews, and **Related assets** (a model and its materials, other variants).
- **Images and seamless check.** Loose images (decals, single maps) are listed as **Images**. Textures are checked for seams; filter with **Tiling** or `is:tileable`.
- **Right-click menus.** Show in Explorer, Copy path, **Copy asset name**, Cut, Copy and Paste for assets and folders, and **Refresh folder**.

## Highlights

What's new shows these first after many updates at once. One line for each: the version, what it is and where to find it.

- 0.13.31: **Add your own websites to the Online tab** and see their items as cards. *Online > Add website...*.
- 0.12.75: **Change an animation live, like with a doll**: pull, push, or drop a rock in the way. The *Animation* tab.
- 0.12.74: **Rings, swords and other hand props go onto the finger or hand** they are made for in Blender. *Send to Blender*.
- 0.12.66: **Hair made of single strands shows up in Blender**: dForce hair, beards, eyebrows. *Send to Blender*.
- 0.12.65: **Go back to earlier program files**: *Update*, then *Earlier files...*. Your own coding in AssetLoom's folder is kept too.
- 0.12.61: **Clothing follows the pose it was shaped for**: send the pose, and a dress that has a shape for it takes it.
- 0.12.60: **Clear many saved Brave cards at once**: filter or search, then *Remove these...*.
- 0.12.59: **Saved Brave cards you already have** are marked, with a filter for the ones you still miss.
- 0.12.58: **Show or hide parts in Blender**: heel types, car windows, helicopter blades, feet inside a shoe.
- 0.12.57: **Scenes keep their daylight in Blender**: scenes lit by DAZ Studio's sun and sky no longer arrive in the dark.
- 0.12.55: **Layers of clothing in Blender** stay apart: underwear no longer comes through the clothes on top of it.
- 0.12.54: **Feet that fit the high heels**: an outfit brings the foot pose of its shoes along. *The outfit bar*.
- 0.12.53: **Genesis 9 clothing and hair on Genesis 8 characters in Blender**, fitted by themselves. *Send to Blender*.
- 0.12.51: **Send a tattoo or a cut to Blender on its own**, onto the skin of the character in the scene. *Send to Blender*.
- 0.12.48: **Tattoos, cuts and bruises on the skin of your character**, also when you open one by itself. *Design* tab.
- 0.12.43: **Install your own changes from a zip**, and go back. *Update* in the toolbar.
- 0.12.37: **Put clothes on a model of another Genesis figure.** In the *Tailor* or *Design* tab, choose the character with *Model*: the clothes are converted.
- 0.12.36: **See your clothes on a real model** and shape them by hand. In the *Tailor* tab; *Model* chooses who wears them.
- 0.12.27: **Your saved cards from Brave.** In the *Online* tab, choose "My saved cards (Brave)".
- 0.12.26: **Try colors on your outfit.** In the outfit bar, right-click a piece and choose "Try another color", or double-click it to see them all.
- 0.12.23: **Get outfit ideas from your own library.** "Surprise me" in the outfit bar.
- 0.12.19: **Find what fits the person in your outfit.** "Find more" in the outfit bar.
- 0.12.14: **Put a whole outfit together and send it at once.** Press *+ Outfit* on each item, from as many searches as you like, then *Send to DAZ* in the bar under the list.
- 0.12.12: **Colors for a lighter copy are lighter too.** Send a color as always; when the item in your scene is a lighter copy, the color comes with small pictures.
- 0.12.11: **Asks before a very heavy item goes to DAZ Studio.** Choose the lighter copy, make one, or send it as it is.
- 0.12.10: **Send an item's lighter copy with one click.** In the details on the right, or right-click the item.
- 0.12.8: **Save a search with its filters.** Set the filters you like and click the star beside the search box; it appears in the sidebar under *Saved searches*.
- 0.12.7: **More search filters.** Try `maker:meshed`, `is:missing`, `memory>1gb` or `-cat:pose`; the search help lists them all.
- 0.12.6: **Lighter copies of many items at once.** Select them, right-click and choose *Make lighter copies...*.
- 0.12.5: **Find what needs the most graphics memory.** *Tools > DAZ Studio > What needs the most graphics memory?*, or *Sort by > Graphics memory*.
- 0.12.2: **Install products from folders you unpacked yourself.** They are listed in *Install downloads*.
- 0.11.99: **Lighter copies for a full graphics card.** Right-click a DAZ item or scene and choose *Make a lighter copy...*.
- 0.11.98: **How much graphics memory an item or a scene needs.** In the details of an item, and in *Tools > What does this scene use?*.
- 0.11.95: **See and cancel what waits for DAZ Studio or Blender.** Click the line at the bottom of the window.
- 0.11.87: **Undo a move or a new name** with Ctrl+Z.
- 0.11.76: **Use items on another Genesis model.** In the *Upgrade* tab.
- 0.11.70: **Packs of poses, tattoos and shaders are one item.** Double-click one to see all that is in it.
- 0.11.58: **Change the shape and fit of clothing:** shorter sleeves, longer pants, a zipper. In the *Tailor* tab.
- 0.11.43: **Find animations by how long they last.** Choose the category *Animation*, then a *Length*.
- 0.11.42: **Draw your own designs for clothing.** In the *Design* tab.
- 0.11.36: **An item is listed under every category that fits,** and a search says what your filters hide.
- 0.11.31: **Take text and logos off clothing.** Right-click a shirt and choose *Remove text or add a design...*.
- 0.11.28: **Every item has its own page** with its colors, materials, shapes and poses. Double-click the item.
- 0.11.14: **Install the saved downloads for all your items at once.** In *What do I need to get?*.

## Features

### Library and search
- **Automatic asset identification.** PBR texture sets are grouped into one material, whatever naming scheme they use (Poliigon, Poly Haven, ambientCG, Unreal-style `T_*`, Substance exports). AssetLoom also recognizes models (`.blend .fbx .obj .glb .gltf .usd* .abc .stl .ply .dae .3ds .x3d`), HDRIs (`.hdr .exr`), DAZ `.duf` content (it reads each file's real type: Figure, Wardrobe, Pose, Material Preset and so on) and Poser files.
- **Smart preview detection.** It uses the author's own previews, DAZ `.duf.png`/`.tip.png` thumbnails and HDRI preview JPGs. When there is no preview, it generates a lit material swatch or a tonemapped HDRI image.
- **Thumbnail generation.** *Tools > Pictures > Render thumbnails* starts background Blender and renders a studio shot of each model, a material sphere, or chrome and white balls lit by the HDRI. It uses EEVEE and falls back to Cycles.
- **Fast local search** with **Pro Search** filters: `type:` `cat:` `ext:` `res:` `has:normal` `tag:` `author:` `in:` `coll:` `color:red` `size>50mb` `length>10s` `newer:7d` `is:fav` `"exact phrase"` `-exclude`. You can save any search to the sidebar. Click **?** next to the search box for the full syntax.
- **Filters** by asset type, DAZ category, file extension, folder, collection and favorites. You can sort by name, newest, size, type or recently used.
- **Optimized network drive browsing.** Folders are listed in parallel (16 at a time on network drives), file sizes come from the directory listing rather than one request per file, and `.duf` metadata is cached locally. Thumbnails are built once and kept on your PC, so a NAS library browses as fast as a local one. Network libraries show a 🌐 icon.
- **Cross-platform:** Windows, macOS and Linux (Python with Qt).

### Organize
- **Folder management.** The sidebar shows a folder tree for every library. You can create, rename and delete folders, and rename or move assets. Drag tiles onto a folder to move them; all of an asset's files move together, textures subfolder included. Deletes always go to the Recycle Bin.
- **Collections**, which work like playlists for assets: drag tiles onto a collection, then send a whole collection to Blender or DAZ, or export it.
- **Outfits.** Collect a person, hair, clothing and colors from different searches in the bar under the list, send them together, and save them as a collection.
- **Tags and favorites.** Both survive rescans and are searchable.

### Preview
- **Realtime 3D viewer.** Open the **3D view** tab in the details panel. It shows models with their textures, materials on a sphere, cube, plane, cylinder or torus with tiling, and HDRIs as an environment with chrome and white balls. *Use as 3D lighting* lights everything with any HDRI. Controls: orbit, pan and zoom with the mouse, plus wireframe (W), grid (G), spin (R) and frame (F). FBX, .blend, USD and Alembic files are converted once through Blender.

### Create
- **Create > PBR texture.** Turn a photo into a tileable PBR set (seamless blending, light removal, height, normal, roughness and AO), or generate one procedurally: noise, bricks, tiles, wood, scratched metal, fabric or concrete. Live preview, up to 4K, PNG or JPG.
- **Create > Model.** Seven primitives (plane, cube, rounded cube, sphere, cylinder, cone, torus) with UVs and any library material, plus heightmap reliefs and image cards (cut-outs and posters). Models are written as OBJ with their textures, ready for Blender or DAZ Studio (File > Import).

### Text and designs on clothing
- Take a printed text or logo off a shirt or another item, and put your own design on it. Right-click an item and choose *Change this item > Remove text or add a design...*, press **Design...** on its page, or use *Create > Text and designs on clothing*.
- **Find it for me** looks for prints and fills the place with matching fabric. You can also draw a box around one yourself.
- Add a picture of your own (a plain background can be cut out), text in any font with outline and curve, or one of the ten examples. It goes over seams, and the fabric shows through it.
- **Move, resize and turn** a design right on the 3D item: drag it, drag a corner of its frame, or drag the round handle. The arrow keys move it a little; + and - change its size.
- **Move or resize this logo** does the same for the maker's own logo: it becomes a design you can move, make smaller or bigger, or turn.
- **Remove parts...** erases parts of a design or logo with a brush or a box, or by clicking on a color or a whole letter or shape. Everything can be brought back, also after saving.
- It is all in the **Design** tab (*Design Studio*) on the left. Pick a piece of clothing there, or right-click one in the library. **Only my designs** lists what you saved before.
- **Draw** opens a drawing board: brush, eraser, eight shapes, text and pictures, in any color. Every part can be moved, resized and turned, and you see the drawing on the clothing while you make it. **Edit drawing** opens it again later, also for a picture or text you added.
- **Draw with a steady hand.** *Smooth* calms a shaky line. Hold still at the end of a line and it becomes a clean circle, box, triangle or line. Six brushes, pen tablet pressure, a pen tool for exact curves, and *Mirror* to draw both sides (or a whole circle) at once. You can also draw right on the clothing in 3D.
- **Arrange it.** The *Parts* list shows every part: drag to reorder, hide, lock or group. *Arrange* lines parts up, spaces them evenly, mirrors them and repeats them in a circle, in rows or like bricks. Things snap to each other while you drag.
- **Colors and effects.** Gradients, a color picker, and the colors you used: right-click one to change it everywhere. Shadow, a worn print look, mixing with what is below, and *Only inside the part below* to fill letters or shapes with a picture.
- **Work faster.** Six layouts to start from, *Keep for later...* to use a drawing on other items, copy and paste (also pictures from other programs), and the shortcut keys that drawing programs share. Press **?** on the board for the list.
- **Views:** *3D* all around, *2D* flat from the front, back, left, right or top, *2D + 3D* beside each other, and *All sides* at once. You can move designs in every view; in 2D they hold on to the middle of the item. *Close-up* goes near to a design, *Before* shows the item as it was, *Preview* hides the frames.
- **As many designs as you like**, on the front, back, sides and sleeves. **Copy** puts one on the other side or all around the item. Undo and Redo (Ctrl+Z, Ctrl+Y) go back step by step.
- The result is saved as a new style of the item in its *Custom Designs* folder. The maker's files are never changed. It is on the item's page and goes to DAZ Studio like any other style, together with the item. Open it again with *Design...* to go on with it.

### Shape and fit of clothing
- Change the cut of a piece of clothing without losing its design: right-click it and choose *Change this item > Change shape and fit...*, press **Shape...** on its page, or open the **Tailor** tab.
- **Length.** Drag a sleeve, a leg or the hem, or pick a mark such as *Elbow*, *Knee*, *Ankle* or *Belly button*. Long becomes short and short becomes long; cuffs, ribbing and lace move along. Left and right can be different.
- **Fit.** Tighter or looser, for the whole piece or for the chest, waist, hips, sleeves and legs. Sleeves and legs can also flare.
- **Add parts.** A zipper (closed or partly open), buttons, pockets or a cord. A real opening is cut for an open zipper.
- **Your own model.** The clothes are worn by a real character with skin, hair and eyes. *Model* chooses which: any character of your library, for each Genesis figure. The first time a model takes up to a minute, then it opens at once. What the character wears in its file comes along, except where the item goes that you work on. *Model > Character parts* switches single things off. High heels turn with the feet, and tattoos and body paint made as a shell are on the skin. It wears plain underwear, which the box *Underwear* takes away; the body is then smooth, like a figure in a shop window. *Try a pose* shows how the clothes move with it: a few simple poses, *Another pose from my library* (one that stands or walks), or any pose file with *Choose a pose...*. The last five stay in the list. The 3D view of the Design tab has the same list, to see how a design sits when the body moves; designs can be placed there, too. The Design tab shows the same model in its 3D view (*Worn*).
- **A model of another figure.** Choose a Genesis 9 character for a Genesis 8 shirt, and the shirt is converted with the Upgrade tool. What you changed comes along. The new item is in an *Upgraded* folder on the shelf of the other figure.
- **Auto fix.** *Keep the body inside* moves the cloth wherever skin would come through, on every model and in every pose. *Gap* is how far it stays away from the skin. What you save goes on with that in DAZ Studio, with DAZ Studio's own mesh smoothing.
- **By hand.** *Pull* takes the cloth anywhere, *Smooth* evens out dents and folds, *Looser* and *Tighter* move it away from the skin or closer, *Put back* takes back what you did there. The circle shows how much cloth goes along; [ and ] change it. *Both sides at once* does the same on the other side. Escape puts the tool away.
- **It stays with the person.** The new piece keeps its pictures, bones and body shapes, so it fits and moves in DAZ Studio like the original.
- It is saved as a new item in a *Custom Fits* folder beside the original, which is never changed. Open the new item with *Change this item > Change shape and fit...* to go on with it.
- **To Blender.** *Save and send to Blender* puts it on the character in the Blender scene, or brings the character you chose along when there is none. The *Design* tab has the same button. Clothes get a modifier called *AssetLoom keeps skin out*: it holds them off the skin while the character moves. Very detailed clothes (more than 60,000 points) are only fitted once, to keep Blender quick.

### Items for another Genesis model (the Upgrade tab)

- Open the **Upgrade** tab, find something that was made for an older or newer Genesis model, and double-click it. You see it on the model it was made for. Pick your model, press **Upgrade**, and you see it there too. *Upgrade and send to DAZ Studio* also loads it.
- It works in both directions between Genesis 9, 8.1, 8, 3, 2 and the first Genesis, for clothing, shoes, hair, accessories, anatomy, characters, skins, make-up, shapes, poses and expressions.
- Hold Ctrl or Shift to upgrade several items at once (up to 200). It also works from the library: right-click an item and choose *Change this item > Upgrade for another Genesis model...*
- You get a new item in a folder called *Upgraded* on the shelf of your model. The item you have is never changed.
- It needs Genesis 9 in your library, because Genesis 9 comes with the shapes of the older models ("Genesis 9 Starter Essentials", free with DAZ Studio).
- Characters keep their face, body, skin, eye color and eyebrows. What stays behind: the finest HD details, and the look of the teeth and lashes, which is the one of the new model.
- Items that AssetLoom 0.11.76 made can be made again: upgrade them once more, and the better version takes the place of the old one.

### The lists in the Design and Tailor tabs
- Both tabs show everything that fits, 120 items on a page. Use *Previous* and *Next*, or type a page number. Searches have pages too.
- **Add items...** shows what is not in the list, such as shoes, props or items you took out. Click one to put it in. **Remove items...** takes items out with a click. Nothing is deleted from your library or your drive.
- It also works from the library: right-click one or more items and choose *Add to collection > Add to the Design tab's list* (or the Tailor tab's). Ctrl+Z undoes it.

### Online libraries
- **Online > Browse.** Search **Poly Haven** and **ambientCG** (free CC0 assets, through their official public APIs), then download any resolution straight into your library, or download and send to Blender or DAZ in one click. Downloads keep an `assetloom-source.json` that records where they came from. As Poly Haven's API terms require, the browser shows "Powered by Poly Haven".
- **My saved cards (Brave).** The cards you saved with the Cross Reference Finder extension (0.19.24 or newer), each in full: picture, artist, SKU, figure, website, date and download status. "Mark downloaded", "Remove" and "Undo remove" change the card in Brave too, and every change in Brave shows here while both run. "Show in Brave" opens Saved Assets in Brave at that card. What else you press while Brave is closed is done there later. "Load from a file..." takes the file of "Backup Favorites" instead. Every website a scan found has a button that opens it in Brave (extension 0.19.25).
- **Your own websites.** *Add website...* takes any address. Shopify and WooCommerce shops are read through their public product lists, feeds as they are, and other pages by their links with a picture and a name. AssetLoom says who it is, reads one page at a time, and leaves out pages the website's robots.txt keeps programs from: those open in a window, where you take the cards yourself. Only cards are read, no downloads.
- **Poliigon** has no public API for third-party apps, so AssetLoom doesn't scrape it. The Poliigon option opens poliigon.com searches in your browser. Add the folder your Poliigon downloads go to as a library and they're recognized automatically.

### Share
- **Cloud syncing.** In *Settings > Sync and team*, pick a folder that OneDrive, Dropbox, Google Drive or iCloud already syncs. Favorites, tags, collections and saved searches then follow you to every computer, matched by each file's path inside its library. Syncs never remove anything. *Copy files to cloud folder* sends asset files along too.
- **Team sharing.** Use a shared folder on a NAS, network drive or shared cloud folder (*Tools > Sync, team and AI > Set up team folder*). Members publish assets into it with right-click > *Share > Publish to team folder*, and tags and collections are shared through per-member files, so nobody overwrites anyone else.
- **Asset packs (`.alpack`).** Zip up a selection or collection with its tags for anyone outside the team. *File > Import asset pack* restores it.

### AI assistants (MCP)
- AssetLoom ships an **MCP server** (`python -m assetloom.mcp_server`). Claude Desktop, Claude Code, Cursor or any other MCP client can use it to search your library with Pro Search, read asset details, tag, favorite and collect assets, create procedural or photo-based materials, search and download from Poly Haven and ambientCG, rescan, and send assets to Blender or DAZ Studio. *Tools > Connect AI assistants (MCP)* shows the config to paste.

### Blender and DAZ Studio
- **Send to Blender** (add-on for Blender 4.2+, tested on 5.0). Materials get a full Principled BSDF node tree with AO multiply, gloss→roughness, DirectX→OpenGL normal fix, displacement, alpha and emission. Models are imported in any format Blender supports, and untextured meshes get their textures. HDRIs are set up as the world.
- **Send to DAZ Studio** (DAZ Script). `.duf` files merge into the scene (presets apply to the selection), OBJ/FBX are imported, and texture maps are applied to the selected surfaces (Iray Uber).
- **Drag and drop** tiles straight onto objects in Blender, or into the DAZ viewport. Hold Shift while dragging to drag the original files (for Explorer or other apps).

## Install and run (Windows)

1. Install Python 3.10 or newer from python.org and tick **Add python.exe to PATH**.
2. Unzip AssetLoom and double-click **`run.bat`**. The first launch installs its requirements into a private `.venv` folder. After an update, run.bat installs any new requirements automatically.
3. Click **Add folder**, use **File > Find DAZ content libraries**, or click **Online**.

On macOS or Linux, use `./run.sh`. To build a standalone `.exe`, run `run.bat` once, then run `build_exe.bat`. The proper Windows installer is built by GitHub Actions: download **AssetLoom-Setup** from the latest run on the repo's *Actions* tab, or from *Releases*.

To get rendered thumbnails and FBX/.blend previews in 3D, install Blender. AssetLoom finds it automatically; if it doesn't, set the path in *Settings > Blender*.

### Your own changes, from a zip

Click **Update** in the toolbar (or *Help > Update AssetLoom from a zip*) and drop your zip in the window. It can hold all of AssetLoom, also GitHub's zip, or only the files you changed in their folders.

- The new version is started once out of sight before anything is replaced. A zip with a mistake in it changes nothing, and the window says where the mistake is.
- A zip made from an older AssetLoom gets a warning that names the versions you would lose. *Save my AssetLoom as a zip* gives you the current one to start from.
- AssetLoom restarts by itself, after a running scan or send. **Go back** in the same window brings back the version before. If AssetLoom no longer opens, double-click `undo-last-zip-update.bat` in its folder.
- **Earlier files...** in that window lists the copies AssetLoom keeps of its program files. They are in `.assetloom\code-history` in your user folder, as zips.

## Connect Blender (4.2 or newer)

1. In AssetLoom, click **Blender add-on** in the toolbar, close Blender, and click **Install**. (Or drag the zip into your Blender window, or in Blender: **Edit > Preferences > Get Extensions > ⌄ > Install from Disk** and pick the zip.)
2. Drag tiles from AssetLoom onto objects in the viewport, or browse in the **N sidebar > AssetLoom** tab.
3. **Send to Blender** still works too: while Blender is open, anything you send is imported within a second.

## Connect DAZ Studio (4.x)

1. In AssetLoom, click **DAZ scripts** in the toolbar and **Install**. The scripts appear in DAZ Studio's Content Library under *Scripts > AssetLoom*.
2. **AssetLoom Browser**: open it whenever you want to pick assets inside DAZ.
3. **AssetLoom Listener**: double-click once per session. Then **Send to DAZ** and dragging tiles onto DAZ (with *Drag to: DAZ Studio*) load straight into your scene.
4. **AssetLoom Send to Blender** sends the current (saved) scene to Blender through Diffeomorphic. For the best fit and morphs, also run Diffeomorphic's own *Export To Blender* script in DAZ once per scene.
5. **AssetLoom Self-Test** checks your setup and writes `~/.assetloom/logs/daz-selftest.txt`. If a script misbehaves, send that file and `~/.assetloom/logs/daz.log`.
6. **AssetLoom Import Queue** loads whatever is waiting, on demand. Right-click any of them > *Create Custom Action* for a menu item or toolbar button.

## How the bridge works

AssetLoom writes one small JSON job per asset into `~/.assetloom/queue/blender` or `~/.assetloom/queue/daz`. The host script imports it and deletes it; failed jobs move to `failed/`. No network ports are used.

## Project layout

```
assetloom/
  classify.py        texture-map / DAZ type recognition
  scanner.py         parallel, network-friendly folder walking and grouping
  db.py              SQLite index, FTS5 + Pro Search, collections, colours, .duf cache
  query.py           Pro Search parser
  thumbs.py          thumbnails, HDR decoding, dominant colour, seamless check
  model_preview.py   shaded model thumbnails without Blender
  render.py          background-Blender thumbnail renders and GLB conversion
  fileops.py         folder management (Recycle Bin deletes)
  sync.py            cloud sync, team sharing, asset packs
  online.py          Poly Haven and ambientCG clients
  bravecards.py      saved cards of the Brave extension; hosts/brave has the half that sends them
  create_textures.py PBR from photo / procedural
  create_models.py   primitives, reliefs, image cards (OBJ writer)
  mcp_server.py      MCP server for AI assistants
  dazmeta.py         DAZ .dsx product metadata and figure detection
  dazfile.py         reads facts inside DAZ .dsf/.duf files (morph targets, vertex counts, surfaces, bones)
  compat.py          verified compatibility engine and categories; `python -m assetloom.compat index`
  compat_store.py    the compatibility database (~/.assetloom/compat.sqlite)
  compat_jobs.py     background DAZ Studio probe, background Blender check, apply jobs
  hostenv.py         finds DAZ Studio, Blender, Diffeomorphic and checks their setup
  autotag.py         offline tags and optional Claude AI tags
  duplicates.py      duplicate file finder
  design.py          prints off clothing, designs on it, saved as a new style of the item
  design_art.py      the example designs, and pictures of the user's own
  fabric.py          finds prints on cloth and fills the place with matching fabric
  tailor.py          changes the cut and fit of clothing: finds sleeves, legs and hems, cuts, lengthens, loosens
  upgrade.py         fits a mesh to another Genesis model (Genesis 9 knows the shapes of the older ones)
  upgrade_item.py    what an item is and who it was made for; makes the new one; the helper process of the Upgrade tab
  upgrade_save.py    writes fitted items; upgrade_pose.py, upgrade_shape.py, upgrade_skin.py: poses, shapes, skins
  upgrade_eyes.py    the eye colors and eyebrows of characters
  upgrade_view.py    the pictures before and after
  tailor_parts.py    zipper, buttons, pockets and cords for it
  tailor_save.py     saves the result as a new DAZ item with its bones, morphs and UVs
  meshview.py        reads the mesh of a DAZ item and draws small pictures of it
  texfix.py          missing texture finder / relinker (.duf, .mtl)
  missing.py         which files an item needs, and which product they come from
  placing.py         copies files from the wrong library folder to the right one
  ui/viewstate.py    brings the window back the way it was left
  gone.py            what to do about a missing product that is no longer sold
  zipinstall.py      installs downloads and takes them out again
  unpack.py          unpacks .rar and .7z with a program on the PC
  watcher.py         folder watching with debounced rescans
  updates.py         GitHub Releases update check
  zipupdate.py       updates AssetLoom from the user's own zip: checks it, tries it, keeps the version before
  services.py        shared operations
  ui/                main window, 3D viewer, online browser, dialogs
hosts/blender/       Blender add-on (extension: drag and drop, sidebar browser), thumbnail renderer, GLB converter
hosts/daz/           DAZ Studio scripts (shared core + Browser, Listener, Import Queue, Send to Blender, Self-Test)
packaging/           PyInstaller spec and Inno Setup installer script
.github/workflows/   tests + Windows installer build
tests/               pytest suite (python -m pytest)
```
