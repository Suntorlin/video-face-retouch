# video-face-retouch

[中文说明](README.zh-CN.md)

This tool reduces smile lines and under-eye lines in a finished video. It keeps the highlights and the small moles. It runs on your computer and uses the CPU only.

![Before and after at the medium level](docs/before-after.jpg)

Left: before. Right: after, at the default `medium` level. The person is AI-generated. The example is a 2-second clip made from one AI-generated image. It is not camera footage.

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

## Use the web page

```
./retouch-ui
```

The command opens a page in your browser. If the browser does not open, open the link that the terminal shows.

1. Choose a video.
2. Select the level. To skip a part of the video, open **Time ranges to skip** and add it.
3. Move the time slider, and then select **Preview this frame**. You see the frame before and after the retouch. You can change the level and see the result immediately.
4. Select **Retouch video**. You can cancel at any time.
5. Compare the two videos, and then download the result.

To stop the tool, press Ctrl+C in the terminal.

- **The preview can differ a little from the full result.** Moles and strength depend on the frames around a frame. The preview reads only 1 second before and after the frame. The command line and the page give the same full result.
- The server listens on 127.0.0.1 only, and it refuses requests from other sites. The video does not leave your computer. The page has no statistics, and it loads no fonts or scripts from other sites.
- The page works on a copy of the video in a private temporary folder. The tool deletes this folder when it stops. Download the result before you stop the tool.
- The tool keeps one result for each video. If you retouch again or open another video, the tool deletes the last result. It asks first if you did not download it.
- The copy and the result need disk space, about 2 times the size of the video. To use a different disk, set the `TMPDIR` environment variable.
- If the browser cannot play the original video, the page compares single frames.
- `--port 9000` sets the port. `--no-browser` does not open the browser.

## Use the command line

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

## Code structure

The command line and the web page call the same core. Neither has its own copy of the process.

```mermaid
flowchart TD
    A["retouch.py<br>command line"] --> C
    B["ui/server.py<br>local web page"] --> J["ui/job.py<br>one child process for each task"] --> C
    C["core.py<br>process(), preview()"] --> V["video.py<br>read and write"]
    C --> N["analyze.py<br>find faces"]
    C --> T["track.py<br>segments, strength, moles"]
    C --> F["fix.py<br>retouch"]
    C --> Q["qa.py<br>self-check"]
```

| File | Function |
|---|---|
| `retouch`, `retouch.py` | Reads the options of the command line and prints the result. |
| `retouch-ui`, `ui/server.py` | Runs the local web page: upload, tasks, download, security checks. |
| `ui/job.py` | Runs one preview or one full retouch, and reports the progress to the server. |
| `ui/static/` | The page: `index.html`, `style.css`, `app.js`, and `text.js` with the English and Chinese texts. |
| `core.py` | Processes a full video or previews one frame, with progress and cancel. |
| `video.py` | Reads and writes video with ffmpeg. |
| `analyze.py` | Finds the face, the landmarks, the hair, the hands and the clothes in each frame. |
| `track.py` | Joins the frames into segments, sets the strength of each frame, and finds the moles. |
| `fix.py` | Retouches one face in one frame. |
| `qa.py` | Makes the comparison images and the self-check values. |
| `download_models.py` | Downloads the 4 model files. |

To use the core in your own Python code:

```python
import core

if __name__ == '__main__':
    log = core.process('in.mp4', 'out.mp4', level='medium', skip=[(2.0, 3.5)],
                       progress=lambda stage, done, total: print(stage, done, total))
```

The `if` line is necessary, because the core starts worker processes. If the output file exists, `core.process()` raises `FileExistsError`.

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
- If the input file is damaged or incomplete, the output is shorter than the input. The tool shows a warning and writes it to the `.json` file.
- The tool does not support HDR video.
- The output has a constant frame rate, also when the input does not.
- The tool does not treat forehead lines, shadows beside the nose or light folds in the skin. At the `heavy` level, some fine lines can stay at the outer eye corners.
- It looks for moles only below the eyes. Very faint spots can disappear. It keeps a maximum of 12 moles per segment.
- When the person looks down, short lines near the lower eyelid stay. The tool keeps them to protect the look of the eyes.
- A real person with very large eyes can be identified as a CG face and skipped. If the tool retouches something that it must not retouch, use `--skip`.
- The output folder must support hard links. Some exFAT drives do not. Use `-o` to write to a different drive.
- We tuned and checked the tool on a small number of videos of one AI-generated character. We did not check it across skin tones, ages and genders. Look at the comparison images before you publish.

## Future plans

These functions are not available now:

- Process many videos in one run.
- More retouch functions, for example forehead lines.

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
