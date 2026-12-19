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
| `plugin/test/`、`engine/tests/` | 模拟宿主、界面交互、协议及引擎单元测试 |

插件在发送语音前检查协议版本和引擎目录。工具收到入队确认后即可返回。引擎按片段合成并播放，上一句播放结束后再开始下一句。字幕端口独立运行，设为 0 即关闭。

详见[协议与配置](../engine/docs/ARCHITECTURE.md)和[音色工作流](../engine/docs/VOICE_CLONING.md)。
