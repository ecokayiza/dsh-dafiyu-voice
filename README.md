# dsh-dafiyu-voice

为 DeepSeek Harness 准备的本地语音克隆套件：一个全局 `speak` 工具、一个侧边栏语音设置页，以及独立的 Python TTS 引擎。它把一段文字用克隆音色说在本地扬声器上，并可选地通过本地字幕流把当前句子送给 DSH 挂件。

> 本仓库包含插件、引擎源码和文档。GPT-SoVITS、F5-TTS 等模型及其权重、参考音频、微调权重、训练数据和克隆音色都不在仓库中。

## 目录

```text
dsh-dafiyu-voice/
  plugin/                 DSH bundle：设置页、speak 工具、进程管理、系统提示词
  engine/
    src/                  Python 引擎（协议、配置、分句、播放、字幕、训练编排）
    models/adapters/      模型适配器；每个模型一个 Python 文件
    models/<name>/        模型树。由你准备，不提交到 Git
    voices/<id>/          可移植音色包。由你准备，不提交到 Git
    docs/                 引擎文档
    config.json           本机引擎配置。不提交到 Git
    out/ logs/ work/      运行时产物。不提交到 Git
  README.md
  LICENSE
```

`plugin/` 是 DSH 侧的外壳；`engine/` 是可以单独运行、也可以被插件拉起的 Python 服务；`engine/voices/<id>/` 是一个完整的音色包，复制这个目录就能迁移一个声音。

## 环境要求

- DeepSeek Harness，版本支持从本地目录安装插件。
- Python 3.10 到 3.12。
- 至少一个可用的 TTS 后端：GPT-SoVITS（支持零样本与微调）或 F5-TTS（零样本，需要独立环境）。
- GPU 可选。CPU 也能运行 GPT-SoVITS，只是首句和长句会慢一些。
- Node.js 20 或更高版本，仅运行插件测试时需要。

> 本地扬声器播放目前只在 Windows 上实现（使用 `winsound`）。其他平台仍可合成并写出 WAV，但不会自动播放。

## 安装

### 1. 克隆仓库

```powershell
git clone https://github.com/ecokayiza/dsh-dafiyu-voice.git
cd dsh-dafiyu-voice
```

### 2. 准备引擎环境

```powershell
cd engine
python -m venv .venv
.\.venv\Scripts\python -m pip install -e .
```

引擎自身只依赖 `numpy` 和 `soundfile`。使用 GPT-SoVITS 时，启动引擎的 Python 还需安装 `torch` 和 GPT-SoVITS 推理依赖。F5-TTS 可单独指定「模型专用解释器」。

### 3. 准备模型

GPT-SoVITS 需要一套可推理的模型树，包括底模、`GPT_SoVITS/configs/` 和推理依赖。按 GPT-SoVITS 上游文档准备后，将整个目录放到：

```text
engine/models/gpt-sovits/
```

GPT-SoVITS 默认使用 **V5 Turbo**（48 kHz、4 步）：`GPT_SoVITS/pretrained_models/gsv-v5-pretrained/` 需要 `s2Gv5turbo.pth` 和 `vocoder.pth`，GPT 用 `s1v3.ckpt`。`version: v2` 仍可切回旧的 32 kHz 底模。

也可以用目录联接复用已有安装：

```powershell
New-Item -ItemType Junction -Path engine\models\gpt-sovits `
  -Target C:\path\to\gpt-sovits
```

F5-TTS 是第二个可选适配器。它通过「模型专用解释器」使用独立 Python 环境，并把「模型目录」指向 HuggingFace 缓存根。模型树和权重都不在本仓库中，使用前请确认它们各自的许可证。

### 4. 建立第一个音色

准备一段 3 到 10 秒、干净、无伴奏、情绪稳定的参考音频，并写好逐字稿：

```powershell
cd engine
.\.venv\Scripts\python -m src import-voice myvoice `
  --name "我的音色" `
  --sample zh C:\clips\ref.wav "参考音频里说的话"
