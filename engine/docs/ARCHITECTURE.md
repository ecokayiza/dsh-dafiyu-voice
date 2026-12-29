# 架构与兼容契约

这份文档回答一个问题：**plugin、engine、portable voice 三者如何组合，又为什么能各自独立演进？**

结论先放在前面：

```text
plugin  ── 只认识 engine 目录 ──►  engine  ── 读取 ──►  voices/<id>/
   │                                  │
   └── speak / settings / status      └── models/adapters/<name>.py + models/<name>/
```

- **plugin 是 Harness 侧的外壳**：设置页、`speak` 工具、进程生命周期、系统提示词。引擎离线时可读取 `voice.json` 展示音色列表。模型和权重由 Python 加载。
- **engine 是本地服务**：协议、配置、分句、播放、字幕、训练编排和适配器加载。它不知道 Harness 的 UI 长什么样。
- **voice 是数据包**：参考音频、逐字稿、可选微调权重、可选数据集。复制一个目录就是一次 release。
- **model 是推理实现 + 模型树**：`models/adapters/<name>.py` 声明能力和参数，`models/<name>/` 放权重。新增模型不改 `src/`。

## 1. 目录

```text
dsh-dafiyu-voice/
  plugin/                     DSH bundle（Node.js）
    lib/
      config.js               plugin 设置 schema、默认值、清洗
      fs.js                   写 engine/config.json、读 voice 清单
      engine.js               拉起 Python、TCP 调用、日志
      service.js              status / warm / test / voices
      tool.js                 speak 工具
      index.js                Fetch 路由、configEditor、systemPrompt
      client.js               侧边栏页面

  engine/
    src/                      Python 包本体（就是 src，不是 src/dafiyu）
      __main__.py             python -m src
      cli.py                  命令行入口
      server.py               TCP JSON-line 服务
      protocol.py             请求/回复编解码
      engine.py               应用逻辑（VoiceEngine）
      backends/__init__.py    适配器发现与实例化
      config.py               全局配置
      model_options.py        模型参数的 schema / 校验 / 持久化
      workspace.py            目录、voice 清单、导入与导出
      speech.py               文本清洗、分句、语言检测
      audio.py                WAV 读写、重采样、增益
      playback.py             内存 WAV 播放
      subtitles.py            本地字幕长轮询
      training/               与模型无关的数据集切分
    models/
      adapters/<name>.py      模型适配器
      adapters/<name>.json    该模型的参数值（运行时生成）
      <name>/                 模型树 / 权重 / cache
    voices/<id>/              可移植音色包
    docs/
    config.json
    out/ logs/ work/          运行时生成

  README.md
```

## 2. 三个稳定接口

### 2.1 plugin → engine：TCP JSON-line

插件只通过一个本地端口说话，默认 `127.0.0.1:8792`。一行一个 JSON：

```json
{"protocol":2,"method":"speak","payload":{"text":"你好。","lang":"auto","play":true}}
```

回复也在一行内，并且**每个回复**都带 `protocol` 和 `version`：

```json
{"ok":true,"path":"engine/out/say.wav","dur":1.23,"engine":"gpt-sovits","lang":"auto","voice":"dafiyu","parts":1,"play":true,"protocol":2,"version":"0.7.6"}
```

方法：

| 方法 | 作用 |
| --- | --- |
| `ping` | 存活探测，返回 pid、引擎根目录和协议版本 |
| `status` | 配置、voice、适配器、模型参数、缺失项、字幕端口 |
| `warm` | 预加载当前模型 |
| `speak` | 合成一句并可选播放 |
| `model.save` | 保存某个适配器的模型参数 |
| `shutdown` | 让服务退出（插件 dispose 时也可直接 kill 子进程） |

服务端检查每个非空请求的 `protocol` 和 `payload`。插件发送语音前用 `ping` 核对引擎目录，旧版协议 2 引擎通过 `status` 提供目录。

端口绑定成功后，工作线程才开始预热。监听线程直接响应 `ping`，模型预热和长句合成期间仍可核对目录。其余请求按接收顺序处理，最多等待 8 个请求，超出时返回 `voice queue is full`。端口可达只表示服务已启动，模型是否加载看 `status.backend.loaded`。

