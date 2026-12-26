# video-face-retouch

[English](README.md)

给剪好的视频减轻笑纹和眼下纹，保留原有高光和小痣。在自己电脑上跑，只用 CPU。

## 使用前

- 修别人的脸，要先得到本人同意。
- 视频是 AI 生成的，按平台规则标注。

## 需要什么

- macOS 或 Linux。在 Apple 芯片（M4）的 macOS 和 x86-64 的 Linux 上测过，没测 Windows。
- Python 3.12。
- ffmpeg 5.1 或更新，带 libx264。Ubuntu 22.04 自带的是 4.4，太旧。
- 约 1 GB 磁盘空间。

## 安装

1. 拿到代码，进入目录。
2. 建虚拟环境，装依赖：

   ```
   python3.12 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```

   用 [uv](https://docs.astral.sh/uv/) 的话换成这两行：

   ```
   uv venv --python 3.12 .venv
   uv pip install -p .venv -r requirements.txt
   ```

3. 下载 4 个模型（约 60 MB），脚本会逐个校验 SHA-256：

   ```
   .venv/bin/python download_models.py
   ```

ffmpeg 不在 `PATH` 里时，用环境变量 `FFMPEG` 指定完整路径。

Linux 提示缺 `libGL.so.1` 时要装上它，Debian 或 Ubuntu 用 `sudo apt install libgl1 libglib2.0-0`。

用时参考（含自查）：9 秒、1080x1920、30 帧的视频跑重档，Apple M4 约 100 秒，32 线程的 AMD EPYC 服务器约 30 秒。

## 使用

```
./retouch 视频.mp4
```

结果放在原片旁边：

| 文件 | 内容 |
|---|---|
| `视频-retouch.mp4` | 修好的视频 |
| `视频-retouch-compare.jpg` | 6 帧修前修后对比 |
| `视频-retouch-frames.jpg` | 动作最大的 24 个连续帧 |
| `视频-retouch.json` | 记录：档位、跳过的时间段、自查数字 |

已有同名文件时自动编号，不覆盖。命令行提示是英文的。

### 三档

| 档位 | 参数 | 效果 |
|---|---|---|
| 轻 | `-l light` | 只减轻纹路，保留毛孔和痣 |
| 中（默认） | `-l medium` | 纹路大部分淡掉，保留一半毛孔和原有光泽 |
| 重 | `-l heavy` | 纹路基本去掉，这些位置的毛孔换成细颗粒，保留小痣。只适合纹路浅的脸 |

### 其他参数

| 参数 | 作用 |
|---|---|
| `--skip 2.0-3.5` | 这几秒不修，可写多次 |
| `-o 路径.mp4` | 指定输出文件 |
| `--no-qa` | 不出对比图，不做自查 |
| `-j 8` | 指定进程数 |
| `--crf 16` | H.264 画质，数字越小画质越好、文件越大 |

对比同一条视频的几个版本：

```
.venv/bin/python qa.py 出图.jpg 原片.mp4 轻.mp4 中.mp4 重.mp4 --at 1,3,5
```

## 原理

每一帧这样处理：

1. YuNet 找脸，MediaPipe 标 478 个点，并给出表情和头部角度。
2. MediaPipe 分割模型圈出头发、手和衣服，这些地方不修。
3. 圈出嘴两侧和眼下，把那里的明暗换成周围脸颊的平滑明暗，再叠细纹理。
4. 保住高光。修完的脸颊高光比原片弱时补回来。大笑且没有阳光直射时不补，因为那时的亮边多半是褶皱。
5. 护住下眼睑和睫毛，范围随表情和低头程度变。
6. 找小痣。一段里一直在脸上同一位置的小暗点才算痣。

不做全脸磨皮。

## 什么时候少修或不修

- 脸太小（宽度小于约 70–110 像素），所以远景少修或不修。
- 转头超过约 32–46 度，头太低或太仰。
- 画面糊、黑白或偏色。
- 手挡脸。
- 卡通或 CG 脸，整段跳过。

进出这些时间段时，力度用 8 帧渐变。原因和时间段会打印出来，也写在 `.json` 里。整条片没有能修的脸时，不生成新文件。

## 自查数字

- **flicker（帧间抖动）**：修后不应高于修前，但可能略升。有一条测试短片从 0.23 升到 0.25。
- **jumps（跳变）**：相邻两帧的修正量差多少。超过 20 算不合格，12–20 是提醒，请看那几帧。
- **face similarity（相似度）**：修前修后的脸比，1 是一样。测试视频重档是 0.78–0.79。

## 限制

- 整条片会重新编码（H.264，CRF 16），**C2PA 内容凭证会失效**，工具会提醒。声音原样复制。
- 纹路深的脸用重档，嘴两侧和眼下可能留下暗块或印子。我们试过 3 张纹路深的 AI 脸，都有这个问题。这类脸请用中档。
- 重档会让大笑时的脸颊比原片平。想自然一点用中档。
- 不支持 HDR。
- 输出是固定帧率，原片帧率不固定时也一样。
- 不处理额头纹、鼻侧阴影和浅色皱褶。重档的外眼角可能还留一点细纹。
- 只在眼睛以下找痣。很淡的斑可能被匀掉。每段最多保留 12 颗。
- 垂眼时下眼睑附近的短纹会留着，这是为了保住眼神。
- 眼睛特别大的真人可能被当成 CG 跳过。遇到误修用 `--skip`。
- 输出目录要支持硬链接，有些 exFAT 盘不支持。用 `-o` 写到别的盘。
- 只在少量视频上调过和看过，主角是同一个 AI 角色。没有核对不同肤色、年龄和性别。发布前请看对比图。

## 许可

本仓库代码用 [MIT 许可](LICENSE)。第三方模型和库的许可见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

模型文件不在仓库里，由 `download_models.py` 从发布方下载：

| 模型 | 许可 | 许可出处 | 用途 |
|---|---|---|---|
| MediaPipe Face Landmarker | Apache 2.0 | 模型卡：[找脸](https://storage.googleapis.com/mediapipe-assets/MediaPipe%20BlazeFace%20Model%20Card%20(Short%20Range).pdf)、[点位](https://storage.googleapis.com/mediapipe-assets/Model%20Card%20MediaPipe%20Face%20Mesh%20V2.pdf)、[表情](https://storage.googleapis.com/mediapipe-assets/Model%20Card%20Blendshape%20V2.pdf) | 点位、表情 |
| MediaPipe Selfie Multiclass | Apache 2.0 | [模型卡](https://storage.googleapis.com/mediapipe-assets/Model%20Card%20Multiclass%20Segmentation.pdf) | 头发、手、衣服 |
| YuNet（OpenCV Zoo） | MIT | [模型页](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) | 找脸 |
| SFace（OpenCV Zoo） | Apache 2.0 | [模型页](https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface) | 只用于自查 |

以上是发布方声明的许可，没有核对训练数据的来源和条款。[YuNet 的训练代码](https://github.com/ShiqiYu/libfacedetection.train)用的是 WIDER Face 数据集。商用前请自己核对。
