# Windows 编译与发布

## 所需环境

- Windows x64，完整安装的 Python 3.12 x64，包含 Tcl/Tk 和 pip。打包使用该 Python 安装中的运行文件和依赖。
- Git，以及 Windows 的 .NET Framework 4.x C# 编译器。脚本使用 `C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe`。
- 下载依赖和离线模型需要联网。

## 准备源码和依赖

打包脚本将源码目录的上一级作为工作目录。在 PowerShell 中执行：

~~~powershell
$project = Join-Path (Get-Location).Path 'TranslationWorkbench-build'
git clone https://github.com/zhuhengdainzi/translation-workbench.git (Join-Path $project '源码')
Set-Location (Join-Path $project '源码')

py -3.12-64 -c "import struct, tkinter; assert struct.calcsize('P') == 8; print(tkinter.TkVersion)"
py -3.12-64 -m pip install pdfplumber pypdf pypdfium2 pillow reportlab certifi packaging typing-extensions

$wheels = Join-Path $project '构建\离线依赖'
New-Item -ItemType Directory -Force $wheels | Out-Null
py -3.12-64 -m pip download --only-binary=:all: --dest $wheels ctranslate2==4.9.2 sentencepiece==0.2.1
py -3.12-64 fetch_model.py (Join-Path $wheels 'translate-en_zh-1_9.argosmodel')
~~~

`fetch_model.py` 会核对模型的 SHA-256。若网络不支持分段下载，可从 [Argos 官方地址](https://data.argosopentech.com/argospm/v1/translate-en_zh-1_9.argosmodel) 下载到同一目录，构建时仍会校验。

## 生成 EXE 和 ZIP

在同一 PowerShell 窗口、同一源码目录中执行：

~~~powershell
py -3.12-64 package.py --stage-only
$bundle = Join-Path $project '构建\Translator'
Copy-Item -LiteralPath 'LICENSE' -Destination (Join-Path $bundle 'LICENSE')
py -3.12-64 -c "import package; package.archive()"

$zip = Join-Path $project '译文工作台_Windows便携版_本地翻译版.zip'
py -3.12-64 -m zipfile -t $zip
Get-FileHash -LiteralPath $zip -Algorithm SHA256
~~~

- 启动器位于 `构建\Translator\译文工作台.exe`。它依赖同目录下的 `app`、`runtime` 和 `offline`，请用完整 ZIP 分发。
- 在新位置完整解压 ZIP 并运行 EXE。通过「文件 → 导出示例」检查 PDF 输出，再粘贴一段英文验证本地翻译。
- 发布时，在 GitHub 为相应源码创建版本标签，在 Release 上传 ZIP 和 SHA-256 校验文件。保留包内的项目许可证及第三方许可说明。
