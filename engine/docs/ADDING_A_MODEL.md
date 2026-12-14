# 新增一个 TTS 模型

本项目的 `src/` 是公共区：协议、配置、分句、播放、字幕、音色目录。具体模型只允许出现在 `engine/models/adapters/`。新增模型**不需要修改 `src/`**，也不需要改插件 UI。

下面用两个已实现的例子说明两种常见形态：

- `gpt_sovits.py`：模型和 engine 共用解释器，直接 import；
- `f5.py`：模型需要独立解释器，适配器启动一个 worker 子进程。

## 1. 最小步骤

```text
engine/
  models/
    adapters/
      my_tts.py          ← 新增
      _my_tts_worker.py  ← 可选，私有 worker（下划线开头不会被当成适配器）
    my-tts/              ← 模型树 / 权重 / cache
```

`my_tts.py`：

```python
from src.backends import BackendError
from src.config import Config
from src.workspace import Voice

NAME = "my-tts"
TITLE = "My TTS"
DESCRIPTION = "一句话说明能力与限制"

OPTIONS = [
    {
        "key": "steps",
        "label": "采样步数",
        "type": "int",
        "default": 16,
        "min": 4,
        "max": 64,
        "step": 1,
        "help": "越大越慢，通常越稳。",
    },
]

class MyBackend:
    name = NAME
    title = TITLE

    def __init__(self, *, model_root, device="cpu",
                 engine_root=None, options=None, python=None):
        self.root = Path(model_root)
        self.device = device
        self.options = dict(options or {})
        self.python = python

    def check(self) -> list[str]:
        return [] if self.root.is_dir() else [f"model tree not found: {self.root}"]

    def warm(self) -> None:
        ...

    def render(self, *, text, text_lang, reference, prompt_lang, voice, config):
        samples = ...              # float32 mono, [-1, 1]
        rate = ...                 # e.g. 24000
        return samples, rate

    def check_voice(self, voice: Voice, config: Config) -> list[str]:
        return []

    def close(self) -> None:
        ...

BACKEND = MyBackend
```

适配器是普通 Python 模块，不需要注册表、entry point 或装饰器。引擎启动时扫描目录，`status` 会把 `NAME/TITLE/DESCRIPTION/OPTIONS` 放进 `adapters`，插件据此渲染下拉框和参数表。

## 2. `OPTIONS` 是公开 schema

每个字段：

| 键 | 必填 | 说明 |
| --- | --- | --- |
| `key` | 是 | 唯一键，写入 `<name>.json` |
| `type` | 否 | `int` / `float` / `bool` / `choice`，默认 `float` |
| `default` | 建议 | 缺省值；文件缺失时使用 |
| `label` | 否 | 侧边栏显示名 |
| `help` | 否 | 一行说明 |
| `min` / `max` | 数值类型 | 范围，越界会被裁剪 |
| `step` | 数值类型 | 页面步进 |
| `choices` | `choice` | 可选值；非法值回退默认 |

示例：

```python
OPTIONS = [
    {"key": "cfg", "label": "CFG", "type": "float",
     "default": 2.0, "min": 0.0, "max": 5.0, "step": 0.1},
    {"key": "model", "label": "模型", "type": "choice",
     "default": "base", "choices": ["base", "small"]},
    {"key": "normalize", "label": "响度归一", "type": "bool",
     "default": True},
]
```

保存路径由 engine 决定：`engine/models/adapters/<name>.json`。不要自己另建配置文件，否则页面、`doctor` 和缓存失效逻辑会不一致。

## 3. 模型树与解释器

`backend_root` 留空时，engine 使用：

```text
engine/models/<adapter-name>/
```

如果模型需要另一个 Python（例如 F5-TTS 依赖不同 torch 版本），让适配器启动 worker：

```python
self.python = python or sys.executable
process = subprocess.Popen(
    [self.python, str(worker)],
    stdin=PIPE, stdout=PIPE, text=True, encoding="utf-8",
)
```

worker 用一行 JSON 收请求、回一行 JSON；`HF_HOME`、`PYTHONPATH` 等环境变量由适配器设置。这样 `src/` 永远不需要 import 那个模型的依赖。

设置页的「模型专用解释器」字段就是 `config.backend_python`；适配器构造时会收到 `python`。

## 4. 训练能力是可选的

只有适配器同时暴露 `prepare()` / `fit()` 时，`python -m src train` 才会调用它：

```python
def prepare(self, workspace, *, dataset=None, experiment="voice", python=None):
    ...

def fit(self, workspace, voice_id, *, epochs_s2=200, epochs_s1=30,
        batch=4, python=None, dry_run=False):
    ...
```

引擎的 `training/dataset.py` 只做通用切分，不包含任何模型逻辑。GPT-SoVITS 的预处理与训练脚本放在 `models/adapters/_gpt_sovits_prepare.py` / `_gpt_sovits_fit.py`，由适配器按需加载。

## 5. 检查清单

- [ ] `python -m src doctor` 能看到新适配器，且 `check()` 的缺失项可读；
- [ ] `python -m src status` 的 `model_options.schema` 正确；
- [ ] 保存参数后 `models/adapters/<name>.json` 有值；
- [ ] 改参数后下一句生效（cache key 包含文件 mtime）；
- [ ] `render()` 返回 float32 `[-1, 1]`，不是 int16；
- [ ] 空文本、缺参考音频、模型缺失时返回 `BackendError`，不要静默；
- [ ] 在 `engine/tests/test_adapters.py` 加 catalog/构造测试；
- [ ] 更新 `engine/docs/MODELS.md` 的能力与许可证说明。
