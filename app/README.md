# 你好，Mosaico / Hello Mosaico 网页参考

这是唯一保留的完整网页预览，硬件状态为模拟数据。它直接读取 `../components/app_factory/ui/`，不复制场景、翻译、字体或图片。

在项目根目录运行 `python3 -m http.server 8080 --bind 127.0.0.1` 后访问 [本地预览](http://127.0.0.1:8080/app/)。`?lang=en` 查看英文。

`source/preview.html` 和 `icons.js` 只供资产生成器使用，内嵌字体保证 file URL 生成稳定；按需读取。许可证在原生 `ui/assets/first_use/OFL-Doto.txt` 和 `ui/fonts/`。
