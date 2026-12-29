# dafiyu-engine

一个只做语音的本地引擎：把文本变成声音，把声音送到扬声器，把当前读到的句子送到鲸鱼挂件的字幕流。

它和插件共同组成 **dsh-dafiyu-voice**，但边界只有一条：插件负责 Harness 界面和 `speak` 工具，**所有会变重的东西都在这个 `engine/` 文件夹里**：

```text
engine/
  src/              Python 引擎代码（脚本都在 src）
  docs/                    引擎文档
  models/adapters/         模型适配器（每个模型一个文件，src 不感知具体模型）
  models/gpt-sovits/       GPT-SoVITS 源码 + 底模（需自行准备，可指向已有安装）
  voices/<id>/             可移植音色包：参考音频、微调权重、数据集
  config.json              引擎配置（插件也会写这里）
  out/ logs/ work/         生成物
```

`src/` 只放代码和脚本；模型、音色、测试、文档、配置和生成物都在 `src/` 外面。

没有外部 studio，也没有单独的 release 目录。**一个 voice 文件夹就是一次 release**：复制到另一个 `engine/voices/` 下，引擎立刻能选它。

音色不需要注册：`voices/*/voice.json` 会被自动发现。`voices/master/` 是默认音色——`config.json` 里的 `voice` 留空、或写的 id 已经不存在时，引擎自动用 master；连 master 都没有时才退回任意一个已安装音色。所以搬走、改名一个音色文件夹不会让引擎起不来。

`lang=auto` 时，中、日、英文分别选择参考音和发音规则。例如 `Hello！我是大肥鱼，仕事、頑張ろう！` 会走 `en → zh → ja` 三段。

较长的分句独立合成和检查。GPT-SoVITS 计算发声时长时排除首尾静音，限制长停顿计入的时长。过短时改用常规解码，必要时拆段或切换到底模 GPT，保留所选 SoVITS 音色。前段未通过检查时会报告失败位置，不跳到下一段。

频繁重试时，先核对音色清单中的参考录音和逐字稿。录音应在完整词句处结束，逐字稿要覆盖实际说出的全部内容。改用对齐的片段时请另存 WAV，更新该语言的 `audio` 和 `text`，保留原始录音。

## 文档

- [ARCHITECTURE.md](docs/ARCHITECTURE.md)：plugin / engine / voice 的兼容契约与配置分层
- [VOICE_CLONING.md](docs/VOICE_CLONING.md)：克隆、零样本、微调、可移植音色
- [ADDING_A_MODEL.md](docs/ADDING_A_MODEL.md)：适配器、`OPTIONS`、独立解释器、训练
- [MODELS.md](docs/MODELS.md)：流行 TTS 与选型

## 概念

| 名字 | 指什么 | 在哪里 |
| --- | --- | --- |
| engine | 这份 Python 代码与共享后端，负责推理、播放、字幕、训练 | `engine/src/`、`engine/models/` |
| voice | 一个声音的数据：参考片段、逐字稿、可选微调权重、可选数据集 | `engine/voices/<id>/` |
| master | 默认音色：没有任何 voice 被选中时使用 | `engine/voices/master/` |
| 零样本 | 只给参考片段和逐字稿，不训练，立刻能说 | `refs/` |
| 微调 | 用该声音的数据训练 GPT/SoVITS 权重，音色更稳 | `weights/<version>/` |
| 可移植音色 | 整个 `voices/<id>/` 压成 zip，换机器直接可用 | `src export-voice` |

## 安装

需要 Python 3.10–3.12。引擎自身依赖 `numpy`、`soundfile`；真正合成还需要一套带 torch 的 GPT-SoVITS 推理环境，训练额外需要 `pyyaml`。已有环境可以直接复用：

```powershell
cd engine
$py = "C:\path\to\python.exe"
& $py -m src --version
```

从零建环境时，先安装本引擎，再按 GPT-SoVITS 上游文档装 torch：

```powershell
cd engine
python -m venv .venv
.\.venv\Scripts\python -m pip install -e .
```
仓库不包含 GPT-SoVITS 模型树。按上游说明准备一份可推理安装，放到 `engine/models/gpt-sovits`；如果别处已有一套安装，也可以改成目录联接，避免重复占用空间：

