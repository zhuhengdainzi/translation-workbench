# 译文工作台

Windows 桌面翻译工具。支持英文 PDF、TXT 和粘贴文本，输出简体中文或逐段中英对照 PDF。

- 可使用本地 Argos 模型，也可连接 DeepL、DeepSeek 或 OpenAI。
- PDF 支持按原页版式导出，也支持单栏重排。行业术语表可在软件中编辑。
- 当前源码版本为 v1.1.6。运行方法和目录说明见 [使用说明](使用说明.txt)。

源码中的 `Launcher.cs` 是 Windows 启动器。`package.py` 用于构建便携包，需要准备 Windows Python 运行时及项目依赖。`fetch_model.py` 用于获取离线模型。使用 API 翻译时，在工作台的设置中配置自己的密钥。

## 许可

本项目源码采用 [MIT 许可证](LICENSE)。Windows 便携包附带的英译中离线模型及第三方运行库沿用各自许可，具体说明见包内的 `Translator/offline/THIRD-PARTY-NOTICES.txt` 和各依赖的许可文件。
