# 声音克隆工作流

这份文档讲“项目”那一半：环境、参考片段、零样本、微调、音色包和可移植 release。插件只消费 `engine/` 里已经准备好的 voice；它不读训练产物，也不解析权重。

具体训练命令由模型适配器提供。下面的流程以 GPT-SoVITS 适配器（`engine/models/adapters/gpt_sovits.py`）为例；`src/` 只负责通用的 dataset 切分和 CLI 编排，不包含 GPT 专用逻辑。F5-TTS 等零样本适配器不需要这一节。

## 0. 先理解三层

```text
plugin/     DSH bundle：设置页、speak 工具、进程管理。不存模型。
engine/     项目的全部运行现场：代码、共享后端、每个声音的数据、输出。
engine/voices/<id>/   一个声音的完整数据，也就是一次可移植 release。
```

共享后端在 `engine/models/gpt-sovits`；单个声音的微调权重在 `engine/voices/<id>/weights/`。升级引擎代码不会动 voice 数据，换声音也不动后端。

### 音色发现与 master

`engine/voices/` 下每个带 `voice.json` 的目录就是一个音色。引擎和插件每次读目录都会自动扫描，**没有注册步骤**：新建、复制、改名都立刻生效。音色 id 就是目录名，`voice.json` 里的 `id` 只作说明，不参与查找。

`voices/master/` 是约定名，代表默认音色。引擎选音色的顺序：

1. `config.json`（或单次请求）指定的 voice id；
2. 该 id 不存在时用 `voices/master`；
3. 连 master 也没有，用目录排序后的第一个音色。

所以移动、改名、删掉一个音色文件夹不会让引擎起不来；插件设置页的「当前音色」留空就是 auto。想换默认音色，把对应文件夹改名为 `master` 即可。

## 1. 环境

| 用途 | 需要 |
| --- | --- |
| 推理 / 零样本 | Python 3.10–3.12、`numpy`、`soundfile`，以及带 torch 的 GPT-SoVITS 推理树 |
| 数据集构建 | 同上，外加一段干净的源音频 |
| 微调 | 可用的 GPT-SoVITS 源码与预训练模型、PyTorch（CPU 或 CUDA） |
| 训练加速 | CUDA 版 PyTorch；CPU 也能跑，只是慢 |

本引擎自身只依赖 `numpy` 和 `soundfile`；GPT-SoVITS 的 torch 依赖由它的环境提供。已有环境可以直接复用：

```powershell
$py = "C:\path\to\python.exe"
cd engine
& $py -m src --version
```

从零建环境时，先安装本引擎，再按 GPT-SoVITS 上游文档安装 torch：

```powershell
cd engine
python -m venv .venv
.\.venv\Scripts\python -m pip install -e .
```

`doctor` 会逐项检查解释器、依赖、engine 目录、后端和音色权重：

```powershell
& $py -m src doctor
```

### GPT-SoVITS 后端

默认位置是 `engine/models/gpt-sovits`。也可以把 `config.json` 的 `backend_root` 指向别处。后端目录需要：

```text
gpt-sovits/
  GPT_SoVITS/
    pretrained_models/
      s1bert25hz-5kh-longer-epoch=12-step=369668.ckpt
      s2G2333k.pth
      s2D2333k.pth
      chinese-hubert-base/
      chinese-roberta-wwm-ext-large/
    configs/
      s1longer-v2.yaml
      s2.json
    prepare_datasets/
      1-get-text.py
      2-get-hubert-wav32k.py
      3-get-semantic.py
    s2_train.py
    s1_train.py
  GPT_weights_v2/
  SoVITS_weights_v2/
```

推理只需要底模、hubert 和 roberta；训练才需要 `prepare_datasets`、`s2_train.py`、`s1_train.py` 和 `configs`。

## 2. 初始化 engine

```powershell
cd engine
& $py -m src init
```

会补齐：

```text
engine/
  src/           代码与脚本
  docs/
  config.json
  voices/
  models/
  out/ logs/ work/
```

## 3. 零样本音色（先跑通）

零样本指不训练，只用一段参考音频做 in-context 克隆。参考音频决定音色、口音和录音质感，**比参数更重要**。

### 选参考音频

- 3–10 秒，单人、干声、没有背景音乐。
- 开头和结尾各留一点静音，不要截在字中间。
- 采样率不限，引擎会读；32kHz 单声道 wav 最稳。
- 逐字稿必须和音频**逐字一致**，包括语气词和标点。逐字稿错了，音色会飘。

### 导入

```powershell
& $py -m src import-voice dafiyu `
  --name 大肥鱼 `
  --sample zh C:\clips\ref_zh.wav "说白了，泡面、辣条、充电线，它们本质上就是罐头、猫条、毛线球，无论说得多上流。" `
  --weights v2 C:\clips\dafiyu-e24.ckpt C:\clips\dafiyu_e120_s3000.pth