### 2.2 engine → voice：`voice.json`

```json
{
  "id": "dafiyu",
  "name": "大肥鱼",
  "backend": "gpt-sovits",
  "description": "",
  "samples": {
    "zh": { "audio": "refs/zh.wav", "text": "参考音频逐字稿" },
    "ja": { "audio": "refs/ja.wav", "text": "参考音频逐字稿" }
  },
  "weights": {
    "v2": {
      "gpt": "weights/v2/gpt.ckpt",
      "sovits": "weights/v2/sovits.pth"
    }
  }
}
```

所有路径相对 voice 目录，所以整个文件夹可以整体移动。`backend` 是默认适配器；`config.json` 的 `backend` 可以覆盖它，`auto` 表示跟随 voice。

### 2.3 engine → adapter：Python 协议

适配器是 `models/adapters/<name>.py` 里的一个模块：

```python
NAME = "my-tts"
TITLE = "My TTS"
DESCRIPTION = "一句话说明"
OPTIONS = [...]          # 该模型自己的参数 schema

class MyBackend:
    name = NAME
    title = TITLE

    def __init__(self, *, model_root, device="cpu",
                 engine_root=None, options=None, python=None): ...

    def check(self) -> list[str]: ...       # 缺什么，给用户看
    def warm(self) -> None: ...             # 预加载
    def render(self, *, text, text_lang, reference,
               prompt_lang, voice, config): ...  # 返回 (float32 mono, rate)

BACKEND = MyBackend
```

`src/backends/__init__.py` 用 importlib 扫描 `models/adapters/*.py`，跳过 `_` 开头的私有文件。`catalog()` 给插件列出所有适配器和参数 schema；`create()` 按名字实例化。

适配器可以做任何事：在进程内 import torch、启动一个独立解释器的 worker（F5-TTS 就是这样）、调用云 API。**唯一要求是不要把模型逻辑写回 `src/`。**

## 3. 配置分三层

这是本项目最重要的边界。不要把所有可调项都塞进一个 `config.json`。

### 3.1 全局配置：`engine/config.json`

只放“对任何模型都成立”的东西：

| 字段 | 含义 |
| --- | --- |
| `voice` | 当前音色 id |
| `backend` | `auto` 或适配器名 |
| `model` | `auto` / `finetuned` / `pretrained` |
| `device` | `cpu` / `cuda` |
| `port` / `subtitle_port` | 引擎与字幕端口 |
| `play` / `volume` | 播放行为 |
| `speed` | 语速 |
| `backend_root` / `backend_python` | 模型树 / 专用解释器 |
| `part_min` / `part_max` | 通用断句长度 |
| `version` | GPT-SoVITS 权重版本：`v5turbo`（默认，48 kHz）或 `v2` |

`speed`、`part_min`、`part_max` 对所有模型都成立，因此留在全局层。

### 3.2 模型配置：`engine/models/adapters/<name>.json`

由适配器的 `OPTIONS` 声明，插件根据引擎 `status.model_options.schema`（页面里的 `value.engine.model_options.schema`）自动渲染，不需要为每个模型改 UI。

```json
[
  {"key":"steps","label":"采样步数","type":"int","default":16,
   "min":4,"max":64,"step":1,"help":"..."},
  {"key":"cfg","label":"CFG","type":"float","default":2.0,
   "min":0.0,"max":5.0,"step":0.1,"help":"..."}
]
```

支持 `int`、`float`、`bool`、`choice`。值文件是同目录的 `<name>.json`，例如：

```json
{ "steps": 24, "cfg": 2.2 }
```

规则：

1. schema 由模型作者声明，跟着代码走；
2. 值由用户保存，跟着模型走；
3. `model_options.clean()` 负责类型转换、范围裁剪和选项校验；
4. 文件缺失或损坏时回退到 schema 默认值，不让页面崩溃；
5. 引擎把 `options` 传给适配器，适配器自己解释。`src/` 不写 `if backend == ...`。

