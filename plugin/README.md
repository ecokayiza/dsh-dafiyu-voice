# DSH-dafiyu-voice plugin

DSH 侧的前半部分：左侧栏语音页、全局 `speak` 工具、引擎进程管理，以及大肥鱼的系统提示词。

它**不含模型，也不会自己合成声音**。它只知道一个 `engine/` 目录，按需启动 `python -m src --engine <engine> serve`，然后通过本地 TCP 发送 JSON。音色、权重、模型适配器都在 engine 里，插件只传 voice id、backend 和参数。

本仓库不包含模型权重、参考音频或克隆音色。接口分层和配置契约见 [ARCHITECTURE.md](../engine/docs/ARCHITECTURE.md)。

## 声音克隆工作流

1. **准备参考音**：3–10 秒干净、无伴奏、情绪稳定的人声，逐字稿写在旁边。参考音决定音色和语气。
2. **导入音色**：在 engine 目录执行 `python -m src import-voice`，把参考音、逐字稿、语言写进 `engine/voices/<id>/voice.json`；有微调权重时加 `--weights v2 <gpt> <sovits>`。
3. **可选微调**：素材够时用 `python -m src train` 走 dataset → prepare → fit，产物写回该音色的 `weights/<version>/`。训练能力由适配器提供，GPT-SoVITS 支持，F5 目前只有零样本。细节见 [VOICE_CLONING.md](../engine/docs/VOICE_CLONING.md)。
4. **在插件里选音色与模型**：`voice` 选 id，或留空 auto（master 优先）；「模型」组里 `backend` 选适配器，`weightsVersion` 选 `v5turbo`（默认）或 `v2`，`model` 用 `auto`（有微调权重就优先用）或 `finetuned`；`backendRoot` 可指向已有模型树。
5. **试听与调参**：保存后先点「启动引擎」，再到「音色」下方试听；先调断句、语速，再动当前模型自己的「模型选项」，最后才考虑换参考音。保存后引擎自动重读配置。
6. **接入对话**：系统提示词会注入 `persona`，模型调用全局 `speak` 工具即可出声。工具入队后立刻返回。引擎按顺序播放，可在播放时合成下一句。鲸鱼挂件从 `subtitlePort` 读取字幕。

## 安装

1. 准备 engine：解释器、`engine/models/gpt-sovits`、至少一个 `engine/voices/<id>`。见项目根 [README](../README.md)。
2. 在 DSH 插件管理里从本地目录安装本目录（或打包后的 tgz）。
3. 刷新页面，左侧栏出现 **语音**。从源码目录安装时，默认 engine 目录是插件同级的 `engine/`；从复制目录或 tgz 安装时，请在语音页显式填写引擎目录和解释器。

## 设置页

| 字段 | 说明 |
| --- | --- |
| `engine` | engine 根目录：`src/`、`models/`、`voices/`、`config.json`、`out/`。从源码目录运行时默认是插件同级的 `engine/`；从 tgz 安装后请在设置页显式填写 |
| `python` | 能 `import numpy, soundfile` 的解释器。留空时尝试 `<engine>/env-gsv`、`<engine>/.venv`、`<engine>/env`，再退回系统 `python` |
| `port` / `subtitlePort` | 引擎 TCP 端口 / 字幕流端口，默认 8792 / 8793。两者须不同，字幕端口填 0 可关闭字幕 |
| `autoStart` | DSH 启动时自动拉起引擎 |
| `play` | 合成时同时播放 |
| `voice` | 音色 id，来自 `<engine>/voices`（目录即音色，无需注册）；留空是 auto：master 优先，其次任意已安装音色 |
| `backend` | 推理适配器名，来自 `<engine>/models/adapters`；`auto` 跟随音色清单 |
| `backendPython` | F5-TTS 可指定独立解释器。GPT-SoVITS 推理使用引擎 Python，预处理和训练可使用独立解释器 |
| `model` / `device` | 模型版本 `auto` / `finetuned` / `pretrained`，以及 `cpu` / `cuda` |
| `weightsVersion` | GPT-SoVITS 权重版本：`v5turbo`（默认，48 kHz、4 步）或 `v2`。不能跨版本混用微调权重 |
| `backendRoot` | 模型目录；留空用 `<engine>/models/<backend>`，F5 则是 HuggingFace 缓存根 |
| 通用合成参数 | `volume`、`speed`、`partMin`、`partMax` |
| 模型选项 | 选中适配器后由 `OPTIONS` 动态生成，例如 `steps`、`temperature`、`top_k`、`nfe`、`cfg`；每个模型一份 |
| `persona` | 注入全局提示词的文本；改完保存即可生效 |

保存会写三层：

1. 插件配置层（`configEditor`）；
2. `<engine>/config.json`（全局字段）；
3. `<engine>/models/adapters/<backend>.json`（仅在模型参数变更时写入）。

引擎在每次请求前比较 `config.json` 和模型参数文件的 mtime，因此改参数不需要重启进程。切换 `backend` 时，页面会等保存后重新加载该适配器的 `OPTIONS`，避免把 A 模型的参数写到 B 模型。