```powershell
New-Item -ItemType Junction -Path engine\models\gpt-sovits `
  -Target C:\path\to\gpt-sovits
```

后端目录至少要包含：

```text
gpt-sovits/
  GPT_SoVITS/
    pretrained_models/        底模（V5：gsv-v5-pretrained/s2Gv5turbo.pth、vocoder.pth、s1v3.ckpt）
                              chinese-hubert-base、chinese-roberta-wwm-ext-large
    configs/                  s2.json、s1longer-v2.yaml
    prepare_datasets/         1-get-text.py ...
  GPT_weights_v5turbo/        微调产出的 GPT 权重（v2 时是 GPT_weights_v2）
  SoVITS_weights_v5turbo/     微调产出的 SoVITS LoRA（v2 时是 SoVITS_weights_v2）
```

`config.json` 的 `version` 默认 `v5turbo`，可设 `v2`。V5 Turbo 输出 48 kHz，`steps` 默认 4；训练使用 `s2_train_v3_lora.py`，产物在 `voices/<id>/weights/v5turbo/`。v2 权重不能当作 V5 权重加载。

## 模型适配器

`src/` 是公共区：协议、配置、播放、字幕、分句、音色目录。任何具体模型都放在 `models/adapters/<name>.py`，由 `src/backends` 在运行时发现：

```text
models/adapters/
  gpt_sovits.py      GPT-SoVITS：零样本 + 微调，支持 train
  f5.py              F5-TTS：零样本，推理跑在独立解释器
  _f5_tts_worker.py  私有 worker，不会被当成适配器
```

适配器至少暴露 `NAME`、`TITLE`、`BACKEND` 和 `render()`，可选 `check_voice()`、`prepare()` / `fit()`。新增模型不需要改 `src/`。完整契约见 [ADDING_A_MODEL.md](docs/ADDING_A_MODEL.md)。

### 模型参数跟着模型走

模型自己的可调项由适配器的 `OPTIONS` 声明，不要加进全局 `config.json`：

```python
OPTIONS = [
    {"key": "steps", "label": "采样步数", "type": "int",
     "default": 16, "min": 4, "max": 64},
]
```

- schema 在 `<name>.py`；
- 值在 `models/adapters/<name>.json`；
- 插件根据 `status.model_options.schema` 自动渲染；
- 引擎把值作为 `options` 传进适配器，文件 mtime 参与 backend 缓存键。

所以切换 `gpt-sovits` / `f5-tts` 时，侧边栏的「模型选项」会整组替换；全局层只保留 `voice`、`backend`、`model`、`device`、端口、播放、语速和断句。

### 三层配置

| 层 | 文件 | 内容 |
| --- | --- | --- |
| 全局 | `engine/config.json` | 音色、适配器、设备、端口、播放、语速、断句 |
| 模型 | `engine/models/adapters/<name>.json` | 采样步数、CFG、NFE 等 |
| 音色 | `engine/voices/<id>/voice.json` | 参考音频、逐字稿、微调权重 |

架构与协议细节见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

F5-TTS 可以这样试：

```powershell
# config.json
#   "backend": "f5-tts"
#   "backend_python": "C:\\path\\to\\f5-python.exe"
#   "backend_root": "C:\\path\\to\\hf-cache"
#   "model": "pretrained"
& $py -m src say "你好，这是 F5 适配器。"
```

F5 的 `backend_root` 是 HuggingFace 缓存根；GPT-SoVITS 的 `backend_root` 是模型树。两者由各自适配器解释，`src/` 不关心。

## 三步开始

```powershell
cd engine
$py = "C:\path\to\python.exe"

# 1. 初始化目录与 config.json
& $py -m src --engine . init

# 2. 装一个零样本音色：一段干净参考音频 + 逐字稿
& $py -m src import-voice myvoice `
  --name "我的音色" `
  --sample zh C:\clips\ref_zh.wav "参考音频里说的那句话"