```

零样本音色此时就可以使用。若有 GPT-SoVITS 微调权重，可以在导入时加 `--weights`，或者之后把权重放进 `voices/myvoice/weights/` 并更新 `voice.json`。完整流程见 [声音克隆工作流](engine/docs/VOICE_CLONING.md)。

只使用你有权克隆的声音。不要把没有授权的参考音频、训练数据或微调权重提交到公开仓库。

### 5. 安装 DSH 插件

在 DSH 的插件管理中选择从本地目录安装，指向本仓库的 `plugin/` 文件夹。安装完成后刷新页面，左侧栏会出现 **语音**。

首次使用时在语音页填写：

| 设置 | 示例 |
| --- | --- |
| 引擎目录 | `<repo>/engine` |
| 解释器 | `<repo>/engine/.venv/Scripts/python.exe` |
| 当前音色 | 刚才建立的 `myvoice` |
| 推理模型 | `gpt-sovits`，或 `auto` |
| 模型版本 | `auto`、`finetuned` 或 `pretrained` |
| GPT-SoVITS 权重版本 | `v5turbo`（默认）或 `v2` |
| 运行设备 | `cuda` 或 `cpu` |

保存后点 **启动引擎**，再用「音色」下方的 **试听** 检查。试听会走和 `speak` 工具相同的合成路径；改了设置后需要先保存。

### 6. 在会话里使用

插件启用后会注入语音提示词，并注册全局 `speak` 工具。模型会在适合出声的短回复里调用它；工具把这一行放入后台队列后立即返回，合成和播放按请求顺序进行。

需要日语配音、中文字幕时，给 `speak` 传入以下参数。只朗读 `text`。省略 `subtitle` 时，字幕跟随当前朗读片段。

```json
{"text":"今日もお疲れさま。","lang":"ja","subtitle":"今天也辛苦啦。"}
```

也可以直接对模型说「用语音告诉我结果」。

## 配置分层

| 层 | 位置 | 内容 |
| --- | --- | --- |
| 插件 | DSH profile 中的插件配置 | 引擎路径、解释器、端口、设备、播放、默认音色 |
| 全局引擎 | `engine/config.json` | 音色、适配器、设备、端口、播放、语速、断句 |
| 模型 | `engine/models/adapters/<name>.json` | 采样步数、CFG、NFE 等只属于该模型的参数 |
| 音色 | `engine/voices/<id>/voice.json` | 参考音频、逐字稿、微调权重、数据集 |

模型参数由适配器的 `OPTIONS` 声明，语音页会根据当前模型动态渲染并把值保存在同目录的 `<name>.json` 中。切换模型时，这组参数会跟着切换。

## 文档

- [模块索引](docs/architecture.md) 和 [维护记录](docs/handoff.md)
- [架构与兼容契约](engine/docs/ARCHITECTURE.md)：插件、引擎和可移植音色的边界与协议
- [声音克隆工作流](engine/docs/VOICE_CLONING.md)：参考音频、零样本、微调、音色包
- [新增模型适配器](engine/docs/ADDING_A_MODEL.md)：`OPTIONS`、worker、训练能力
- [流行 TTS 模型](engine/docs/MODELS.md)：选型、许可证、对比
- [插件说明](plugin/README.md)：设置页、协议、排错
- [引擎说明](engine/README.md)：命令、目录、适配器契约

## 本地测试

测试文件仅保存在本机，新克隆的仓库不包含测试套件。已有测试目录时，参见[插件测试](plugin/README.md#本地测试)和[引擎测试](engine/README.md#本地测试)。

## 不提交到 Git 的内容

`.gitignore` 会排除以下内容：

- `engine/tests/` 和 `plugin/test/` 下的测试脚本及临时文件。
- `engine/env/`、`engine/.venv/`、`engine/.uv-cache/`、`engine/.uv-python/` 等本地环境。
- `engine/models/` 下的模型树，只保留 `models/adapters/` 中的源码。
- `engine/voices/` 下的音色包、参考音频、训练数据和权重。
- `engine/config.json`、模型参数 JSON、`out/`、`logs/`、`work/` 等本机运行数据。
- 常规音频、模型权重和压缩包后缀，避免误提交大文件。

需要备份一个音色时，使用引擎的 `export-voice` 生成 zip，而不是把目录直接加入 Git：

```powershell
cd engine
.\.venv\Scripts\python -m src export-voice myvoice
# -> engine\out\myvoice-voice.zip
```

## 许可证与使用边界

代码使用 MIT 许可证，见 [LICENSE](LICENSE)。GPT-SoVITS、F5-TTS 以及其他第三方项目的代码和模型权重遵循各自的许可证。本项目与 DeepSeek、GPT-SoVITS 或任何声音来源方都没有隶属关系。

请只克隆你有权使用的声音；公开分享合成语音时，注明它是合成语音。默认的「大肥鱼」人设仅用于个人和戏仿用途，不要用它冒充真实人物。
