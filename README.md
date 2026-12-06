# 译界 v3.0

[中文](README.md) | [English](README_EN.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.8%2B-3776AB.svg)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Platform-Windows-0078D4.svg)]()
[![Version](https://img.shields.io/badge/Version-3.0.0-2ea44f.svg)](CHANGELOG.md)

> 实时屏幕翻译工具 · 面向游戏 / 视频 / 网页场景

自动捕获屏幕文字 → OCR 识别 → 翻译 → 覆盖显示在原文位置。支持全屏 / 应用窗口 / 选区三种翻译模式，集成 AI 翻译引擎，提供丰富的性能与界面自定义选项。

v3.0 新增**黄金级引擎**（DXGI 加速 + 增量 OCR + 多尺度识别 + 时空滤波 + SQLite 缓存），翻译速度和准确度大幅提升。

## 界面预览

| 主界面 | 译文汇总 | 病毒风险提示 |
|:---:|:---:|:---:|
| ![主界面](docs/screenshot-main.png) | ![译文汇总](docs/screenshot-reading.png) | ![病毒风险](docs/screenshot-risk.png) |

## 功能特性

### 三种翻译模式

| 模式 | 场景 | 说明 |
|------|------|------|
| **全屏翻译** | 网页、桌面应用 | 捕获整个屏幕，识别所有可见文字并翻译 |
| **应用翻译** | 游戏、全屏应用 | 选择目标窗口，仅翻译该窗口内容 |
| **选区翻译** | 视频字幕、特定区域 | 框选屏幕区域，仅翻译区域内文字，支持重新选框 |

### 黄金级引擎（v3.0 新增）

DXGI Desktop Duplication 截图 + 脏矩形增量 OCR + 多尺度识别 + 时空滤波 + SQLite 缓存。相比旧方案（mss + RapidOCR），每帧处理时间从 7.3 秒降至 1.5 秒以内。

| 特性 | 说明 |
|------|------|
| **DXGI 高速截图** | Windows 10 1903+ 原生 API，热路径 0.1-6ms（mss 为 25-40ms） |
| **脏矩形增量 OCR** | 只对屏幕变化区域做 OCR，静态内容跳过 |
| **多尺度识别** | 全屏低分辨率快速检测 → 文字区域高分辨率识别，兼顾速度与小字体准确率 |
| **时空滤波** | 连续 N 帧确认文字稳定性，过滤单帧识别噪声 |
| **SQLite 翻译缓存** | 命中率 80%+ 的重复内容直接取缓存，零延迟 |
| **旧方案兼容** | 可在设置中一键切换回 mss 兼容模式 |

> 黄金级引擎需要 Windows 10 1903+ 和 `dxcam` 库。不满足条件时自动回退到兼容模式。

### 多翻译引擎

- **AI 翻译**（推荐）：支持 OpenAI 兼容接口（OpenAI / 豆包 / 国内中转），批量翻译，准确度高
- **百度翻译**：需配置 API 密钥
- **有道翻译**：需配置 API 密钥，国内速度快
- **DeepL**：需配置 API 密钥
- **MyMemory 免费翻译**：免配置，即开即用

### 性能优化

- **OCR 加速**：基于 RapidOCR + ONNX Runtime，参数可调（检测阈值、分辨率、置信度）
- **模型预热**：启动时后台加载 OCR 模型，避免首次翻译冷启动
- **画面变化检测**：全屏模式下仅在画面变化时重新翻译，节省资源（MAD 算法，抗光标闪烁）
- **动态循环间隔**：根据处理速度自动调整截图间隔
- **翻译缓存**：避免相同内容重复请求翻译 API

### 翻译质量

- **段落合并算法**：两阶段策略（水平分区 + 垂直合并），将散落的文字行合并为完整段落再翻译
- **文本兼容性检查**：基于语言脚本类型判断相邻行是否属于同段落
- **URL / 代码过滤**：自动过滤 URL、文件路径、代码符号等无意义内容
- **重叠检测**：翻译弹层自动避让，防止同位置文字叠加

### 界面定制

- **匹配原字体大小**：翻译结果自动适配原文字号（默认开启）
- **弹层样式可调**：背景不透明度、字号比例、圆角、边距、间距均可自定义
- **一键初始化**：首次启动引导 + 随时重新初始化
- **中英双语界面**：支持中文 / English 界面切换
- **系统托盘**：最小化到托盘，快捷启停

## 快速开始

### 下载可执行文件

从 [Releases](../../releases) 下载压缩包，解压后双击 `译界.exe` 即可（无需安装 Python 环境）。**首次使用请先看包内的《使用说明.html》。**

> **⚠️ 关于杀毒软件误报**
>
> 本程序未做代码签名，用的是 PyInstaller 打包，杀毒软件和 Windows SmartScreen 有一定概率误报为「未知发布者」或「病毒」。
> 这是**无签名 exe 的常见现象**，不是真的中招。如果你不放心：
> - 用 VirusTotal 上传查一下；
> - 或者直接看源码自己打包（见下方「从源码运行」）。
>
> 另外：**不要用微信/QQ 直接传压缩包**。这类软件会给文件打上「来自网络」的标记（Zone.Identifier），解压后 SmartScreen 更容易拦截。建议传网盘或用 GitHub Releases 下载。

### 从源码运行

```bash
# 1. 克隆仓库
git clone https://github.com/yvluo2877/yijie-translens.git
cd yijie-translens

# 2. 安装依赖
pip install -r requirements.txt

# 3. 运行
python -m shiyi
```

> 环境要求：Python 3.8+，Windows 系统

## 使用指南

### 首次启动

首次运行会弹出初始化引导：

1. 选择软件界面语言（中文 / English）
2. 选择默认翻译源
3. 选择翻译预设（性能 / 综合 / 精细）

完成后自动重启应用。也可在设置中点击「初始化」按钮重新配置。

### 基本流程

1. 启动后，左上角显示「译界」标题和设置齿轮按钮
2. 点击齿轮进入设置，在「翻译源」页选择翻译引擎并配置密钥
3. 在「性能」页选择截图引擎（DXGI 高速 / mss 兼容）和翻译预设
4. 返回主页，选择翻译模式（全屏 / 应用 / 选区）
5. 点击模式卡片开始翻译，翻译结果实时覆盖在原文位置

### 快捷键

| 快捷键 | 功能 |
|--------|------|
| `F6` | 开始 / 停止翻译 |
| `Esc` | 停止当前翻译任务 |

### AI 翻译配置

在设置 → 翻译源中选择「AI 翻译」，填写：

| 字段 | 说明 | 示例 |
|------|------|------|
| API 地址 | OpenAI 兼容的 API 端点 | `https://api.openai.com/v1` |
| API 密钥 | 你的密钥 | `sk-...` |
| 模型名称 | 使用的模型 | `gpt-4o-mini` |

内置快捷预设：OpenAI、豆包等，点击即可自动填充。

### 选区翻译

1. 选择「选取翻译」模式
2. 点击卡片后用鼠标框选屏幕区域
3. 翻译开始后，点击「重新选框」按钮可重新选择区域

## 设置项说明

所有设置自动保存到 `config.json`，可在设置中一键初始化恢复默认。

### 常规设置

| 设置项 | 说明 | 默认值 |
|--------|------|--------|
| 软件语言 | 中文 / English | 中文 |
| 默认翻译源 | AI / 百度 / 有道 / DeepL / MyMemory | MyMemory |
| 翻译预设 | 性能 / 综合 / 精细 | 综合 |

### 性能设置

| 设置项 | 说明 | 默认值 |
|--------|------|--------|
| 截图引擎 | DXGI 高速（推荐）/ mss 兼容 | DXGI |
| OCR 预热 | 启动时预加载模型 | 开 |
| 画面变化检测 | 仅画面变化时翻译 | 开 |
| 动态循环间隔 | 自适应截图频率 | 开 |
| 翻译缓存 | SQLite 缓存翻译结果 | 开 |
| 增量 OCR | 只处理脏矩形区域 | 开 |
| 多尺度识别 | 低分辨率快检 + 高分辨率精识 | 开 |
| 时空滤波 | 连续帧确认文字稳定性 | 开 |
| 全屏分辨率上限 | OCR 图像缩放尺寸 | 1152px |
| 检测阈值 (box_thresh) | 越高越快，可能漏字 | 0.55 |

### 界面设置

| 设置项 | 说明 | 默认值 |
|--------|------|--------|
| 匹配原字体大小 | 适配原文字号 | 开 |
| 背景不透明度 | 弹层透明度 | 85% |
| 字号比例 | 翻译文字缩放 | 72% |
| 背景圆角 | 弹层圆角 | 5px |
| 水平/垂直边距 | 弹层内边距 | 14px / 12px |
| 弹层最小间距 | 防止标签重叠 | 4px |

## 项目结构

```
译界/
├── shiyi/
│   ├── __main__.py             # 入口
│   ├── config.py               # 配置管理 + 预设定义
│   ├── translation.py          # 翻译核心（多引擎 + AI 批量翻译 + 长句拆分）
│   ├── capture.py              # mss 兼容截图 + 窗口枚举
│   ├── dxgi_capture.py         # DXGI 高速截图 + 脏矩形检测（黄金级）
│   ├── worker.py               # 后台翻译线程（OCR + 段落合并 + 增量 OCR）
│   ├── ocr_advanced.py         # 多尺度 OCR + 时空滤波（黄金级）
│   ├── translate_cache.py      # SQLite 翻译缓存（黄金级）
│   ├── risk.py                 # MOD 风险规则判定（评论/订阅比、评论区状态）
│   ├── workshop.py             # Steam 创意工坊：链接解析 + 公开接口取数 + 整理给 AI
│   ├── api_stats.py            # API 调用次数 / token 统计
│   ├── state.py                # 翻译状态封装
│   ├── i18n.py                 # 多语言框架（中文 / English）
│   ├── logo.py                 # Logo 加载与白角处理
│   └── ui/
│       ├── settings_window.py  # 主界面 + 设置面板
│       ├── reading_page.py     # 译文汇总页（可折叠、一键清空）
│       ├── risk_panel.py       # 病毒风险面板
│       ├── collapse.py         # 左侧折叠条（译文 / 风险两个箭头）
│       ├── workshop_dialog.py  # 创意工坊分析窗口
│       ├── overlay.py          # 翻译覆盖层
│       ├── floating_ball.py    # 悬浮球
│       ├── region_selector.py  # 区域选择器
│       ├── theme.py            # 统一视觉令牌（颜色 / 圆角 / 控件样式）
│       └── game_dict_dialog.py # 术语词典编辑器
├── assets/                     # 图标资源
├── data/                       # 默认游戏词典（缓存库运行时生成，不提交）
├── docs/                       # 文档配图
├── tests/                      # 测试脚本
├── tools/
│   ├── offline_checks.py       # 离线回归自检（14 项，不需要联网和 API Key）
│   ├── make_release.py         # 组装发布目录 + 打压缩包
│   └── make_logo.py            # 生成图标
├── shiyi_portable.spec         # PyInstaller 打包配置（便携版）
├── requirements.txt
└── README.md
```

## 开发

### 运行测试

```bash
python -m pytest tests/
```

### 打包为可执行文件

```bash
pip install pyinstaller
pyinstaller shiyi.spec --clean --noconfirm
# 输出：dist/译界.exe
```

## 技术栈

- **GUI 框架**：PySide6（Qt for Python 6）
- **OCR 引擎**：RapidOCR + ONNX Runtime
- **翻译接口**：requests（HTTP 连接池复用）+ 多源回退链
- **屏幕捕获**：DXGI Desktop Duplication（黄金级）/ mss（兼容）
- **图像处理**：Pillow + NumPy
- **翻译缓存**：SQLite（WAL 模式）
- **多语言**：自研 i18n 框架

## 来源与致谢

本项目基于 **[Tangruwo/shiyi-overlay-trans](https://github.com/Tangruwo/shiyi-overlay-trans)**（原「时译」，MIT License）二次开发。原项目的 OCR 管线、截图方案、翻译引擎框架和界面骨架都来自上游，LICENSE 中的原始版权声明已完整保留。

在此基础上新增 / 重写的部分：

| 模块 | 说明 |
|------|------|
| **创意工坊分析** | 粘贴 Steam 创意工坊链接 → 走官方公开接口取真实数据 → AI 解读安全性与玩法，不抓评论、不编造 |
| **病毒风险提示** | 基于评论/订阅比值、评论区是否关闭等规则判定，可选 AI 复核 |
| **译文汇总页** | 左侧独立阅读页，可折叠、可一键清空、默认鼠标穿透不挡游戏操作 |
| **黄金级引擎** | DXGI 截图 + 脏矩形增量 OCR + 多尺度识别 + 时空滤波 + SQLite 缓存 |
| **界面重做** | 新的视觉令牌体系、折叠箭头、悬浮球、一键退出 |

如果你要 fork 或二次开发，建议也保留对上游的署名。

## 许可证

[MIT License](LICENSE)
