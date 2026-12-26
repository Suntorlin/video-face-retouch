# video-face-retouch

[中文说明](README.zh-CN.md)

This tool repairs AI-generated portraits, for example from GPT. It removes the "dirty" look, so the skin looks cleaner and more like the skin in a studio photo.

![Side-by-side close-up of an AI-generated stage photo, before and after the Clean level. The forehead and the cheek have less shine and less hard texture in the after image](docs/clean-stage.jpg)

Left: before. Right: after, at the default level for images, `clean`, at full strength. The person is AI-generated. The image is a crop in the original size.

The tool runs on your computer and uses the CPU only. It can also reduce smile lines and under-eye lines in a finished video. See [Videos](#videos).

![Animation of the web page: an AI-generated portrait opens, and the line moves to compare the image before and after](docs/demo.webp)

The web page: drop an image, drag the line to compare, change the strength, and download the result. The animation leaves out the waiting time, which was about 5 seconds for each image on an Apple M4. The persons are AI-generated.

## What the "dirty" look is

AI-generated portraits frequently have one or more of these problems:

- Oily shine on the forehead, the cheeks and the nose.
- Hard skin texture that looks like orange peel.
- Small white points in the skin.
- Color patches: red, yellow or gray.
- Uneven light and dark areas.

![Side-by-side close-up of an AI-generated night photo, before and after the Clean level. The bright rings and points on the forehead and the cheek are weaker in the after image](docs/clean-night.jpg)

Night photo with flash. The face is small in this image, so we enlarged both sides 2 times.

![Side-by-side close-up of an AI-generated studio portrait, before and after the Clean level. The cheek has less hard texture and a more even color in the after image](docs/clean-studio.jpg)

Studio portrait, a crop in the original size. Both persons are AI-generated. All 3 examples show the direct output of the tool at full strength.

We measured 5 portraits from GPT, before and after the `clean` level at full strength. The values are averages:

| Measurement | Before | After |
|---|---|---|
| Oily shine, as a part of the face area | 14.5% | 5.0% |
| Contrast of the hard skin texture | 100% | 66% (34% less) |

This is a small sample. We used the same 5 images during the development, so your result can be different. We made the measurements with our own script. "Face area" is the skin without the nose, the eyes and the mouth.

## A prompt and this tool

A prompt controls an image while the generator makes it. This tool changes an image that you already have. It does not generate the image again.

The tool changes only the surface of the skin. It does not change the shape of the face, the hair or the light in the scene.

## Before you use it

- Get the consent of the person in the image or video before you retouch their face.
- If the image or video is AI-generated, label it as the rules of your platform require. The tool does not do this for you.

## Requirements

- macOS or Linux. We tested macOS on Apple silicon (M4) and Linux on x86-64. We did not test Windows.
- Python 3.12.
- ffmpeg 5.1 or later, with libx264. The web page and videos need it. The command line does not need it for images. Ubuntu 22.04 supplies ffmpeg 4.4, which is too old.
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

## Images

### Web page

```
./retouch-ui
```

The command opens a page in your browser. If the browser does not open, open the link that the terminal shows.

1. Drop a PNG or JPEG image on the page.
2. Wait until the level **Clean** is ready. You can download it immediately. The page makes the other levels in the background and marks them **Not ready** until they are complete.
3. Drag the line to compare the image before and after. Select **100%** to look at the skin.
4. For a face with deep lines or a beard, select **Soft**. You can also set the strength with the slider.
5. Download the level that you want.

To stop the tool, press Ctrl+C in the terminal.

- The server listens on 127.0.0.1 only, and it refuses requests from other sites. Your files do not leave your computer. The page has no statistics, and it loads no fonts or scripts from other sites.
- The page works on a copy of the file in a private temporary folder. The tool removes this folder when it stops. Download the result before you stop the tool.
- To keep the temporary folder on a different disk, set the `TMPDIR` environment variable.
- `--port 9000` sets the port. `--no-browser` does not open the browser.

### Command line

```
./retouch photo.png
```

The tool writes `photo-retouch.png` next to the input. It does not overwrite files. If the name is in use, it adds a number. It finds the file type from the content, not from the name.

| Level | Option | Result |
|---|---|---|
| Clean (default for images) | `-l clean` | Reduces oily shine, hard skin texture and color patches. Keeps pores and moles. For images only. |
| Light | `-l light` | Reduces smile lines and under-eye lines only. Keeps pores and moles. |
| Medium | `-l medium` | Removes most of these lines. Keeps half of the pore texture there. |
| Heavy | `-l heavy` | Removes these lines almost fully. Use it only for faces with light lines. |

| Option | Function |
|---|---|
| `--strength 0.6` | Sets the strength of `clean`, from 0 to 1. The default is 1 (standard). 0.6 is soft: use it for faces with deep lines or a beard. |
| `--no-denoise` | Keeps grain, noise and JPEG blocks. Only for `clean`. See [Grain](#grain). |
| `--force-face` | Also retouches a face that looks like a cartoon or CG face to the tool. |
| `-o out.png` | Sets the output file. The format must be the same as the format of the input. |

### Grain

Film grain, noise and JPEG blocks can make the skin look dirty too. Before the level `clean`, the tool measures them. If they are strong, the tool removes them and tells you.

- The tool can remove film grain, color noise and the block edges of low-quality JPEG images.
- **The tool changes the full image in this step, not only the face.** If it changed only the face, the face and the background would not match. If the image has no strong grain, the tool does not do this step.
- To keep the grain, use `--no-denoise`. On the page, a switch appears below the strength if the tool found grain.
- The strength does not control this step. With `--strength 0`, the tool removes only the grain.
- Light, Medium and Heavy always use the original image and keep the grain.

Limits of this step:

- In an image with strong grain, faint moles and thin hair in dark areas can disappear.
- Sometimes a group of grains looks like a mole to the tool, and stays.
- The tool does not find grain with very large dots.

### Formats, size and time

- PNG in, PNG out. JPEG in, JPEG out (quality 97, no color subsampling).
- The tool supports 8-bit SDR images in RGB or gray. It refuses 16-bit, HDR, CMYK and animated images. It also refuses other formats, for example HEIC and WebP.
- The size in pixels does not change. The limit is 100 million pixels.
- In a PNG, the pixels outside the retouched areas do not change. This is not true if the tool removed grain, because that step changes the full image. The tool encodes a JPEG again, so all its pixels can change a little.

We measured the time on an Apple M4:

| Image | `clean`, command line | Web page, first level | Web page, all levels |
|---|---|---|---|
| 941x1672 | About 2 seconds | Not measured | About 3 seconds |
| 2305x4096 | About 7 seconds | About 8 seconds | About 25 seconds |
| 4502x8000 | About 50 seconds | Not measured | Not measured |

### AI marks and other metadata

The tool keeps the marks that say that AI made the image. It does not add a mark if the input has none.

| Data in the input | In the output |
|---|---|
| IPTC `DigitalSourceType` with an AI value, in the XMP or C2PA data | The same value, in the XMP data |
| AIGC label of the Chinese standard GB 45438-2025 | The same text in the same place |
| C2PA content credentials | A copy without changes. **It is not valid**, because the pixels are different. The tool shows a warning |
| Color profile, transparency, resolution (dpi) | Kept |
| Location, camera, prompt and all other EXIF, XMP and text data | Not kept |

- The C2PA data can contain a small copy of the original image.
- The guide [TC260-PG-20259A](https://www.tc260.org.cn/tc260/sjzn/202508/7227bfecdf344c14abc647fbbcf69edf/files/37774d2b3149456ba7179a81bc07d3d5.pdf) gives three places for the AIGC label. The tool reads these places: the XMP property `TC260:AIGC`, the EXIF field `UserComment`, and the PNG text chunk `AIGC`. It does not find a label in a different place.
- We tested the AIGC label with samples that we made. We did not test it with images from real platforms.

### Limits for images

- The tool does not work well on all AI-generated images. Compare the result with the original.
- **We tested only 10 images, all from GPT.** 5 are portraits in different scenes: stage, studio, night, window light and café. 3 are front portraits of faces with lines, and one of these faces has a beard. 2 have film grain. We did not check the tool systematically across skin tones, ages and genders.
- **At full strength, faces with deep lines or a beard can look like plastic.** The beard also becomes weaker. Use Soft (`--strength 0.6`) for these faces.
- The skin color can change a little. Compare it with the original.
- Large eyes can make a face look like a cartoon or CG face to the tool. Then the tool skips the face and tells you. If the person is realistic, use `--force-face`, or select **Retouch it anyway** on the page. At the levels Light, Medium and Heavy, strong grain can have the same effect.
- **The search for moles in one image makes errors.** The tool can take a different dark point for a mole and keep it. It can also miss a mole, and then the mole can fade.
- **Strong grain causes a loss of detail.** See [Grain](#grain).
- The tool skips small faces, faces that turn far to the side, and faces in black-and-white images.
- The strength does not decrease in an image that is not sharp.
- If a JPEG contains a second image, for example an HDR gain map, the output has the main image only.

## Videos

This tool reduces smile lines and under-eye lines in a finished video. It keeps the highlights and the small moles. The level `clean` is not available for videos.

![Side-by-side close-up of an AI-generated person, before and after medium retouching. The smile lines and under-eye lines are softer in the after image](docs/before-after.jpg)

Left: before. Right: after, at the default `medium` level. The person is AI-generated. The example is a 2-second clip made from one AI-generated image. It is not camera footage.

We measured the time for a 9-second video (1080x1920, 30 fps) at the `heavy` level. The time includes the self-check. An Apple M4 took about 100 seconds. A 32-thread AMD EPYC server took about 30 seconds.

### Web page for videos

Start `./retouch-ui` as for images.

1. Choose a video.
2. Select the level. To skip a part of the video, open **Time ranges to skip** and add it.
3. Move the time slider, and then select **Preview this frame**. You see the frame before and after the retouch. You can change the level and see the result immediately.
4. Select **Retouch video**. You can cancel at any time.
5. Compare the two videos, and then download the result.

- **The preview can differ a little from the full result.** Moles and strength depend on the frames around a frame. The preview reads only 1 second before and after the frame. The command line and the page give the same full result.
- The tool keeps one result for each video. If you retouch again or open another video, the tool removes the last result. It asks first if you did not download it.
- The copy and the result need disk space, about 2 times the size of the video.
- If the browser cannot play the original video, the page compares single frames.

### Command line for videos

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

#### Levels

| Level | Option | Result |
|---|---|---|
| Light | `-l light` | Reduces the lines only. Keeps pores and moles. |
| Medium (default) | `-l medium` | Removes most of the lines. Keeps half of the pore texture and the natural sheen. |
| Heavy | `-l heavy` | Removes the lines almost fully and replaces the pores there with fine grain. Keeps small moles. Use it only for faces with light lines. |

#### Other options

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

### When it does less or nothing

- The face is small (narrower than about 70 to 110 pixels), so wide shots get little or no retouch.
- The head turns more than about 32 to 46 degrees, or the head is too low or too high.
- The image is blurred, black-and-white, or in unusual colors.
- A hand covers the face.
- The face is a cartoon or CG face. The tool skips the full segment.

At the start and end of these ranges, the strength changes over 8 frames. The output and the `.json` file show each range and its reason. If the video has no face that the tool can retouch, the tool makes no new file.

### Self-check values

- **flicker**: the value after the retouch should not be higher than the value before it. A small increase is possible. On one test clip it went from 0.23 to 0.25.
- **jumps**: the change of the correction between two consecutive frames. A value above 20 is a fail. A value from 12 to 20 is a reminder to look at the frame.
- **face similarity**: compares the face before and after. 1 means the same face. The `heavy` level gave 0.78 to 0.79 on our test video.

### Limits for videos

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

## How it works

### The level clean

1. The tool measures the grain and the JPEG block edges. If they are strong, it removes them from the full image.
2. The tool finds the face, the landmarks, the hair and the clothes. It uses the same models as for videos.
3. It makes a mask of the facial skin. The eyes, the eyebrows, the lips, the nostrils and the hair are not in the mask.
4. It splits the skin into layers: fine texture, blotches, large light and dark areas, and color.
5. It reduces each layer by a different amount. It reduces the texture only where the texture is stronger than a normal level.
6. It compresses the highlights that are much brighter than the skin around them.
7. It puts the moles back.

It adds no noise. It does not change the average brightness of the face.

To remove grain, the tool learns the pattern of the grain in flat areas. Then it reduces the parts of the image that are not stronger than this pattern. It reduces less in hair and cloth.

### Light, medium and heavy

For each frame, the tool does these steps:

1. YuNet finds the faces. MediaPipe finds 478 face landmarks, the expression and the head angle.
2. A MediaPipe segmentation model finds hair, hands and clothes. The tool does not retouch these areas.
3. The tool marks the areas beside the mouth and below the eyes. It replaces their shading with the smooth shading of the cheek around them. Then it adds fine texture.
4. It protects the highlights. If a cheek highlight is weaker than before, the tool restores it. In a big smile without direct sun, it does not, because the bright edges there are usually creases.
5. It protects the lower eyelids and the eyelashes. The protected area changes with the expression and the head angle.
6. It finds the moles. A mole is a small dark point that stays in the same position on the face through a segment.

These levels do not smooth the skin of the full face.

In an image, there is only one frame. So the tool looks for small, round, dark points that are alone.

## Code structure

The command line and the web page call the same core. Neither has its own copy of the process.

```mermaid
flowchart TD
    A["retouch.py<br>command line"] --> C
    B["ui/server.py<br>local web page"] --> J["ui/job.py<br>one child process for each task"] --> C
    C["core.py<br>process(), preview()<br>process_image()"] --> V["video.py<br>read and write video"]
    C --> I["image.py<br>read and write images"]
    C --> N["analyze.py<br>find faces"]
    C --> T["track.py<br>segments, strength, moles"]
    C --> F["fix.py<br>retouch the lines"]
    C --> L["clean.py<br>clean the skin"]
    C --> Q["qa.py<br>self-check"]
```

| File | Function |
|---|---|
| `retouch`, `retouch.py` | Reads the options of the command line and prints the result. |
| `retouch-ui`, `ui/server.py` | Runs the local web page: upload, tasks, download, security checks. |
| `ui/job.py` | Runs one preview or one full retouch, and reports the progress to the server. |
| `ui/static/` | The page: `index.html`, `style.css`, `app.js`, and `text.js` with the English and Chinese texts. |
| `core.py` | Processes an image or a full video, or previews one frame, with progress and cancel. |
| `image.py` | Reads and writes PNG and JPEG images, and keeps the AI marks. |
| `video.py` | Reads and writes video with ffmpeg. |
| `analyze.py` | Finds the face, the landmarks, the hair, the hands and the clothes in each frame. |
| `track.py` | Joins the frames into segments, sets the strength of each frame, and finds the moles. |
| `fix.py` | Reduces the lines of one face in one frame. |
| `clean.py` | Removes grain from an image, and cleans the skin of one face. |
| `qa.py` | Makes the comparison images and the self-check values. |
| `download_models.py` | Downloads the 4 model files. |

To use the core in your own Python code:

```python
import core

if __name__ == '__main__':
    core.process_image('in.png', 'out.png', level='clean', options={'strength': 0.6})
    log = core.process('in.mp4', 'out.mp4', level='medium', skip=[(2.0, 3.5)],
                       progress=lambda stage, done, total: print(stage, done, total))
```

The `if` line is necessary, because the core starts worker processes. If the output file exists, `core.process()` and `core.process_image()` raise `FileExistsError`.

## Future plans

These functions are not available now:

- Process many files in one run.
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
