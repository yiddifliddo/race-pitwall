# Stream Deck icons

One icon for each plan key. They're 144 x 144 PNGs, the size a Stream Deck key takes; the
Stream Deck app scales them down for smaller keys.

The Hotkey column is the key each button should send with the race engineer's suggested keys,
which a new install starts with. They were tested free in Le Mans Ultimate, in Windows and with
the overlays on the sim PC. If you changed a key in the start window, send yours instead.

| Icon | Action | Hotkey to send | What it does |
|---|---|---|---|
| `png/plan_a.png` | Plan A | Shift+[ | Locks Plan A. |
| `png/plan_b.png` | Plan B | Shift+- | Locks Plan B. |
| `png/plan_c.png` | Plan C | Shift+B | Locks Plan C. |
| `png/undercut.png` | Undercut | Shift+' | Locks the undercut plan. |
| `png/cover.png` | Cover | Ctrl+[ | Locks the cover plan. |
| `png/unlock.png` | Unlock the plan | Alt+' | Unlocks the locked plan. |
| `png/plans.png` | Read the plans out | `Shift+\` | Reads the plans out. |
| `png/repeat.png` | Say the last call again | `Ctrl+\` | Says the last call again. |
| `png/voice.png`, `png/voice_off.png` | Voice on or off | `Alt+\` | Turns the voice on or off. Use both for a two-state key. |
| `png/tyres.png` | Tyre report | Alt+8 | Says the tyre report. |
| `png/temps.png` | Track and air temperatures | Ctrl+' | Says the track and air temperatures. |
| `png/gaps.png` | Gaps now | Shift+G | Says the live gaps ahead and behind. |
| `png/pace.png` | Pace | Shift+D | Says your last lap, the last five average, your best lap and the pace against the car ahead. |
| `png/sectors.png` | Sector times | Shift+X | Says the last lap's sectors against your best ones, and the ideal lap. |
| `png/consistency.png` | Consistency | Shift+U | Says how far apart your last five clean laps were, and the sector that varies most. |
| `png/limits.png` | Track limits now | Shift+8 | Says your track limits points and where the penalty comes (Le Mans Ultimate). |

The punctuation keys are named as on a US keyboard: on another layout, press the key that
types that character. Keys you had saved before are kept; the start window's **Suggested keys**
button sets every key to the ones above. These Hotkey buttons were tested on a Stream Deck with
Le Mans Ultimate; on the keyboard, press the left Shift and Ctrl (the game's right Shift and right
Ctrl turn its on-screen display pages).

## Setting up a key

1. In the Stream Deck app, drag **System > Hotkey** onto a key.
2. Click the **Hotkey** box and press the key combination the race engineer uses for that
   action, for example Shift+[ for Plan A (the table above).
3. Click the picture beside the title, choose **Set from File**, and pick the icon from `png`.

The race engineer must be running on the same PC. By default the keys only work while the game
is in front.

## Changing the icons

The icons are made by `tools/make_streamdeck_icons.py`, which writes `svg/` and draws `png/`
with Microsoft Edge:

```
python tools/make_streamdeck_icons.py
```