# 3. 说一句
& $py -m src say "你好。"
```

想要更贴近原声，再用同一份数据做 GPT-SoVITS 微调，并把权重装进 voice：

```powershell
& $py -m src import-voice myvoice --name "我的音色" --force `
  --sample zh C:\clips\ref_zh.wav "逐字稿" `
  --weights v2 C:\path\GPT_weights_v2\voice.ckpt C:\path\SoVITS_weights_v2\voice.pth
```

微调流程见 [docs/VOICE_CLONING.md](docs/VOICE_CLONING.md)。`config.json` 的 `model` 选 `auto`、`finetuned` 或 `pretrained`，决定推理时用哪套权重。

## 音色包布局

```text
engine/voices/dafiyu/
  voice.json                 # id、名称、语言、参考片段、权重
  refs/zh.wav                # 参考音频（逐字稿在 voice.json）
  refs/ja.wav
  weights/v2/gpt.ckpt        # 可选：GPT-SoVITS 微调权重
  weights/v2/sovits.pth
  dataset/train.list         # 可选：训练清单
  dataset/wavs/...
```

`voice.json` 的路径都相对 voice 目录，所以整个文件夹可以整体移动。`engine/config.json` 里的 `backend_root` 留空即用 `engine/models/gpt-sovits`。

## 可移植音色（release）

```powershell
& $py -m src export-voice myvoice
# -> engine\out\myvoice-voice.zip
```

zip 的顶层是 `dafiyu/`，解压到另一台机器的 `engine/voices/` 下就能直接选。插件不需要读 zip，也不需要知道路径；它只把 `voice` id 发给引擎。

## 常用命令

```powershell
& $py -m src status
& $py -m src doctor
& $py -m src voices
& $py -m src say "你好。"
& $py -m src serve --port 8792
& $py -m src train --plan .\segments.json --voice dafiyu --dry-run
& $py -m src export-voice dafiyu
```

`--engine` 不写时默认是 `src/` 的上一级（也就是 `engine/`）。`serve` 是给插件用的 TCP 守护进程；手工调试时用 `say` 就够了，它会自动复用已经开着的 `serve`。

## 协议

一行一个 JSON，默认 `127.0.0.1:8792`：

```json
{"protocol":2,"method":"speak","payload":{"text":"你好。","lang":"auto","play":true}}
```

回复同样是一行 JSON，每个回复都带 `protocol` 和 `version`。请求须声明 `protocol: 2`。方法有 `ping`、`status`、`warm`、`speak`、`model.save`、`shutdown`。`speak` 返回 `path`、`dur`、`engine`、`lang`、`voice`、`parts` 和 `play`。

字幕是独立的本地 HTTP 流，默认 `8793`：`GET /speech.json?since=<rev>` 会挂起最多两秒，状态是 `speaking` 或 `idle`。

工具参数 `subtitle` 对应协议字段 `payload.display`，命令行用 `say --display`。播放时默认逐段显示原文。传入不同的字幕文本后，整句播放期间保留该文本，不参与分段、语言识别或合成。

## 设计边界

- **插件不碰模型**：它只传 voice id、参数和文本；引擎自己解析 `voice.json` 和权重。
- **模型与音色分层**：共享底模在 `models/gpt-sovits`，单个声音的微调权重在 `voices/<id>/weights`，换声音不用动后端。
- **播放与文件分离**：`out/say.wav` 始终写满电平；音量只在播放时乘增益，改音量不会毁掉素材。
- **Windows 播放**：播放使用 `winsound`；其他平台仍会合成并写文件，但不会自动出声。
- **失败要能看见**：`doctor` 检查解释器、依赖、后端、参考音频和权重；插件设置页显示同一份状态。

## 本地测试

测试目录不随仓库分发。本机已有 `engine/tests/` 时，从仓库根目录运行以下命令。

```powershell
cd engine
.\.venv\Scripts\python -m pip install -e ".[dev]"
.\.venv\Scripts\python -m pytest tests -q -p no:cacheprovider
```

## License

MIT。声音克隆请只用于你有权使用的声音，并在公开分享时说明是合成语音。