### 3.3 音色配置：`voices/<id>/voice.json`

只描述“这个声音是什么”，不描述“怎么推理”。这样同一个音色可以被不同适配器尝试（只要参考音频兼容），微调权重也可以整体搬走。

## 4. 一次请求的完整路径

```text
DSH 会话
  └─ speak 工具（plugin/lib/tool.js）
       └─ ensureEngine()  ── 需要时启动 python -m src serve
            └─ ask({protocol:2, method:"speak", ...})
                 └─ server.py → engine.py::speak
                      ├─ sync()            读最新 config.json
                      ├─ voice()           读 voices/<id>/voice.json
                      ├─ backend()         读 models/adapters/<name>.json
                      │    └─ create()     加载适配器
                      ├─ speech.language_parts()  根据适配器能力保留混合句或按语种切段
                      ├─ backend.render()  逐段合成（必要时适配器内部回退权重）
                      ├─ Speaker.enqueue() 按 volume 逐段播放
                      │    └─ SubtitleFeed.publish() → 8793
                      └─ audio.save_wav()  整句成功后保留原始电平
```

`speak` 入队即返回。引擎按顺序合成，播放队列最多容纳当前句和下一句。播放线程处理句尾标记后清空字幕。只有合成和播放都结束后，引擎才视为空闲。

工具的 `subtitle` 和命令行的 `--display` 共用协议字段 `payload.display`。省略、留空或与原文相同时，逐段显示原文。其他文本按整句显示，不经过语音清洗或切分，连续片段不会重复刷新同一字幕。

设置页保存时：

```text
client.js ─ settings.save ─► index.js
  ├─ configEditor.edit(next)         写插件层配置
  ├─ writeEngineConfig(engine, next) 写 engine/config.json
  └─ writeModelOptions(engine, backend, values)
        └─ models/adapters/<backend>.json
```

引擎下一次 `sync()` 读到新 `config.json`；模型参数文件的 mtime 进入 backend cache key，所以不需要重启进程。

## 5. 可移植 voice（release）

“release”在本项目里不是代码压缩包，而是**一个 voice 目录**：

```text
engine/voices/dafiyu/
  voice.json
  refs/*.wav
  weights/<version>/*.ckpt,*.pth
  dataset/...
```

```powershell
python -m src export-voice dafiyu
# engine/out/dafiyu-voice.zip
```

zip 顶层是 `dafiyu/`，解压到另一台机器的 `engine/voices/` 即可。插件只发送 `voice` id，完全不需要读 zip 或重启。

## 6. 生命周期与失败处理

- 插件启用：写配置，按 `autoStart` 拉起引擎；引擎空闲 `--idle-timeout` 后退出。
- 卸载插件或切换进程设置时，`EngineSession.stop()` 取消待处理请求并停止本插件启动的子进程。
- 旧进程占端口：`ask()` 先检查 `protocol`，不匹配就报 “stop the old voice daemon”。
- 模型缺失：`status.backend.missing` 和 `doctor` 都会列出路径，页面显示黄色提示。
- 音频不可用时，`speak` 返回 `ok:false` 和失败片段信息。保留已入队音频，不保存残缺 WAV。设备播放错误由 `status.playback_error` 报告。

## 7. 扩展规则（给贡献者）

1. **不要**在 `src/` 里 import 具体模型或写模型分支。
2. **不要**把模型参数加回全局 `Config`；加到适配器的 `OPTIONS`。
3. 引擎在线时使用 `status` 中的音色信息。离线读取清单只用于展示。
4. **要**在适配器的 `check()` 里返回人类可读的缺失项。
5. **要**为新的 `OPTIONS` 写测试；schema 是公开 API。
6. **要**保持 `protocol` 版本；破坏性变更升版本并更新本文档。

## 8. 相关文档

- [声音克隆工作流](VOICE_CLONING.md)
- [新增模型适配器](ADDING_A_MODEL.md)
- [流行 TTS 模型](MODELS.md)
- [engine README](../README.md)
- [plugin README](../../plugin/README.md)