```

`--sample LANG AUDIO TEXT` 可重复：`zh`、`ja`、`en` 各一条，引擎按语言挑参考。至少要有 `zh`；`auto` 模式下英文没有 `en` 参考时优先借用 `ja`，其余缺失语言回退到 `zh`。

`--weights VERSION GPT SOVITS` 可选，也可重复。它把微调权重复制进 `voices/<id>/weights/<version>/`，让音色包自包含；不传则用后端底模。版本默认 `v5turbo`，也可选 `v2`。

产物：

```text
engine/voices/dafiyu/
  voice.json
  refs/zh.wav
  weights/v2/gpt.ckpt
  weights/v2/sovits.pth
```

`voice.json` 长这样：

```json
{
  "id": "dafiyu",
  "name": "大肥鱼",
  "backend": "gpt-sovits",
  "description": "",
  "samples": {
    "zh": { "audio": "refs/zh.wav", "text": "逐字稿" }
  },
  "weights": {
    "v2": { "gpt": "weights/v2/gpt.ckpt", "sovits": "weights/v2/sovits.pth" }
  }
}
```

### 试一句

```powershell
& $py -m src say "你好，我是大肥鱼。"
```

第一次会加载底模，CPU 上要等十几秒；之后按句子合成。全局参数（音色、设备、语速、断句）在 `config.json` 或插件设置页里改；模型参数（steps、topK、temperature 等）在插件「模型选项」里改，值会写进 `models/adapters/gpt-sovits.json`。

## 3.1 中英日混排

`lang=auto` 时，GPT-SoVITS 对长度合适的混合句使用原生多语种模式。模型按语言生成音素，合并后一次合成。参考音频按句中最先出现的中文或日文选择。

```text
老大，today's mission is simple、頑張ってね！
→ auto，中文参考，一次合成
```

混合句按句末标点断开。每个中日韩字符计 1，拉丁字母和数字计 1/3。总量超过 `part_max` 或长度超过 120 个字符时，按语言和长度切段。纯中文仍逐段检查，纯英文段长上限为 `min(120, 3 × part_max)`。

整句静音或过短时，每段用剩余次数独立恢复，全部成功后才播放。英文缺少同语种参考时优先借用日语参考。中日共用汉字可能误判，整句为日语时可指定 `lang=ja`。时长检查无法发现所有漏读。

如果微调 GPT 在某个片段上反复输出很短的静音 take，适配器会改用“底模 GPT + 微调 SoVITS”再试一次；音色仍来自微调 SoVITS，日志会打印 `stock GPT + fine-tuned SoVITS`。

## 4. 微调（想要更像）

零样本已经能听出音色；微调解决“像本人”与“稳定说长句”。代价是准备数据、跑训练、维护权重。

### 4.1 准备源音频

- 从视频/录音里取一段独白，尽量只有目标人声。
- 去伴奏/去背景：Demucs 的 `htdemucs` 人声轨就够用。
- 转成 32kHz 单声道 wav。`soundfile` 支持 wav/flac/ogg；m4a 请先转 wav。

```powershell
ffmpeg -i source.m4a -ac 1 -ar 32000 -vn vocals.wav
```

### 4.2 写分段计划

一个 JSON，列出源文件和逐段起止时间、逐字稿：

```json
{
  "source": "C:\\clips\\vocals.wav",
  "language": "zh",
  "speaker": "dafiyu",
  "segments": [
    { "start": 14.8, "end": 16.3, "text": "收到总部命令" },
    { "start": 17.0, "end": 19.9, "text": "前往蓝星，调查人类习性" },
    { "start": 58.0, "end": 61.5, "text": "说白了，泡面、辣条、充电线" }
  ]
}
```

建议 10–60 段、总时长 30–120 秒；每段 2–8 秒，开头结尾避开呼吸和爆音。分段越准，训练越稳。

先生成训练配置。

```powershell
& $py -m src train --voice dafiyu --plan C:\clips\segments.json --dry-run
```

`--dry-run` 只写配置，跳过切片、预处理和训练。正式训练前先检查录音与分段计划。已有数据集时，`--force` 允许覆盖同名分段。其他 WAV 会保留，训练条目以 `train.list` 为准。

```powershell
& $py -m src train --voice dafiyu --plan C:\clips\segments.json `
  --python C:\path\to\gpt-sovits\venv\Scripts\python.exe `
  --weights-version v5turbo --epochs-s2 2 --epochs-s1 15
