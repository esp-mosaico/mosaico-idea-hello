# mosaico_audio

可独立引用的 BSP 音频服务，公共接口为 `include/factory_audio.h`。ESP-IDF 使用 `PRIV_REQUIRES mosaico_audio`，设置 `MOSAICO_BSP_ROOT` 选择固定 BSP；组件自行声明 codec 依赖。

同一个硬件 worker 依次调用 `create()`、空闲时 `set_volume()`、`request()` 和周期 `tick()`。一次 tick 处理最多 20 ms PCM，codec I/O 会等待驱动；不要从渲染回调调用。状态指针归音频对象，跨任务需要复制并自行同步。

支持提示音、16 kHz / 16-bit / 单声道录音及回放。三秒 PCM 占 96,000 B PSRAM。`cancel()` 保留已成功录下的部分；预热期停止没有可回放内容。回放附 120 ms 静音尾部。`destroy()` 停止操作、清零并释放 PCM；BSP 继续持有 codec 句柄。

底层 codec 的 `open()` 失败也可能已经启用 I2S；服务会为每次打开尝试执行配对关闭，避免初始化失败后占用音频通路。故障注入检查覆盖此部分初始化路径及随后重新打开。

一个任务独占服务及底层 codec；其他音频使用方应先完成资源交接。实机复测提示音、三秒录音、提前停止后的回放、静音和离页释放。

PC CMake 提供 `mosaico_audio_types` 接口 target，供模拟器共用状态和枚举；不包含 BSP codec 的实机实现，模拟行为由使用方提供。
