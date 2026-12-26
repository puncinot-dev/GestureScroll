<p align="center"><img src="assets/icon.png" width="120" alt="GestureScroll icon"></p>

# GestureScroll

**Scroll PDFs and web pages, set the volume and pause, with your hand in front of an ordinary webcam.** For Windows, free, and it works entirely offline.

Made for reading away from the keyboard: leaning back with a long PDF, cooking with a recipe open, taking notes on paper.

![The Live page: the hand is drawn over the webcam picture](docs/images/live.png)

*Picture made with a synthetic hand on a plain background.*

> **Status: early version.** Built and tested on one laptop, mostly with one person's right hand. Scrolling, volume and pause work well there; other gestures are still unreliable. See [Known issues](#known-issues).

## What it does

| Gesture | Action | How well it works |
|---|---|---|
| **Fist**, held | Scrolls up, speeding up gently | Good |
| **Index and middle finger raised**, held | Scrolls down | Good |
| **Thumb up / down**, held | Volume up / down | Good |
| **T with both hands** | Pauses and resumes the gestures | Good |
| **Beckon** (bend and reopen two fingers) | Scrolls down a bit | Experimental: can fire by itself |
| **Open hand, swipe right / left** | Next / previous app (Alt+Tab) | Experimental: often missed |
| Open hand, swipe up / down | Task view / desktop | Experimental, off by default |
| Thumb-index pinch | Zoom | Experimental, off by default |

`Ctrl+Alt+S` turns it on and off, `Ctrl+Alt+P` pauses. Every gesture can be switched off by itself.

![The Gestures page: one card per gesture](docs/images/gestures.png)

*In this picture only the gestures that work well are switched on.*

## What makes it different

