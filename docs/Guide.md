# GestureScroll: guide

Scroll, switch apps and set the volume with your hand in front of the webcam. It works **without internet** and saves no images.

## Turning it on and off

- **Everything is in one window**, with five pages: *Live* (webcam, on/off, pause), *Gestures*, *Calibrate*, *Guide*, *Settings*. Open it by double-clicking `GestureScroll.pyw` or by double-clicking the icon near the clock.
- If you close the window, GestureScroll keeps running near the clock. To really close it: right-click the icon, *Quit*.
- If you ran `install_autostart.ps1`, it starts with Windows without opening the window: you only see the icon (perhaps under the ^ arrow). The dot on the icon is the state: green = on, yellow = paused, orange = webcam lost, grey = off (the webcam is closed).
- **Ctrl+Alt+S** turns it on and off. So do the *Turn on / Turn off* button and *Gestures on* in the icon's menu. If GestureScroll is already running, opening `GestureScroll.pyw` again shows the window and turns the gestures on.
- **Ctrl+Alt+P** pauses and resumes: the webcam stays on, but no gesture does anything.

## The gestures

Keep your hand comfortable, as when you read, with the **wrist a little above the bottom edge** of the picture.

| Gesture | What it does | By default |
|---|---|---|
| **Fist**, held | scrolls **up** as long as you hold it, speeding up gently | on |
| **Index and middle finger raised**, held | scrolls **down** as long as you hold them | on |
| **Beckon** with index and middle finger (bend and reopen them, like "come here") | moves down a bit | on |
| Open hand, **swipe right** | next app (Alt+Tab) | on |
| Open hand, **swipe left** | previous app | on |
| Open hand, swipe up | task view (Win+Tab) | off |
| Open hand, swipe down | show the desktop (Win+D) | off |
| **Thumb up / down**, held | volume up / down: one step at once, then one every 0.3 s (at most 10) | on |
| **T with both hands** (time-out), held for a moment | pause / resume | on |
| Thumb and index pinch that spreads / closes, one hand | zoom in / out (Ctrl+wheel) | off |

- It scrolls the window you were working in (PDF, browser…), not GestureScroll's own.
- A single swipe takes you to the previous app. To go further back in the list, swipe again within a second and a half: while the Windows app switcher is showing, each swipe right moves the selection forward and each swipe left moves it back. When you stop, Windows switches to the chosen app.
- For **thumb up** point the thumb almost straight up: tilted sideways, the gesture stops after a few steps. The same goes for **thumb down**.
- A still open hand does **not** pause: use the T or Ctrl+Alt+P.
- Gestures that are off can be turned on in the *Gestures* page, at once.

## The panel at the bottom right

| You see | It means |
|---|---|
| **On**, green | on, gestures work |
| **Paused**, yellow | paused: T or Ctrl+Alt+P to resume |
| **Off**, grey | just turned off (then the panel disappears) |
| **Webcam lost, retrying…**, orange | the webcam is not responding: it retries by itself, less and less often |
| Hand seen / Hand not seen | whether your hand is in the picture |
| a drawn hand with a ring | the gesture being recognised: it starts when the ring is full |
| Scrolling up, Next app, Volume down… | the last action (stays for a second) |
| **raise your hand a little** | the wrist is on the bottom edge of the picture, or the hand often disappears: raise it a few centimetres |

You can hide the panel in *Settings*, where you also choose the **language** (English or Italian, at once). In the *Live* page the dashed line shows where to keep your wrist (above it). Double-click the picture for full screen; double-click again or press Esc to leave.

## Calibration (only when you want it)

If a gesture works badly, open the *Calibrate* page and press **Start**. It never starts by itself.

- It takes about **4-5 minutes**. Gestures are off meanwhile and come back when you finish or cancel.
- It first checks the framing, then asks for one thing at a time: normal reading, fist, two fingers up, beckon, thumb up and down, swipes right and left, T, pinch, and reading again. Between steps you have a few seconds to read and rest your hand.
- If your hand was hardly seen in a step (less than 70%), you can **redo it** or go on.
- At the end you see the result of each gesture: **Passed**, **Redo** or **Not tested**. *Use this one* turns on only the gestures that passed (those not tested stay as they were); *Keep the previous one* changes nothing.
- To go back: copy `data/profile.prev.json` over `data/profile.json`. For the factory settings, delete `data/profile.json`.

## If something goes wrong

| Problem | What to do |
|---|---|
| Nothing happens | Look at the panel: if it is off press Ctrl+Alt+S, if it is paused press Ctrl+Alt+P. Check that the gesture is on in the *Gestures* page. |
| "hand not seen" or "raise your hand a little" | Raise your hand a few centimetres: the wrist must stay above the dashed line. More light helps. |
| It scrolls by itself while you read | Turn off *Scroll* or *Beckon* in the *Gestures* page, or calibrate again. |
| It changes app by itself | Turn off *Next app* and *Previous app* in the *Gestures* page. |
| It stays paused | You made a T without meaning to: Ctrl+Alt+P, or the T again. |
| "Webcam lost, retrying…" | Another app is using the webcam (Teams, Zoom, Camera): close it, GestureScroll retries by itself. After 2 minutes you get a notice. |
| The shortcut does not work | Another program already uses it: change it in `config.json` (`hotkey`, `pause_hotkey`) and restart. |
| The calibration stops | Close the apps that use the webcam and press *Start* again. |
| Volume or zoom are too sensitive | Turn them off in the *Gestures* page. |

Log: `logs/gesturescroll.log`. The choices of the *Settings* page and the shortcuts are in `config.json`; gestures and thresholds are in `data/profile.json`. The hand in `config.json` counts until you calibrate: from then on the calibrated one in `data/profile.json` does.
