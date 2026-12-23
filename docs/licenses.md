# Open-source tools and AI models in ClipShift

ClipShift itself is [MIT-licensed](../LICENSE). It is built on the open-source projects below.
The AI models are downloaded on the first start (or when you switch on the feature that needs them),
never shipped inside the repository (except the two small ones that find faces and things in photos). The app shows the same list in **Settings → About & licenses**.

## AI models

| Model | By | License | Used for |
|---|---|---|---|
| [Whisper large-v3 / large-v3-turbo / medium / small / base](https://github.com/openai/whisper) | OpenAI | [MIT](https://github.com/openai/whisper/blob/main/LICENSE) | Speech recognition, the swear check, "Say clip it" |
| [Qwen 3.5](https://github.com/QwenLM) (4B / 9B, run with [Ollama](https://ollama.com)) | Qwen (Alibaba) | [Apache-2.0](https://www.apache.org/licenses/LICENSE-2.0) | Scores, titles and descriptions |
| [Omnilingual ASR 300M CTC v2](https://github.com/facebookresearch/omnilingual-asr) | Meta | [Apache-2.0](https://github.com/facebookresearch/omnilingual-asr/blob/main/LICENSE) | Exact word timing for bleeps |
| [Silero VAD](https://github.com/snakers4/silero-vad) | Silero Team | [MIT](https://github.com/snakers4/silero-vad/blob/master/LICENSE) | Hearing when you speak ("Say clip it") |
| [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) models | k2-fsa | [Apache-2.0](https://github.com/k2-fsa/sherpa-onnx/blob/master/LICENSE) | Laughter and shouting, voices |
| [YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) (shipped, 0.2 MB) | Shiqi Yu, OpenCV Zoo | [MIT](https://github.com/opencv/opencv_zoo/blob/main/models/face_detection_yunet/LICENSE) | Finding faces in photos |
| [NanoDet](https://github.com/opencv/opencv_zoo/tree/main/models/object_detection_nanodet) (shipped, 3.8 MB) | RangiLyu, OpenCV Zoo | [Apache-2.0](https://github.com/opencv/opencv_zoo/blob/main/models/object_detection_nanodet/LICENSE) | Finding people, animals and things in photos |
| [RapidOCR](https://github.com/RapidAI/RapidOCR) / [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) models | RapidAI / PaddlePaddle | Apache-2.0 | Reading the game screen |
| [Pocket TTS](https://huggingface.co/kyutai/pocket-tts) (optional) | Kyutai | [CC-BY-4.0](https://creativecommons.org/licenses/by/4.0/) | AI voice-over |
| [Z-Image-Turbo](https://huggingface.co/Tongyi-MAI/Z-Image-Turbo), [Qwen3-4B-Instruct-2507](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507), [FLUX.1 VAE](https://huggingface.co/black-forest-labs/FLUX.1-schnell) (optional) | Tongyi-MAI, Qwen, Black Forest Labs | [Apache-2.0](https://www.apache.org/licenses/LICENSE-2.0) | AI covers, run with [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp) (MIT) |

## Tools and libraries

| Project | License |
|---|---|
| [FFmpeg](https://ffmpeg.org) | LGPL / GPL ([legal](https://ffmpeg.org/legal.html)) |
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [mlx-whisper](https://github.com/ml-explore/mlx-examples) | MIT |
| [Ollama](https://github.com/ollama/ollama) | MIT |
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) | Unlicense |
| [FastAPI](https://github.com/fastapi/fastapi), [pywebview](https://github.com/r0x0r/pywebview) | MIT / BSD-3-Clause |
| [Playwright](https://github.com/microsoft/playwright-python) | Apache-2.0 |
| [NumPy](https://numpy.org), [SciPy](https://scipy.org), [librosa](https://librosa.org), [OpenCV](https://opencv.org), [psutil](https://github.com/giampaolo/psutil), [Pillow](https://python-pillow.org) | BSD / Apache-2.0 / MIT-CMU |
| [React](https://react.dev), [Vite](https://vite.dev) | MIT |
| [hunspell-tr](https://github.com/tdd-ai/hunspell-tr) (Turkish spelling) | [MPL-2.0](https://www.mozilla.org/en-US/MPL/2.0/) |

## Fonts and icons

| Project | License |
|---|---|
| [Archivo](https://github.com/Omnibus-Type/Archivo), [IBM Plex Mono](https://github.com/IBM/plex), [Anton](https://github.com/google/fonts/tree/main/ofl/anton), [Bebas Neue](https://github.com/google/fonts/tree/main/ofl/bebasneue), [Bangers](https://github.com/google/fonts/tree/main/ofl/bangers) | [OFL-1.1](https://openfontlicense.org) |
| [Phosphor Icons](https://phosphoricons.com) | [MIT](https://github.com/phosphor-icons/core/blob/main/LICENSE) |

Thank you to everyone behind these projects.
