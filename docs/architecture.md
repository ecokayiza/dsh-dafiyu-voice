# 模块索引

| 路径 | 职责 |
| --- | --- |
| `plugin/lib/client.js` | 设置页、模型参数校验、试听和状态提示 |
| `plugin/lib/index.js`、`config.js`、`fs.js` | 插件注册、配置同步、离线音色列表和文件写入 |
| `plugin/lib/tool.js`、`service.js`、`engine.js` | 语音队列、进程管理和本地 TCP 通信 |
| `engine/src/server.py`、`protocol.py`、`engine.py` | 协议检查、串行调度、模型缓存和合成 |
| `engine/src/speech.py`、`audio.py`、`playback.py`、`subtitles.py` | 分段、WAV 编解码、顺序播放和字幕 |
| `engine/src/workspace.py`、`training/dataset.py` | 音色导入导出、录音切片与训练清单 |
| `engine/models/adapters/` | GPT-SoVITS、F5-TTS 和各自的辅助脚本 |
| `plugin/test/`、`engine/tests/` | 仅限本机，不随仓库分发。覆盖模拟宿主、界面交互、协议及引擎单元测试 |

插件在发送语音前检查协议版本和引擎目录。`speak` 入队即返回。`text` 决定分段、语言和发音。可选的 `subtitle` 映射到协议字段 `display`，整句播放期间显示译文。默认逐段显示原文。字幕端口设为 0 即关闭。

`server.py` 先监听端口。监听线程直接响应 `ping`，单个工作线程预热模型并按序处理其他请求。播放线程独立运行，播放当前句时可预先排入下一句。片段异常时返回段号和语言，已入队的有效音频继续播放，未完成的整句不写入 WAV。

详见[协议与配置](../engine/docs/ARCHITECTURE.md)和[音色工作流](../engine/docs/VOICE_CLONING.md)。

`speech.language_parts` 统一处理自动和指定语言的分段。声明 `native_mixed` 的适配器可以接收 `auto` 混合句。引擎按首个中日语片段选择参考。GPT-SoVITS 使用 `cut0` 整句合成，静音或过短时在剩余次数内按语种恢复。恢复结果整句入队，沿用原字幕。其他适配器继续接收单语片段。

自动模式下，若音色声明的 GPT-SoVITS 权重不可用，状态字段 `voice.weights_fallback` 提醒设置页显示基础模型提示。

全局配置 `version` 默认 `v5turbo`，可切回 `v2`。插件用 `weightsVersion` 映射到该字段。音色微调权重严格按版本取用，不会跨版本回退。
