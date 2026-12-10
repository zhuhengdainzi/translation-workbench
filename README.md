# 译文工作台

译文工作台是 Windows 桌面翻译工具，支持英文 PDF、TXT 和粘贴文本，可导出简体中文或逐段中英对照 PDF。可使用 Argos 本地翻译，也支持使用自己的 DeepL、DeepSeek 或 OpenAI API 密钥。

## 下载和安装

1. 在 [GitHub Releases](https://github.com/zhuhengdainzi/translation-workbench/releases) 下载 Windows x64 便携版 ZIP。
2. 完整解压，在 `Translator` 文件夹中双击「译文工作台.exe」。将同目录下的 `app`、`runtime` 和 `offline` 文件夹与启动器一起保留。
3. 如果电脑上有 `F:\中英互译`，工作台会将其作为工作目录和默认导出位置。

## 使用方法

- **翻译文件**。选择 PDF 或 TXT，再选「仅中文译文」或「逐段中英对照」，点击「开始翻译」并选择保存位置。文本型 PDF 可选择「按原页版式」或「单栏重排」。扫描版 PDF 请先进行 OCR。
- **翻译粘贴文本**。在「粘贴英文」页粘贴原文，译文会在下方显示，可复制或另存 PDF。
- **指定术语**。在主界面选择行业术语表，点「编辑术语表」新增或修改译法。保存后，同一分类的后续翻译会使用匹配的词条。
- **使用本地翻译**。按需下载版首次翻译时会检查本地模型。模型缺失时自动下载约 71 MB，校验并安装后接着翻译。模型保存在当前 Windows 用户的 `%LOCALAPPDATA%\TranslatorWorkspace\models`，以后可断网使用。完整离线包已含模型。
- **连接在线翻译**。进入「设置 → 翻译设置」，选择服务商，粘贴自己的 API 密钥并保存。

文件选择、模型更新和其他细节见 [完整使用说明](使用说明.txt)。

## 编译与发布

在 Windows x64 上从源码构建启动器和便携 ZIP，请按 [编译与发布指南](docs/BUILD.md) 操作。GitHub 的 **Code** 页可以浏览和下载源码，**Releases** 页提供便携安装包和 SHA-256 校验文件。

## 源码导航

- [app.py](app.py) 是桌面界面和翻译流程。
- [translate.py](translate.py) 和 [positioned.py](positioned.py) 负责文本提取、在线翻译和 PDF 排版。
- [local_engine.py](local_engine.py) 和 [glossary.py](glossary.py) 负责本地模型及术语处理。
- [Launcher.cs](Launcher.cs) 是 EXE 启动器。[package.py](package.py) 和 [fetch_model.py](fetch_model.py) 用于打包和下载离线模型。

## 许可

本项目源码采用 [MIT 许可证](LICENSE)。Windows 便携包附带的模型和运行库沿用各自许可，见包内的 `Translator/offline/THIRD-PARTY-NOTICES.txt` 和各依赖的许可文件。