```

`--python` 指向**装了 GPT-SoVITS 依赖**的解释器；不传就用当前引擎解释器。训练分两段：

1. `prepare`：跑上游的 `1-get-text.py`、`2-get-hubert-wav32k.py`、`3-get-semantic.py`，产出 `2-name2text.txt` 和 `6-name2semantic.tsv`。
2. `fit`：V5 用 `s2_train_v3_lora.py`（SoVITS LoRA）和 `s1_train.py`（GPT），只把本次生成或更新且名称匹配当前音色的权重复制到 `voices/<id>/weights/<version>/`，并更新 `voice.json` 的 `weights.<version>`。`--weights-version v2` 保留原来的 `s2_train.py` 流程。

V5 Turbo 默认 SoVITS 2 轮、GPT 15 轮、batch 1、LoRA rank 32（`--lora-rank` 可调），v2 默认 200/30/4。train 期间可自行覆盖 `--epochs-s2`、`--epochs-s1`、`--batch`。

产物：

```text
engine/voices/dafiyu/weights/v5turbo/gpt.ckpt
engine/voices/dafiyu/weights/v5turbo/sovits.pth
```

### 4.3 切到微调

`config.json` 的 `model` 设为 `auto`（有完整权重就用微调）或 `finetuned`（强制用微调，缺权重直接报错）；`pretrained` 强制用底模。

```powershell
& $py -m src say "今天也在这里陪你。" --voice dafiyu
```

微调权重和底模的版本要匹配（`version` 默认 `v5turbo`，可显式设 `v2`）。换底模后，旧权重通常要重训。

## 5. 接到插件

在 Harness 的「语音」设置页里填：

- **引擎目录**：`C:\path\to\dsh-dafiyu-voice\engine`
- **解释器**：`C:\path\to\python.exe`，或留空让插件按 `<engine>/env-gsv`、`<engine>/.venv`、`PATH` 查找
- **当前音色**：`dafiyu`；**推理模型**：`auto` 或 `gpt-sovits`；**模型版本**：`finetuned`；**GPT-SoVITS 权重版本**：`v5turbo`（默认）或 `v2`
- **模型目录**：留空则用 `<engine>/models/gpt-sovits`
- **模型选项**：保存后自动出现 GPT-SoVITS 的 `steps` / `temperature` / `topK` 等字段

点「启动引擎」，再点「试听」。插件会把全局字段写进 `<engine>/config.json`、把模型字段写进 `<engine>/models/adapters/gpt-sovits.json`，并通过 `DAFIYU_ENGINE` + `--engine` 双重指定根目录。引擎崩溃时看 `<engine>/logs/engine.log`。

## 6. 可移植 release

一个 `voices/<id>/` 就是完整 release；压成 zip 只是方便传输：

```powershell
& $py -m src export-voice dafiyu
# engine\out\dafiyu-voice.zip
```

zip 顶层是 `dafiyu/`，解压到另一台机器的 `engine/voices/` 下即可选中。插件不读 zip，也不需要重启；刷新音色列表就能看到。

## 7. 参数怎么调

先分清参数属于哪一层：

| 层 | 参数 | 存在哪里 |
| --- | --- | --- |
| 全局 | `speed`、`part_min` / `part_max`、`volume`、`device`、端口 | `engine/config.json` |
| GPT-SoVITS 模型 | `steps`、`temperature`、`top_p`、`top_k`、`repetition_penalty`、`seed`、`retries` | `engine/models/adapters/gpt-sovits.json` |
| F5-TTS 模型 | `nfe`、`cfg`、`model` | `engine/models/adapters/f5-tts.json` |

GPT-SoVITS 的常用值：

| 参数 | 默认 | 作用 | 建议 |
| --- | --- | --- | --- |
| `steps` | 4 | V5 Turbo 扩散步数 | 默认 4；步数越多越慢，v2 解码不使用 |
| `temperature` | 1.0 | 采样温度 | 0.8–1.0 更稳；>1.2 容易飘 |
| `top_p` | 0.9 | 核采样 | 0.8–0.95 |
| `top_k` | 15 | 候选截断 | 10–20 |
| `repetition_penalty` | 1.35 | 重复惩罚 | 1.2–1.5；太高会一顿一顿 |
| `seed` | -1 | 随机种子 | 固定数字可复现 |

`part_min` / `part_max` 对所有模型都成立，所以留在全局层；长句容易吞字时优先调小 `part_max`。参数只影响合成；`volume` 只影响播放，不改变 `out/say.wav` 的满电平。

## 8. 排错

| 现象 | 先看 |
| --- | --- |
| `backend ... missing` | `backend_root` / `<engine>/models/gpt-sovits` 是否完整 |
| 声音不像 | 参考音频是否干声、逐字稿是否逐字一致；先别急着调参数 |
| 长句吞字 | 调小 `part_max`，或把文本拆成两句 |
| 全是电流/爆音 | 参考音频削波；换一段，或把源音频峰值降到 -3 dBFS |
| 训练 OOM | 降 `--batch`、`--epochs-s2`，或换 CUDA |
| 训练完没声音 | `voice.json` 的 `weights.v2` 是否指向真实文件；`model` 是否为 `finetuned` |
| 插件连不上 | 端口是否被占；`<engine>/logs/engine.log` 最后 20 行 |
| 音色列表没有新声音 | `engine/voices/<id>/voice.json` 是否存在、JSON 是否有效 |

`doctor` 的输出可以直接贴到 issue 里，但先确认没有把参考音频的逐字稿或私人路径一起贴出去。

## 9. 使用边界

克隆音色只用于你有权使用的声音。公开分享合成语音时，说明它是合成的；不要把合成语音伪装成真人发言。插件内置的「大肥鱼」人设仅用于个人和戏仿用途，不代表任何真实人物，也不表示声音来源方认可本项目。