- **Offline by design.** No account, no cloud, no updates checked. See [Privacy](#privacy).
- **Made for reading, not for replacing the mouse.** Few gestures, held comfortably, instead of moving a pointer in the air.
- **It scrolls the window you were working in**, even when another window of GestureScroll is in front.
- **Gestures don't fight each other.** One component decides which gesture wins, so closing your hand after scrolling should not also change the volume.
- **It can learn your hand.** A guided calibration (about 5 minutes) sets the thresholds on your movements and tells you which gestures passed.
- **It shows what it sees.** A small panel tells you the state, the gesture and the last action.
- **English and Italian**, switched from the settings.

## System requirements

| | Minimum | Recommended |
|---|---|---|
| **OS** | Windows 10 64-bit (*not tested*) | Windows 11 64-bit |
| **Processor** | 4-core Intel or AMD, 64-bit | Recent 6-thread processor, as fast as an Intel Core 5 320 or better |
| **Memory** | 4 GB RAM | 8 GB RAM |
| **Graphics** | Any: the graphics card is not used | Any |
| **Webcam** | 640x360, 15 frames per second | **A steady 30 frames per second in your usual light** |
| **Storage** | 1 GB | 1 GB |
| **Software** | Python 3.12, 64-bit | Python 3.12, 64-bit |
| **Network** | Only to install | Only to install |

Only the development laptop has been measured (Windows 11, Intel Core 5 320, 16 GB). The minimum column is an estimate. macOS, Linux and Windows on ARM are not supported.

### How much it weighs on the computer

Approximate figures from that laptop, at 30 frames per second, using recorded videos of hands:

| | Processor | Memory |
|---|---|---|
| Off (icon near the clock, webcam closed) | about 0% | about 140 MB |
| On, no hand in view | about 9% of the total (half of one core) | about 185 MB |
| On, hand in view | **about 15% of the total (90% of one core)** | about 200 MB |

- The fans may start, and on battery it will shorten the battery life. Turn it off with `Ctrl+Alt+S` when you are not using it.
- The delay from the picture to the recognised hand is typically about 30 ms. Some gestures then wait a moment on purpose, to avoid mistakes.
- With the window open on the *Live* page it costs a little more: close the window, the gestures keep working.

### Which webcam

- **Frame rate matters more than resolution.** The picture is analysed at 640x360, so a 4K webcam does not help by itself.
- **Look for a true 30 frames per second indoors.** Many laptop webcams drop to about 15 when the light is low: the picture blurs and quick movements, above all swipes, are lost.
- **60 frames per second brings no benefit in this version.** GestureScroll asks the webcam for 30, and the test laptop could analyse only about 31 per second. A 60 fps webcam can still be a good one, because of its sensor.
- **Light comes first.** A lamp in front of you often helps more than a new webcam.

## Tips for good recognition

1. Keep your **wrist above the dashed line** on the *Live* page. A hand cut by the bottom edge is the most common problem. Tilt the screen if needed.
2. Put the light **in front of you**, not a window behind you.
3. For volume, point the thumb **straight** up or down.
4. Swipe firmly but not too fast, keeping the hand inside the picture.
5. Gloves, objects in the hand and large jewellery make recognition worse.
6. If a gesture fires by itself, **switch it off** or run the calibration.
7. Rest your arm. If your hand or shoulder hurts, stop.

## Installation

You need Windows and [Python 3.12](https://www.python.org/downloads/) (64-bit). Newer Python versions may not work with the pinned MediaPipe. Download this repository, open PowerShell in its folder and run:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Then double-click `GestureScroll.pyw`. Press *Turn on*, and try with a PDF open.

Optional, to start it with Windows (icon only, webcam off):

```powershell
powershell -ExecutionPolicy Bypass -File install_autostart.ps1
```

**To uninstall:** quit from the icon's menu, delete the `GestureScroll` shortcut from the Startup folder (`shell:startup`) if you made it, and delete this folder.

Full guide: [English](docs/Guide.md), [Italiano](docs/Guida.md).

## Privacy

- **Webcam pictures are never saved or sent.** They stay in memory and are replaced by the next one.
- **The webcam is closed when GestureScroll is off**, and stays off when it starts with Windows.
- **Network access is blocked inside the program**: Python's connection functions are disabled at start (`gesturescroll/offline.py`). That does not cover native libraries, so MediaPipe is pinned to 0.10.21, a version checked to make no connections; with any other version the webcam does not start. For full certainty, block the program in your firewall too.
- **Some data stays on your computer:**
  - `data/` holds your settings per gesture and, if you calibrate, the positions of 21 points of your hand over time. No pictures.
  - `logs/` holds technical messages, which **can include the titles of the windows you scroll**, such as a file name. Check them before sharing a log.
- To erase everything, delete the `data` and `logs` folders.
- GestureScroll recognises poses, not people: it does no face or identity recognition.

## Known issues

- **Swipes are unreliable.** The hand is often lost during a fast movement. In the last calibration on the development laptop, a right swipe was never recognised in 3 tries and a left swipe once in 3. If they bother you, switch them off: they are on by default.
- **Beckon can fire by itself** during normal movements. Switch it off if the page jumps.
- **One-hand zoom** was not recognised in our tests. It is off by default.
- **Swipe up and down** have hardly been tested. They are off by default.
- **Left hand and "both hands"** can be chosen but have hardly been tested. Results may also vary with skin tone, hand shape, light and background: reports are welcome.
- **Thumb gestures stop** if the thumb is tilted sideways. The **T** can be missed if the hands are tilted: use `Ctrl+Alt+P`.
- **Only one program at a time can use some webcams**: it may not work during a video call.
- **Programs running as administrator** may ignore the gestures.
- Shortcuts can be changed only in `config.json`. Log messages and the developer recorder (`Registra.pyw`) are in Italian.
- There is no installer or `.exe` yet.

Don't use it where a wrong or missed action could cause harm, such as controlling machines or medical devices.

## For developers

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -t .
```

The tests that replay real recordings are skipped: those recordings are personal and are not published. To see the decisions without acting on any window, quit the running copy and use `GestureScroll.pyw --dry-run`.

When you open an issue, include your Windows version, processor, webcam and light conditions. Please don't attach pictures of yourself, and check logs for private window titles.

## Licence

The code is under the [MIT licence](LICENSE). The hand model, the pose model and the font have their own licences, listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). In particular, `models/pose_mlp.npz` is **not** MIT: it derives from the HaGRID dataset and keeps its share-alike licence.
