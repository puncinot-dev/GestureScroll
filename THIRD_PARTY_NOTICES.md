# Third-party notices

The MIT licence in `LICENSE` covers GestureScroll's own code. The items below keep their own licences.

## Included in this repository

| File | What it is | Licence |
|---|---|---|
| `models/hand_landmarker.task` | MediaPipe Hand Landmarker by Google, unmodified | Apache License 2.0, full text in [licenses/Apache-2.0.txt](licenses/Apache-2.0.txt) |
| `models/pose_mlp.npz` | Small hand-pose classifier trained for this project on the hand landmarks of HaGRID v2 | HaGRID's own licence, see below. **Not MIT** |
| `assets/fonts/Poppins-*.ttf` | Poppins, Copyright 2020 The Poppins Project Authors (https://github.com/itfoundry/Poppins), unmodified | SIL Open Font License 1.1, full text in [assets/fonts/OFL.txt](assets/fonts/OFL.txt) |

### HaGRID

`models/pose_mlp.npz` was made from **HaGRID (HAnd Gesture Recognition Image Dataset)** by Alexander Kapitanov, Karina Kvanchiani, Alexander Nagaev, Roman Kraynov, Andrei Makhliarchuk and the other HaGRID authors: <https://github.com/hukenovs/hagrid>.

- Licence: "Public license with attribution and conditions reserved", a reworking of CC BY-SA 4.0: <https://github.com/hukenovs/hagrid/blob/master/license/en_us.pdf>. The dataset is provided as is, without warranties.
- Changes: the landmarks were normalised and augmented, and a neural network was trained on them (`tools/train_pose.py`). The file holds only the network's weights: no image, landmark or other data about any person in the dataset.
- `models/pose_mlp.npz` is shared under that same licence. If you redistribute or modify it, keep this attribution and the same licence.
- The HaGRID authors do not endorse this project.

## Installed separately by pip

Not included here; `pip` downloads them from PyPI with their own licences.

| Package | Licence |
|---|---|
| mediapipe 0.10.21 | Apache-2.0 |
| opencv-contrib-python | Apache-2.0 |
| pystray | LGPL-3.0 |
| Pillow | MIT-CMU |
| numpy | BSD-3-Clause |

They bring further dependencies, each with its own licence.

GestureScroll is an independent project, not affiliated with or endorsed by Google, Microsoft or the owners of any other name mentioned here. Trademarks belong to their owners.