## 中英日混读

使用 GPT-SoVITS 时，省略 `lang` 或传 `auto`。同一句中的中文、英文和日文优先一次合成，切换语言时保持同一条参考音频。

```json
{"text":"老大，today's mission is simple、頑張ってね！"}
```

长句按分段设置处理。混读结果静音或过短时，有剩余尝试次数才按语言分段恢复。指定 `zh`、`en` 或 `ja` 时，整行按指定语言处理。

## 日语配音与中文字幕

调用 `speak` 时，将日语原文放在 `text`，中文译文放在 `subtitle`。

```json
{"text":"今日もお疲れさま。ゆっくり休んでね。","lang":"ja","subtitle":"今天也辛苦啦，好好休息。"}
```

引擎仅朗读 `text`。译文由调用方提供，插件不调用翻译服务。整句播放期间显示同一条译文，句末清空。任何语言都可以指定字幕。省略或留空时，字幕逐段跟随原文。关闭播放时只生成 WAV。

## 试听

在「音色」下方选择试听语言。默认自动识别中、日、英语，也可以指定语言。`voice.test` 与 `speak` 共用合成路径。结果显示时长、分段数和 WAV 路径。关闭播放后，按钮变为「生成 WAV」。

开启播放并设置非零字幕端口后，可在「字幕（可选）」填写译文。试听文本和字幕不会保存到音色配置。

「待加载」表示引擎已连接，模型尚未加载。「需检查」时查看页面顶部的提示，在「引擎与路径」里核对 Python 和日志位置。切换引擎或模型后先保存，再编辑新参数。「恢复模型默认值」仅修改表单，保存后生效。

## 协议

```json
{"protocol":2,"method":"speak","payload":{"text":"你好。","voice":"dafiyu","play":true}}
```

回复必定带 `protocol` 和 `version`。插件发送语音前检查协议版本和引擎目录。端口被其他实例占用时，页面会提示检查目录或更换端口。

页面直接写入模型参数文件。独立客户端也可调用 `model.save`。

```json
{"protocol":2,"method":"model.save","payload":{
  "backend":"gpt-sovits",
  "values":{"steps":24,"temperature":0.8}
}}
```

引擎会校验 `values` 是否符合适配器的 `OPTIONS`，写 `models/adapters/gpt-sovits.json`，然后丢弃该 backend 的缓存，下一句立即生效。

## 本地测试

测试目录不随仓库分发。本机已有 `plugin/test/` 时，在 `plugin/` 下运行以下命令。

```powershell
node test\probe.mjs
```

`probe.mjs` 会复制 `lib/` 到临时目录，剥掉 `@deepseek-ai/*` 导入，注入 schemastery/defineTool 的最小 shim 和 mock 的 `ctx`，验证模块加载、工具、Fetch 路由、设置读写、设置刷新、错误路径、子进程树清理和未知方法。`test/client.mjs` 用模拟的 React 钩子检查表单交互。测试无需启动 DSH。

真实引擎 E2E 会启动一个引擎、加载模型并合成一句话，因此需要提前准备模型环境和参考音色：

```powershell
$env:DAFIYU_E2E='1'
$env:DAFIYU_E2E_ENGINE='C:\path\to\dsh-dafiyu-voice\engine'
$env:DAFIYU_E2E_PYTHON='C:\path\to\python.exe'
node test\probe.mjs
```

## 故障排查

- **「protocol none/1, expected 2」**：端口上还有旧守护进程。停掉它，或在设置页换端口。
- **「audio support needs numpy and soundfile」**：设置页的 `python` 指错了；用 `python -c "import numpy, soundfile"` 验证。
- **「backend ... missing」**：看状态卡里的 missing 列表；GPT-SoVITS 检查 `<engine>/models/gpt-sovits`，F5 检查 `backendRoot` 指向的 HF 缓存和 `backendPython`。
- **「adapter ... broken」**：`models/adapters/<name>.py` 导入失败；按错误里的 traceback 修适配器，公共 `src/` 不需要动。
- **「voice not found」**：`engine/voices/<id>/voice.json` 不存在或 JSON 损坏；用 `python -m src voices` 检查。
- **`speak` 直接报「Voice engine not found」**：语音页的引擎目录没有指向包含 `src/__init__.py` 的 engine 文件夹。`speak` 会在入队前检查这一项，而不是把错误留在后台。
- **`speak` 报「Python interpreter not found」**：语音页填写的解释器路径不存在。留空表示自动查找 `<engine>/env-gsv`、`<engine>/.venv`、`<engine>/env` 和 `PATH`。
- **后台没有声音**：`speak` 在入队后立即返回，模型加载或合成失败会写入引擎日志。语音页的状态卡会显示上一次后台失败，点「重新读取」可刷新；日志在 `<engine>/logs/engine.log`。
- **有文件但没有声音**：`play` 关闭、系统没有默认输出设备，或音量太低。文件在 `<engine>/out/say.wav`。
