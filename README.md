# video-face-retouch

[中文说明](README.zh-CN.md)

This tool reduces smile lines and under-eye lines in a finished video. It keeps the highlights and the small moles. It runs on your computer and uses the CPU only.

## Before you use it

- Get the consent of the person in the video before you retouch their face.
- If the video is AI-generated, label it as the rules of your platform require.

## Requirements

- macOS or Linux. We tested macOS on Apple silicon (M4) and Linux on x86-64. We did not test Windows.
- Python 3.12.
- ffmpeg 5.1 or later, with libx264. Ubuntu 22.04 supplies ffmpeg 4.4, which is too old.
- About 1 GB of disk space.

## Install

1. Get the code and open its folder.
2. Make a virtual environment and install the packages:

   ```
   python3.12 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```

   If you use [uv](https://docs.astral.sh/uv/), run these commands instead:

   ```
   uv venv --python 3.12 .venv
   uv pip install -p .venv -r requirements.txt
   ```

3. Download the 4 model files (about 60 MB). The script checks the SHA-256 of each file:

   ```
   .venv/bin/python download_models.py
   ```

If ffmpeg is not on your `PATH`, set the `FFMPEG` environment variable to its full path.

If Linux reports that `libGL.so.1` is missing, install it. On Debian or Ubuntu, run `sudo apt install libgl1 libglib2.0-0`.

We measured the time for a 9-second video (1080x1920, 30 fps) at the `heavy` level. The time includes the self-check. An Apple M4 took about 100 seconds. A 32-thread AMD EPYC server took about 30 seconds.

## Use

```
./retouch video.mp4
```

The tool writes these files next to the input:

| File | Content |
|---|---|
| `video-retouch.mp4` | The retouched video |
| `video-retouch-compare.jpg` | Six frames, before and after |
| `video-retouch-frames.jpg` | The 24 consecutive frames with the most motion |
| `video-retouch.json` | A log: settings, skipped time ranges, self-check values |

The tool does not overwrite files. If the name is in use, it adds a number.

### Levels

| Level | Option | Result |
|---|---|---|
| Light | `-l light` | Reduces the lines only. Keeps pores and moles. |
| Medium (default) | `-l medium` | Removes most of the lines. Keeps half of the pore texture and the natural sheen. |
| Heavy | `-l heavy` | Removes the lines almost fully and replaces the pores there with fine grain. Keeps small moles. Use it only for faces with light lines. |

### Other options

| Option | Function |
|---|---|
| `--skip 2.0-3.5` | Does not retouch this time range (seconds). You can use it more than once. |
| `-o out.mp4` | Sets the output file. |
| `--no-qa` | Does not make the comparison images and the self-check. |
| `-j 8` | Sets the number of worker processes. |
| `--crf 16` | Sets the H.264 quality. A lower value gives better quality and a larger file. |

To compare several versions of one video:

```
.venv/bin/python qa.py out.jpg original.mp4 light.mp4 medium.mp4 heavy.mp4 --at 1,3,5
```

## How it works

For each frame, the tool does these steps:

1. YuNet finds the faces. MediaPipe finds 478 face landmarks, the expression and the head angle.
2. A MediaPipe segmentation model finds hair, hands and clothes. The tool does not retouch these areas.
3. The tool marks the areas beside the mouth and below the eyes. It replaces their shading with the smooth shading of the cheek around them. Then it adds fine texture.
4. It protects the highlights. If a cheek highlight is weaker than before, the tool restores it. In a big smile without direct sun, it does not, because the bright edges there are usually creases.
5. It protects the lower eyelids and the eyelashes. The protected area changes with the expression and the head angle.
6. It finds the moles. A mole is a small dark point that stays in the same position on the face through a segment.

The tool does not smooth the skin of the full face.

## When it does less or nothing

- The face is small (narrower than about 70 to 110 pixels), so wide shots get little or no retouch.
- The head turns more than about 32 to 46 degrees, or the head is too low or too high.
- The image is blurred, black-and-white, or in unusual colors.
- A hand covers the face.
- The face is a cartoon or CG face. The tool skips the full segment.

At the start and end of these ranges, the strength changes over 8 frames. The output and the `.json` file show each range and its reason. If the video has no face that the tool can retouch, the tool makes no new file.

## Self-check values

- **flicker**: the value after the retouch should not be higher than the value before it. A small increase is possible. On one test clip it went from 0.23 to 0.25.
- **jumps**: the change of the correction between two consecutive frames. A value above 20 is a fail. A value from 12 to 20 is a reminder to look at the frame.
- **face similarity**: compares the face before and after. 1 means the same face. The `heavy` level gave 0.78 to 0.79 on our test video.

## Limits

- The tool encodes the video again (H.264, CRF 16). **This makes C2PA content credentials invalid.** The tool shows a warning. It copies the audio without changes.
- At the `heavy` level, deep lines can leave dark patches or marks beside the mouth and below the eyes. We saw this on all 3 AI-generated faces with deep lines that we tried. Use `medium` for these faces.
- At the `heavy` level, the cheeks can look flatter than the original in a big smile. Use `medium` for a more natural result.
- The tool does not support HDR video.
- The output has a constant frame rate, also when the input does not.
- The tool does not treat forehead lines, shadows beside the nose or light folds in the skin. At the `heavy` level, some fine lines can stay at the outer eye corners.
- It looks for moles only below the eyes. Very faint spots can disappear. It keeps a maximum of 12 moles per segment.
- When the person looks down, short lines near the lower eyelid stay. The tool keeps them to protect the look of the eyes.
- A real person with very large eyes can be identified as a CG face and skipped. If the tool retouches something that it must not retouch, use `--skip`.
- The output folder must support hard links. Some exFAT drives do not. Use `-o` to write to a different drive.
- We tuned and checked the tool on a small number of videos of one AI-generated character. We did not check it across skin tones, ages and genders. Look at the comparison images before you publish.

## License

The code in this repository has the [MIT license](LICENSE). For the licenses of third-party models and libraries, see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

The model files are not in this repository. `download_models.py` gets them from their publishers:

| Model | License | Source of the license | Used for |
|---|---|---|---|
| MediaPipe Face Landmarker | Apache 2.0 | Model cards: [face detector](https://storage.googleapis.com/mediapipe-assets/MediaPipe%20BlazeFace%20Model%20Card%20(Short%20Range).pdf), [face mesh](https://storage.googleapis.com/mediapipe-assets/Model%20Card%20MediaPipe%20Face%20Mesh%20V2.pdf), [blendshapes](https://storage.googleapis.com/mediapipe-assets/Model%20Card%20Blendshape%20V2.pdf) | Landmarks, expression |
| MediaPipe Selfie Multiclass | Apache 2.0 | [Model card](https://storage.googleapis.com/mediapipe-assets/Model%20Card%20Multiclass%20Segmentation.pdf) | Hair, hands, clothes |
| YuNet (OpenCV Zoo) | MIT | [Model page](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) | Face detection |
| SFace (OpenCV Zoo) | Apache 2.0 | [Model page](https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface) | Self-check only |

These are the licenses that the publishers state. We did not check the source of the training data or its terms. The [YuNet training code](https://github.com/ShiqiYu/libfacedetection.train) uses the WIDER Face dataset. If you use the tool commercially, do your own check.
