# Windows 编译与发布

## 所需环境

- Windows 64 位和完整安装的 Python 3.12 x64。Python 安装应包含 Tcl/Tk 和 pip，构建脚本会复制这个 Python 安装中的运行文件和依赖。不要使用嵌入式 Python ZIP 或虚拟环境的解释器作为打包解释器。
- Git，以及 Windows 自带的 .NET Framework 4.x C# 编译器。脚本使用 `C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe` 编译启动器。
- 下载依赖和离线模型时需要联网。

## 准备源码和依赖

打包脚本将源码目录的上一级作为工作目录。以下示例把源码克隆到一个新的构建目录，原有安装可以继续使用。

```powershell
$project = Join-Path (Get-Location).Path 'TranslationWorkbench-build'
git clone https://github.com/zhuhengdainzi/translation-workbench.git (Join-Path $project '源码')
Set-Location (Join-Path $project '源码')

# 确认使用的是完整的 Python 3.12 x64。
py -3.12-64 -c "import struct, tkinter; assert struct.calcsize('P') == 8; print(tkinter.TkVersion)"
py -3.12-64 -m pip install pdfplumber pypdf pypdfium2 pillow reportlab certifi packaging typing-extensions

$wheels = Join-Path $project '构建\离线依赖'
New-Item -ItemType Directory -Force $wheels | Out-Null
py -3.12-64 -m pip download --only-binary=:all: --dest $wheels ctranslate2==4.9.2 sentencepiece==0.2.1
```

## 生成按需下载模型的便携 ZIP

在同一 PowerShell 窗口、同一源码目录中执行。

```powershell
py -3.12-64 package.py --lightweight

$zip = Join-Path $project '译文工作台_Windows便携版_按需下载模型.zip'
py -3.12-64 -m zipfile -t $zip
Get-FileHash -LiteralPath $zip -Algorithm SHA256
```

- 启动器是 `构建\Translator\译文工作台.exe`。它依赖同目录下的 `app`、`runtime` 和 `offline`，分发时请使用完整 ZIP。
- 在新位置完整解压 ZIP 并运行 EXE。可用「文件 → 导出示例」检查 PDF 输出，再粘贴一段英文验证本地翻译。
- 发布时在 GitHub 上为对应源码创建版本标签，在 Release 上传 ZIP 和 SHA-256 校验文件。保留包内的项目许可证及第三方许可说明。

## 生成完整离线包

需要在无网络的电脑上首次运行时，先下载并校验模型，再打包。

```powershell
py -3.12-64 fetch_model.py (Join-Path $wheels 'translate-en_zh-1_9.argosmodel')
py -3.12-64 package.py
```
