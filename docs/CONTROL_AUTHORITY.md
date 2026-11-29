# Control authority analysis: 3-thruster layout

## Assumed layout (to be confirmed, see HARDWARE_QUESTIONS.md)

```
        top view                       side view
     ┌───────────┐                  ┌─────────────┐
  L ═╡           ╞═ R            ═══╡  V (↕)      ╞═══  L/R
     │     V     │                  └─────────────┘
     └───────────┘
  L, R: horizontal, parallel to the long axis, symmetric left/right of centre
  V   : vertical, ideally above the centre of gravity
```

## What can be controlled

A rigid body has 6 degrees of freedom. With 3 thrusters at most 3 can be
actuated, and here exactly these 3 are actuated:

| DOF | Actuated? | How | Notes |
|---|---|---|---|
| **Surge** (fwd/back) | ✅ | L + R same direction | |
| **Yaw** (turn) | ✅ | L − R differential | Heading hold is possible |
| **Heave** (up/down) | ✅ | V | Depth hold is possible |
| Sway (sideways) | ❌ | — | Currents push it sideways and nothing can correct that directly |
| **Pitch** (nose up/down) | ❌ | — | Only passive stability (see below) |
| **Roll** | ❌ | — | Only passive stability |

So the stabilization system can do **depth hold** and **heading hold**. It
**cannot** do attitude (pitch/roll) stabilization. Pitch and roll are measured
and shown on the HUD, but no controller acts on them, and nothing in the code
pretends otherwise.

## Couplings: why pitch and roll still move

These effects can't be controlled. They happen as side effects of the thrusters:

1. **Vertical thruster not over the centre of gravity (CG).** If V sits ahead of or
   behind the CG, vertical thrust also pitches the vehicle. Depth changes then
   cause pitch changes. Fix: mount V as close above the CG as possible.
2. **L/R thrust line above or below the centre of drag.** Surge thrust then makes a
   pitching moment: the nose dips when accelerating if the thrusters are high.
   The simulator models this as pitch from surge acceleration.
3. **Propeller reaction torque.**
   * The vertical thruster's motor torque turns the vehicle in **yaw**. Heading
     hold will see this as a disturbance proportional to vertical thrust. A
     feed-forward term (yaw += k × vertical) can be added later once measured.
   * If L and R props spin the same way, their reaction torques add up to a
     **roll** moment. Use counter-rotating propellers (one CW, one CCW) so these cancel.
4. **Forward/reverse thrust asymmetry.** Most ROV props push 20–40 % less in
   reverse. A pure yaw command (L forward, R reverse) then also causes net surge.
   The mixer can get per-direction gains later, once thrust has been measured.
5. **Saturation.** At full surge there is no headroom left for yaw correction. The
   mixer scales L/R together so the *direction* of motion is kept. A future
   option is to give yaw priority over surge.

## Passive stability is the only attitude "controller"

Pitch and roll stability must come from the mechanical design:

* **Centre of buoyancy (CB) well above the CG.** Floats at the top, battery and
  ballast at the bottom. The distance between them (metacentric height) sets the
  righting moment. Aim for a few cm or more.
* **Slightly positive buoyancy.** The ROV floats up slowly when thrust stops. This
  is the safest failsafe because a dead ROV surfaces. The default
  `failsafe.mode: neutral` relies on this.
* **Trim.** Balance it so it sits level when nothing is pushing it. The HUD pitch/roll
  readout (once an IMU exists) is the tool for trimming.

## Consequences for the software

| Topic | Decision |
|---|---|
| Depth hold | Implemented (PID → heave), simulation only |
| Heading hold | Implemented (PID with 360° wrap → yaw), simulation only |
| Pitch/roll hold | **Not implemented**: not physically possible with this layout |
| Buoyancy offset | The depth PID integrator absorbs it. `integral_limit` must be larger than the buoyancy offset divided by thrust authority |
| V-thruster yaw torque | Future feed-forward term, needs measurement |
| Fwd/rev asymmetry | Future mixer gains per direction, needs thrust measurement |
| If attitude control is wanted later | Requires hardware: e.g. 2 vertical thrusters fore/aft (pitch), or 4 vectored vertical thrusters (pitch + roll) |
