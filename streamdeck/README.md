# Stream Deck icons

One icon for each plan key. They're 144 x 144 PNGs, the size a Stream Deck key takes; the
Stream Deck app scales them down for smaller keys.

| Icon | Key | What it does |
|---|---|---|
| `png/plan_a.png`, `plan_b.png`, `plan_c.png` | Plan A, B, C (Shift+A, Shift+B, Shift+C) | Locks that plan. |
| `png/undercut.png` | Undercut | Locks the undercut plan. |
| `png/cover.png` | Cover | Locks the cover plan. |
| `png/unlock.png` | Unlock the plan | Unlocks the locked plan. |
| `png/plans.png` | Read the plans out | Reads the plans out. |
| `png/repeat.png` | Say the last call again | Says the last call again. |
| `png/voice.png`, `png/voice_off.png` | Voice on or off | Turns the voice on or off. Use both for a two-state key. |
| `png/tyres.png` | Tyre report | Says the tyre report. |
| `png/temps.png` | Track and air temperatures | Says the track and air temperatures. |
| `png/gaps.png` | Gaps now (coming in the next version) | Says the live gaps ahead and behind. |

Plan A, B and C have their keys set already. Set the others in the start window first
(Keys and Stream Deck).

## Setting up a key

1. In the Stream Deck app, drag **System > Hotkey** onto a key.
2. Click the **Hotkey** box and press the key combination the race engineer uses for that
   action, for example Shift+A.
3. Click the picture beside the title, choose **Set from File**, and pick the icon from `png`.

The race engineer must be running on the same PC. By default the keys only work while the game
is in front.

## Changing the icons

The icons are made by `tools/make_streamdeck_icons.py`, which writes `svg/` and draws `png/`
with Microsoft Edge:

```
python tools/make_streamdeck_icons.py
```
