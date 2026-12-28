# MathFormula

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
![Platform](https://img.shields.io/badge/platform-Windows-blue)
![Python](https://img.shields.io/badge/python-3.10%2B-yellow)

一个给 Windows + Microsoft Office 用的小工具：输入 TeX 数学公式、设定字号，得到**透明背景的矢量 EMF**，可以直接复制到剪贴板，粘贴进 PowerPoint / Word。

公式由本机 TeX Live 的 LaTeX 排版，字形全部转成矢量轮廓，**不使用 Cambria Math，也不依赖 Word 内置公式编辑器**。

当前默认数学字体是 **Computer Modern**；界面中也可以切换 STIX Two Math 或 New TX Math。

![MathFormula 桌面应用](docs/screenshot.png)

## 它做什么

- 原生 Qt 桌面窗口，**不需要浏览器，也不会打开网页**（PySide6-Essentials）
- 界面文字：英文和数字使用 Cascadia Code（等宽），中文使用 Microsoft YaHei UI（无衬线）
- 窗口最小约 1000×510；缩小到阈值以下时自动切换为紧凑模式（隐藏页眉、示例、最近和页脚），只保留输入、参数、生成、高级设置和预览，不出现滚动条
- TeX → DVI → SVG（字形轮廓）→ EMF（由本项目自己写入的矢量路径）
- 字号以 pt 为单位，实际物理尺寸准确；放大到投影尺寸仍然清晰
- 背景透明，没有矩形白底
- 支持黑色/任意纯色、公式内局部颜色
- 支持一次排版多行公式（`aligned`、`gathered`、矩阵等）
- `\text{中文}` 可用（自动启用 CJKutf8，宋体风格）
- 数学字体可选：Computer Modern（默认）、STIX Two Math、New TX Math
- 渲染结果有缓存，同一个公式再次生成会很快
- PowerPoint：点“复制 EMF”，直接粘贴得到矢量图片
- Word：另有“复制到 Word（基线对齐）”按钮，使用 RTF 内嵌 EMF，并按 TeX 的 depth（基线以下深度）下移图片，使分式、积分上下限、下标与正文基线对齐
- 自动记住上次的公式、字号、样式、颜色、字体、最近记录和窗口大小

## 环境

运行桌面应用需要：

- Windows 10/11
- Python 3.10+（3.14 开发验证）
- PySide6-Essentials 6.x（Qt 6）
- TeX Live（任意近年版本，需要其中的 `latex` 和 `dvisvgm`）
- 需要 Microsoft Office（用于粘贴 EMF）

不需要 Node.js，不需要 Inkscape。

安装 Python 依赖：

```bat
python -m pip install PySide6-Essentials
```

如果 TeX Live 的 `bin\windows` 没有加入 PATH，可以在启动前设置：

```bat
set MATHFORMULA_TEX_BIN=D:\your\texlive\2026\bin\windows
```

## 启动

双击开始菜单或桌面上的 **`MathFormula`** 快捷方式（指向项目根目录的原生启动器 **`MathFormula.exe`**，自动寻找 `pythonw` 并启动 `desktop.py`，不需要固定 Python 路径）。

备用方式：项目根目录的 **`启动 MathFormula.bat`**，或手动 `python desktop.py`（调试时可看日志）。桌面应用不需要本地 HTTP 服务，也不会打开浏览器。

`MathFormula.exe` 由 `installer\launcher.c` 编译（`gcc -O2 -mwindows -o MathFormula.exe installer\launcher.c -lshlwapi`），换机器后若 Python 路径不同也无需重新编译。

## 安装与卸载

获取代码不需要 git：在 GitHub 仓库页面点 **Code → Download ZIP** 解压即可（或直接 `git clone`，效果相同）。

双击 **`安装 MathFormula.bat`** 可把它作为正式程序登记到本机。程序**不复制、不挪窝**，仍然留在当前文件夹：

- 自动创建/更新开始菜单和桌面快捷方式，指向当前目录的 `desktop.py`；
- 在“设置 → 应用 → 安装的应用”里登记条目（含版本号、图标、大小），可从那里一键卸载。

**`卸载 MathFormula.bat`** 或系统里的“卸载”按钮只移除快捷方式和登记条目；程序文件夹原样保留（不需要了可手动删除）。用户数据（`%LOCALAPPDATA%\MathFormula` 里的导言、缓存、历史记录）会先询问再删。

修改代码后无需重新“安装”——程序就在原地，快捷方式指向的就是最新代码。只有换文件夹或换电脑时才需要重新运行一次安装脚本。

## 使用

1. 在左侧输入 TeX，例如：

   ```tex
   \int_{-\infty}^{\infty} e^{-x^2}\,\mathrm{d}x = \sqrt{\pi}
   ```

   不需要写 `$...$`、`$$...$$`、`\(...\)`、`\[...\]`。

2. 设置字号（pt）、公式样式和数学字体：

   - **整行**：`\displaystyle`，分式、积分上下限用完整尺寸，适合独立公式。
   - **行内**：`\textstyle`，整体更紧凑，适合插在文字行里。
   - **数学字体**：默认 Computer Modern；也可以切换 STIX Two 或 New TX。

3. 点击“生成公式”，或按 `Ctrl+Enter`。

4. 生成后：

   - **复制 EMF**：剪贴板中是纯 EMF 数据。在 PowerPoint 里 `Ctrl+V`，会插入为一张可缩放的 EMF 图片。
   - **复制到 Word（基线对齐）**：剪贴板中是 RTF，内部嵌入了同一张 EMF；在 Word 正文中 `Ctrl+V`，会得到行内图片并按 TeX depth 调整垂直位置。适合 `\frac`、`\sum_{i=1}^{n}`、`x_i` 这类有下伸部分的公式。
   - **下载 .emf**：保存到本地。

> 两个按钮不能合并：实测把 EMF 和 RTF 同时放进剪贴板后，Word 仍能正确基线对齐，但 PowerPoint 会优先识别 RTF 并把公式糊进一个文本框里，而不是干净的可缩放图片。

PowerPoint 的文本框不支持行内图片（文字流里无法嵌图），粘贴进 PPT 的公式只能是独立形状，粘贴时无论光标在哪都一样。两个可行的替代：

- 把整句话连同公式一起渲染：公式里可以用 `\text{中文}`，例如 `\text{由高斯定理，}\nabla\cdot\mathbf{E}=0`，整行生成一张图再粘贴；
- 手动摆放公式图片后，与相邻文本框选中并“组合”，避免错位。

勾选“生成后自动复制 EMF”时，每次生成成功会自动把 EMF 放进剪贴板。

## 数学字体与宏包

默认使用 Computer Modern：

```tex
\usepackage{amsmath,amssymb,mathtools,bm,graphicx,xcolor}
```

切换到 STIX Two Math 时使用：

```tex
\usepackage{amsmath,mathtools,bm,graphicx,xcolor}
\usepackage{stix2}
```

切换到 New TX Math 时使用：

```tex
\usepackage{amsmath,mathtools,bm,graphicx,xcolor}
\usepackage{newtxtext,newtxmath}
```

STIX Two 和 New TX 自带数学符号字体。程序在选择现代字体时会自动处理旧导言区冲突，并在预览区显示提示：

- `amssymb`（以及它依赖的 `amsfonts`）会被忽略，因为现代字体已提供相应数学符号；
- 同时选择 STIX Two、`mathrsfs` 和 `esint` 时，`mathrsfs` 会被忽略，否则会超过 LaTeX 的 16 个 symbol font 上限。STIX Two 自带 `\mathscr`，`esint` 保留；
- 用户自己的 `\newcommand` 等定义会保留；只有下面这一处 STIX Two 兼容改写。
- STIX Two 的 Type1 包会把 `\boldsymbol{\nabla}` / `\bm{\nabla}` 错误映射成括号；程序会自动将其改写为 `\pmb{\nabla}`，所以 `\Grad`、`\Div`、`\Rot` 这类基于 `\boldsymbol{\nabla}` 的宏可以正常显示粗体 ∇。

例如下面这套物理公式导言可以直接使用：

```tex
\usepackage{mathrsfs, amssymb, esint}

\newcommand{\dd}{\mathrm{d}}
\newcommand{\Grad}{\boldsymbol{\nabla}}
\newcommand{\Div}{\boldsymbol{\nabla} \cdot}
```

在默认 Computer Modern 下所有宏包都会加载；选择 STIX Two / New TX 时程序会自动忽略冲突包并提示。若某个额外宏包明确要求 `amssymb` 的独有符号，可以选择 Computer Modern。

多行公式可以直接写 `aligned`：

```tex
\begin{aligned}
  a &= b + c \\
  d &= e^2
\end{aligned}
```

也接受整段 `align*` / `align` / `gather*` / `equation*` / `multline*` 环境，程序会把它转成适合包在行内数学盒中的形式。单独的编号/`\tag` 不保证保留（图片公式本身不显示编号）。

如果要用 `physics`、`siunitx`、`mhchem` 等宏包，在桌面应用的“高级设置 → 额外宏包 / 自定义命令”里写：

```tex
\usepackage{physics}
```

该内容会插在基础宏包之后、`\begin{document}` 之前。不要在这里写 `\begin{document}` / `\end{document}`。选择 STIX Two / New TX 时，与当前字体冲突的 `amssymb` 等宏包会被自动忽略并在预览区提示。

点击“保存”后，额外导言会立即写入应用设置，并同步到 `%LOCALAPPDATA%\MathFormula\preamble.tex`。它是全局设置，历史记录不再携带或覆盖它；关闭或重启应用后仍然保留。

公式内的局部颜色也会保留，例如：

```tex
\textcolor{red}{x^2} + \frac{a}{b}
```

## 输出与尺寸

- EMF 的坐标按 1200 dpi 写入，页面物理尺寸来自 LaTeX 盒子的宽高，单位换算到 0.01 mm。
- 20 pt 的公式并不代表“图片高 20 pt”；20 pt 是数学字号的尺寸。图片高度由公式内容（分式、上下限、伸缩括号等）决定。
- 图像本身没有白底。EMF 对 alpha 透明不支持，但未绘制的区域就是透明；界面上预览时用棋盘格表示透明区域。
- 预览中的公式颜色来自当前选择；如果公式内有 `\textcolor`，局部颜色也会显示。
- 渲染缓存位置：`%LOCALAPPDATA%\MathFormula\cache`。日志：`%LOCALAPPDATA%\MathFormula\mathformula.log`。缓存可以安全删除。
- 缓存键包含字体；切换数学字体会生成独立缓存。

## 命令行

同一个内核也提供命令行：

```bat
python cli.py "e^{i\pi}+1=0" -o euler.emf
python cli.py "\frac{a}{b}" --size 36 --inline -o frac.emf
python cli.py "x^2+y^2" --size 24 --color "#126b5a" -o q.emf
python cli.py "x^2+\alpha" --font stix2 -o stix.emf
```

`--font` 可取 `cm`（默认）、`stix2`、`newtx`。加入 `--preamble-file preamble.tex` 可以加载自定义宏包/宏；`--copy word` / `--copy emf` 在生成后把基线对齐 RTF / 纯 EMF 放上剪贴板；`--json` 输出机器可读信息。命令行不打开任何界面。

## 目录结构

```text
MathFormula/
├─ desktop.py                  原生桌面应用入口（PySide6 / Qt）
├─ mcp_server.py               MCP 服务器（AI Agent 无界面调用入口）
├─ app.py                      旧版网页模式（保留，备用）
├─ cli.py                      命令行入口
├─ MathFormula.exe              原生启动器（由 installer/launcher.c 编译）
├─ 启动 MathFormula.bat         双击启动桌面应用（备用）
├─ 安装 MathFormula.bat          安装到本机并登记卸载条目
├─ 卸载 MathFormula.bat          卸载（快捷方式 / 登记条目 / 可选用户数据）
├─ installer/                   安装与卸载脚本（PowerShell）
├─ requirements.txt            桌面应用 Python 依赖
├─ mathformula/
│  ├─ core.py                  TeX 包装、字体选项、编译、缓存、尺寸/深度解析
│  ├─ emf.py                   SVG 矢量路径 → EMF 写入器
│  └─ clipboard.py             Windows 剪贴板（EMF / RTF）
├─ static/                     旧版网页前端 + 应用 logo / 复选框 SVG
├─ assets/
│  ├─ mathformula.svg              最新图标源文件
│  └─ mathformula-tex.ico          桌面快捷方式图标（由 SVG 生成）
├─ docs/
│  ├─ screenshot.png           桌面应用截图
│  └─ icon.png                 最新图标预览
├─ tests/test_smoke.py         冒烟测试
└─ README.md
```

## MCP：让 AI Agent 直接调用

本仓库自带一个 MCP（Model Context Protocol）服务器，任何支持 MCP 的 AI Agent 都能无图形界面地发现并调用渲染能力：

```bash
pip install "mcp<2"
python mcp_server.py        # stdio 传输，挂在 agent 配置里即可
```

客户端注册示例（Claude Desktop 等通用写法）：

```json
{
  "mcpServers": {
    "mathformula": {
      "command": "python",
      "args": ["D:/path/to/MathFormula/mcp_server.py"]
    }
  }
}
```

词元工坊（DSH）用户：仓库里 `dsh-bundle/` 是纯配置 bundle，但其中的路径**只是示例**。在本机跑一次 `安装 MathFormula.bat`（它会自动探测 Python 并重新生成 `dsh-bundle/cordis.patch.yml`），然后在词元工坊的 **Plugins → Add plugin** 里选择 `dsh-bundle` 文件夹即可。其他 MCP 客户端（如 Claude Desktop）则手动把上面 JSON 里的路径改成自己的实际路径。

提供四个工具：

- `render(tex, size_pt, display, color, font, preamble)` —— 渲染并返回 JSON：EMF/SVG 文件路径、完整 SVG 源码、宽/高/**深度**（基线对齐用）、缓存命中与宏包冲突警告；
- `copy_to_clipboard(emf_path, target, width_pt, height_pt, depth_pt)` —— 把渲染结果放上剪贴板：`target="word"` 为基线对齐 RTF（Word 行内粘贴），`target="emf"` 为纯 EMF（PowerPoint 用）；
- `status()` —— 检查 TeX Live 是否就绪；
- `fonts()` —— 列出可用数学字体。

命令行同样支持复制：`--copy word`（基线对齐）/ `--copy emf`。

渲染核心不依赖 Qt，纯 Python + TeX Live 即可运行，适合服务器等无图形环境。

## 旧版网页模式（备用）

如果仍需要使用原来的浏览器界面，可以在项目目录运行：

```bat
python app.py
```

它会绑定 `127.0.0.1` 并打开浏览器；默认数学字体同样为 Computer Modern。桌面应用和命令行不经过这个本地服务。

## 故障排查

**启动后没有窗口 / 提示缺少 PySide6**

安装桌面依赖：

```bat
python -m pip install PySide6-Essentials
```

也可以先用 `python desktop.py` 在终端启动，查看具体报错。

**显示“LaTeX 未就绪”**

确认 TeX Live 安装目录的 `bin\windows`（或 `bin\win64`）下存在这两个文件：

```text
<path-to-texlive>\<year>\bin\windows\latex.exe
<path-to-texlive>\<year>\bin\windows\dvisvgm.exe
```

例如 `C:\texlive\2025\bin\windows\latex.exe`。程序会自动在 `PATH`、`C:\texlive`、`D:\texlive` 等常见位置寻找；都没有时，把实际目录写入 `MATHFORMULA_TEX_BIN` 环境变量。修改后重新启动应用。

**生成失败**

错误对话框里包含 LaTeX 的错误摘要；点“显示详细信息”可以看到日志。常见原因：

- 括号不配对
- 用了未加载的宏包（在“高级设置”中添加 `\usepackage{...}`）
- 使用了当前数学字体无法自动兼容的其它符号宏包
- 环境名写错
- 直接把 PDF 字体/特殊宏包所需的命令拿来用了

**复制失败**

Windows 剪贴板同一时刻只能被一个程序占用。稍等一秒再点，或先关闭正在占用剪贴板的程序。日志在 `%LOCALAPPDATA%\MathFormula\mathformula.log`。

**公式在 Word 里偏高**

这是普通行内图片的通用问题。请使用“复制到 Word（基线对齐）”，不要只复制 EMF。如果仍然不准，通常是字号与正文不一致，调整字号后重新生成即可。

## 实现说明

- LaTeX 以 `-no-shell-escape` 运行，不能通过公式执行系统命令。
- 桌面应用只在本机运行，不启动 HTTP 服务，不发起网络请求。
- 旧网页模式只绑定 IPv4 回环地址，不提供远程访问。
- EMF 写入器支持 dvisvgm 输出的 M/L/H/V/C/S/Q/T/Z 路径命令、`use`、`rect`、变换和 group 级填充色。
- 基线补偿使用 LaTeX 盒子的 `\dp` 值（转换为 Word 的 1/72 in 点），以 RTF `\dn` 写入剪贴板。
- 应用左上角 logo 和窗口图标使用 `static/favicon.svg` / `assets/mathformula-tex.ico`；二者均来自 `assets/mathformula.svg`。
- 渲染结果以“归一化公式 + 字号 + 样式 + 颜色 + 字体 + 额外导言区”的 SHA-256 前 24 位作缓存键。

## 版本

当前版本 `1.3.2`。
