# 译界 TransLens · AI 交接文档

> ⚠️ **本文已归档（写于 v3.0 阶段），部分内容过时。**
> 最新、经核对的交接文档见 **`docs/项目交接文档.md`**（v3.20 基准）。
> 已知过时点：本文称"有单实例检查"（实际没有）、"未推送到远程"（已推送并发布 Releases）、"GitHub Releases 不提供"（已提供）、以及多处行数与页签数量（现为 5 个页签）。

> 写给接手这个项目的 AI / 开发者。目标是让你在 15 分钟内搞清楚「有什么功能、代码在哪、哪些地方不能碰」。
> 所有路径均为项目根目录相对路径。项目根：`shiyi-translator/`

---

## 0. 三十秒速览

| 项 | 值 |
|---|---|
| 是什么 | Windows 实时屏幕翻译工具（截屏 → OCR → 翻译 → 回显） |
| 名字 | 「译界」/ TransLens，包名 `shiyi`，版本 3.20 |
| 技术栈 | PySide6（Qt6）+ RapidOCR/ONNX + DXGI 截图 + SQLite 缓存 |
| 入口 | `python -m shiyi`，代码入口 `shiyi/__main__.py` |
| 规模 | 源码约 1.7 万行，35 个 Python 文件 |
| 协议 | MIT，基于 `Tangruwo/shiyi-overlay-trans` 二次开发（上游署名必须保留） |
| 平台 | Windows 10/11；DXGI 需 1903+，不满足自动回退 mss |
| 语言方向 | 英 / 日 / 韩 → 中文（可配置源语言与目标语言） |

---

## 1. 建议的阅读顺序

不要从 `shiyi/ui/settings_window.py`（3126 行）开始读，会淹。按这个顺序：

1. **`README.md`** —— 功能全貌与设置项默认值（最准的产品文档）
2. **`shiyi/config.py`** —— `DEFAULT_CONFIG` 是行为的"总纲"，每个开关的默认值都在这
3. **`shiyi/worker.py` → `class TranslationWorker` 的 `run()`** —— 整个翻译链路的骨架
4. **`shiyi/ui/settings_window.py` → 搜 `_nav_buttons`** —— 界面结构（4 个页签）
5. **`tools/offline_checks.py`** —— 15 项回归用例，等于一份"哪些行为是约定"的清单

---

## 2. 完整文件地图

### 2.1 入口与配置

| 路径 | 行数 | 职责 |
|---|---:|---|
| `shiyi/__main__.py` | 93 | 进程入口。解析 `--setup-ai` 等参数、单实例检查、打开使用说明 |
| `shiyi/config.py` | 308 | `DEFAULT_CONFIG` 全量默认值、路径常量（`RES_DIR` / `CONFIG_FILE`）、`load_config` / `save_config`、**配置迁移（`ui_defaults_v`）** |
| `shiyi/state.py` | 78 | `TranslationState`，翻译是否进行中、当前模式等运行态 |
| `shiyi/i18n.py` | 593 | 中英文案字典 + `tr()`；所有界面文字必须走这里 |
| `shiyi/api_stats.py` | 43 | API 调用次数 / token 计数（内存态，供译文页标题显示） |

### 2.2 核心管线（翻译链路）

| 路径 | 行数 | 职责 | 改动风险 |
|---|---:|---|:---:|
| `shiyi/worker.py` | 1015 | **`TranslationWorker(QThread)`**：截图 → 变化检测 → OCR → 段落合并 → 翻译 → 发信号。另含 `_text_compatible`（语言脚本判断）、`_ends_with_sentence` 等合并辅助 | 高 |
| `shiyi/translation.py` | 806 | 多引擎翻译：AI（OpenAI 兼容）/ 百度 / 有道 / DeepL / MyMemory，批量、长句拆分、多源回退链 | 高 |
| `shiyi/capture.py` | 289 | mss 截图、窗口枚举、`PrintWindow(PW_RENDERFULLCONTENT)` 窗口抓帧、`find_steam_window` | 中 |
| `shiyi/dxgi_capture.py` | 238 | DXGI Desktop Duplication 高速截图 + `is_available()` 能力探测 + 预热 + 脏矩形 | 中 |
| `shiyi/ocr_advanced.py` | 223 | `multi_scale_ocr`（低分辨率快检 + 高分辨率精识）、`temporal_filter`（连续帧确认） | 中 |
| `shiyi/translate_cache.py` | 288 | SQLite（WAL）原文→译文缓存，带 `purpose` 列按用途隔离；`clear(purposes)` / `purge_expired(ttl, purposes)` 支持精确清理 | 低 |
| `shiyi/cache_policy.py` | 116 | **短命缓存策略**：`page` / `workshop` 的 AI 译文 3 分钟过期，`CacheJanitor` 定时清扫，`flush()` 用于清空/退出，`vn` 不受影响 | 低 |

### 2.3 业务功能

| 路径 | 行数 | 职责 |
|---|---:|---|
| `shiyi/risk.py` | 446 | MOD 风险规则判定：评论/订阅比、评论区关闭、时间集中度 → 0–100 分 + `safe/caution/danger` 三档 + 理由列表 |
| `shiyi/workshop.py` | 427 | Steam 创意工坊：`extract_file_id`（7 种链接格式）、`clean_bbcode`、`fetch_details`（走 `ISteamRemoteStorage/GetPublishedFileDetails`）、`build_context` + `analyze_detail`（整理给 AI） |

### 2.4 界面层

| 路径 | 行数 | 职责 |
|---|---:|---|
| `shiyi/ui/settings_window.py` | **3126** | 主窗口 + 4 个设置页（常规 `general` / 翻译源 `provider` / 性能 `perf` / 界面 `ui`）+ 开始停止逻辑 + `quit_app()` 七步退出 |
| `shiyi/ui/theme.py` | 650 | **统一视觉令牌**：颜色常量、圆角、`checkbox_qss()` 等控件样式。业务代码禁止写死色值 |
| `shiyi/ui/widgets.py` | 267 | 通用组件：`TitleLabel` / `BodyLabel` / `SectionTitle` / `Badge` / `KeyCap` / `Card` 等 |
| `shiyi/ui/reading_page.py` | 517 | **译文汇总页**（左侧）：批次合并去重、`ClearChip` 清空按钮（独立顶层窗口）、`show_keep()`、底部 AI 分析按钮 |
| `shiyi/ui/collapse.py` | 208 | 左侧折叠条 `ArrowTab`（宽 52px，箭头 + 「译文」/「风险」小字），负责折叠状态持久化 |
| `shiyi/ui/risk_panel.py` | 227 | 风险卡片：等级/分数/指标行/理由列表 |
| `shiyi/ui/overlay.py` | 329 | 翻译覆盖层：把译文贴到原文坐标，含重叠避让 |
| `shiyi/ui/floating_ball.py` | 149 | 悬浮球：点按翻译、拖动、右键六项菜单 |
| `shiyi/ui/region_selector.py` | 68 | 选区模式的框选遮罩 |
| `shiyi/ui/workshop_dialog.py` | 396 | 创意工坊：`WorkshopAnalyzer(QThread)` + `WorkshopIdDialog`（粘贴链接）+ 结果窗口（6 个板块） |
| `shiyi/ui/welcome_wizard.py` | 602 | 首次启动引导：界面语言 / 翻译源 / 预设 |
| `shiyi/ui/api_prompt.py` | 220 | `ApiKeyPrompt` 弹窗 + `ask_api_key()`，密钥缺失时引导填写 |
| `shiyi/ui/game_dict_dialog.py` | 154 | 术语词典编辑器（术语一致性） |
| `shiyi/logo.py` | 393 | 程序化绘制 logo、`load_logo_icon`、去白角 / 圆角 / 裁边 |

### 2.5 工具与测试

| 路径 | 行数 | 职责 | 进 git |
|---|---:|---|:---:|
| `tools/offline_checks.py` | 762 | **15 项离线自检**，不联网、不需 Key，`OFFLINE_CHECKS_OK` 为通过 | 是 |
| `tools/make_release.py` | 120 | 组装发布目录 + 打 zip（输出到 `发布/`） | 是 |
| `tools/make_logo.py` | 72 | 生成 `.ico` / `.png` | 是 |
| `tools/preview_translate.py` | 105 | 命令行试翻一段文本 | 是 |
| `tools/worker_selftest.py` | — | Worker 单跑自测 | 是 |
| `tests/test_translation.py` | — | pytest 用例：翻译源、长句拆分、提示词 | 是 |
| `tests/test_cache_policy.py` | — | pytest 用例（15 项）：缓存用途隔离、3 分钟过期、清空/退出清理、老库迁移、锁库/损坏库/空库不建文件 | 是 |
| `tests/benchmark_ocr.py` / `tests/scan_params.py` | — | OCR 性能与参数扫描 | 是 |
| `tools/_*.py` | — | 实机验证脚本（`_verify_quit` / `_verify_pkg_e2e` / `_check_render` 等），**被 gitignore** | 否 |

### 2.6 资源、打包、文档

| 路径 | 说明 |
|---|---|
| `assets/logo.png` / `.ico` / `.jpg` | 程序图标（logo 已改过一版，`logo_old_backup` / `logo_preview` 是残留，已 gitignore） |
| `assets/check_white.svg` | 复选框白色对勾（QSS `::indicator` 只能给图，不能画字） |
| `assets/providers/*.png` | 翻译源图标（百度/DeepL/有道/MyMemory/Google） |
| `data/game_dict.json` | 默认游戏术语词典 |
| `data/translate_cache.db` | SQLite 翻译缓存（运行时生成，gitignore） |
| `shiyi.spec` | PyInstaller **单文件**配置 → `dist/译界.exe` |
| `shiyi_portable.spec` | PyInstaller **便携版目录**配置 → `dist/译界/`（发布用） |
| `requirements.txt` / `pyproject.toml` | 依赖与项目元数据（版本 3.20） |
| `启动.bat` | Windows 启动脚本：有 `.venv` 用 `.venv`，否则回退系统 Python |
| `开发说明.md` / `接手进度总结.md` | 内部文档，后者被 gitignore |
| `docs/` | README 配图 + 本文件 + `宣传文案.md` |
| `发布/` / `build/` / `dist/` | 构建产物，全部 gitignore |

---

## 3. 功能 → 文件对照（按用户视角）

| 用户能看到的功能 | 主要文件 |
|---|---|
| 三种翻译模式（全屏 / 应用 / 选区） | `shiyi/ui/settings_window.py`（模式卡片）+ `shiyi/worker.py`（分支）+ `shiyi/capture.py` / `shiyi/dxgi_capture.py` + `shiyi/ui/region_selector.py` |
| 两种节奏（实时循环 / 点按单次） | `shiyi/config.py:translation_purpose` + `shiyi/worker.py:single_shot` + `shiyi/ui/floating_ball.py` |
| 译文覆盖在原文位置 | `shiyi/ui/overlay.py` |
| 左侧译文汇总页（折叠 / 清空 / 穿透 / 计数） | `shiyi/ui/reading_page.py` + `shiyi/ui/collapse.py` + `shiyi/api_stats.py` |
| 病毒风险面板 | `shiyi/risk.py` + `shiyi/ui/risk_panel.py` |
| 创意工坊 MOD 分析 | `shiyi/workshop.py` + `shiyi/ui/workshop_dialog.py` |
| 多翻译源与密钥配置 | `shiyi/translation.py` + `shiyi/ui/settings_window.py`（provider 页）+ `shiyi/ui/api_prompt.py` |
| 术语词典 | `shiyi/ui/game_dict_dialog.py` + `data/game_dict.json` |
| 首次启动引导 | `shiyi/ui/welcome_wizard.py` |
| 一键退出（含托盘图标清理） | `ui/settings_window.py:quit_app()` |
| 悬浮球 | `shiyi/ui/floating_ball.py` |
| 深色/浅色界面统一 | `shiyi/ui/theme.py` + `shiyi/ui/widgets.py` |

---

## 4. 一次翻译的完整链路

```
用户点模式卡片
  └─ settings_window 构造 TranslationWorker(QThread)
       ├─ 0. DXGI 预热（避免首帧返回 None）
       ├─ 1. 截图：window → PrintWindow；foreground → DXGI；回退 mss
       ├─ 2. 画面变化检测（MAD，抗光标闪烁）→ 没变就 skipped 信号
       ├─ 3. OCR：multi_scale_ocr（脏矩形增量 + 多尺度）
       ├─ 4. 段落合并：水平分区 → 垂直合并（_text_compatible 按语言脚本判断）
       ├─ 5. 翻译：先查 translate_cache（命中直接返回）→ 未命中走 translation.py
       ├─ 6. temporal_filter 时空滤波（single_shot=True 时跳过，点按只截一帧）
       └─ 7. emit 信号：
            result_ready(list, str)      → reading_page 汇总 + overlay 覆盖
            overlay_geometry(x,y,w,h)    → overlay 定位
            risk_ready(object)           → risk_panel 显示
            batch_start / batch_done / progress / finished_status / finished_error
```

关键信号定义在 `shiyi/worker.py:525` 起，别改名——`shiyi/ui/settings_window.py` 和 `shiyi/ui/reading_page.py` 都连了这些。

---

## 5. 数据与状态存在哪

| 内容 | 位置 | 注意 |
|---|---|---|
| 用户配置（含 API Key） | 项目根 `config.json` | **禁止读取或输出 `api_key` 字段**；已 gitignore |
| 翻译缓存 | `data/translate_cache.db`（WAL） | 运行时生成，可删；`page` / `workshop` 条目 3 分钟过期，`vn` 长期保留（见 §2.2 `cache_policy`） |
| 术语词典 | `data/game_dict.json` | 用户改过的会被备份为 `.bak-<日期>` |
| API 调用计数 | 内存（`shiyi/api_stats.py`） | 进程退出即清零 |
| 折叠状态 | `config.json:risk_collapsed` / `reading_collapsed` | 每个进程都持久化，见 §6.5 |

---

## 6. 硬约束（改代码前必读）

**6.1 色值只能从主题取**
业务代码里不允许出现 `#RRGGBB`，一律用 `shiyi/ui/theme.py` 的常量（`T.BLUE_600` 等）。这是为了深浅色统一。

**6.2 包名与目录名不可改**
包名 `shiyi`、目录 `shiyi-translator`、桌面快捷方式 `时译.lnk` 都不要改名——桌面 lnk 直接指向 `.venv\Scripts\pythonw.exe -m shiyi --setup-ai`，改名会断。

**6.3 鼠标穿透面板里不能放可点击控件**
`WindowTransparentForInput` 会吞掉全部鼠标事件。所以「清空」按钮做成了独立顶层窗口 `ClearChip`；「AI 深度分析」按钮在出现时**临时关闭穿透**。想加新按钮，先确认交互方式。

**6.4 点按模式必须 `single_shot=True`**
手动点悬浮球是一次性截图，无法做"连续 N 帧确认"，时空滤波必须跳过，否则永远出不来结果。

**6.5 折叠状态是持久化的，改默认值要配套迁移**
`DEFAULT_CONFIG` 改了只影响新用户，老用户 `config.json` 里存着旧值会覆盖。已有机制：`ui_defaults_v` 版本号 + `load_config` 里精确迁移（**只翻转仍等于旧默认值的项**，用户手动改过的不动）。再加新默认值，请沿用这套。

**6.6 不碰 API Key**
`config.json:ai.api_key` 是用户真实密钥。任何日志、截图、文档、提交都不得包含。

**6.7 改完必须重启**
`pythonw -m shiyi` 起的进程不会热重载，改代码后要重启才生效。

---

## 7. 已踩过的坑（避免重犯）

| 现象 | 根因 | 解法 |
|---|---|---|
| 设置窗口截图右栏空白 | 窗口刚出现就 `PrintWindow` | 等 3 秒以上再抓，别误判为布局 bug |
| 穿透面板里的按钮点不到 | 穿透窗口吞鼠标事件 | 独立顶层窗口 / 临时关穿透 |
| 点「停止翻译」后译文页消失、底部按钮跟着没了 | 停止会隐藏面板 | 用 `show_keep()` 保活 |
| 配置迁移永远不生效 | 判断用了 `merged`（DEFAULT 深拷贝，版本号已是新的） | 必须读文件里 `cfg.get('ui_defaults_v')` |
| 复选框是纯色方块没有勾号 | QSS `::indicator` 不能画文字 | 给 SVG 图：`assets/check_white.svg`，`:checked` 加 `image:url()` |
| 禁用态勾号看不见 | 白勾压在浅底上 | 补 `:checked:disabled` 灰底规则 |
| 桌面图标刷新无效（`ie4uinit -show`） | 系统图标缓存不响应 | `SHChangeNotify(SHCNE_ASSOCCHANGED)` |
| `Win+D` 最小化不了置顶窗 | 置顶窗口不响应 | `EnumWindows` + `ShowWindow(SW_MINIMIZE)` |
| Steam 接口 400 | 官方文档写 `publishedfileid[]` 是错的 | 必须用 `publishedfileids[0]` |
| MOD 描述挤成一行 | BBCode 标签直接删掉 | 块级标签替换为换行符再删；HTML 只删已知标签名（防误吃 `1 < 2 > 0`） |
| `RiskReport.level` 显示「待分析」 | 传了 `'high'` 之类非法值 | 只认 `safe` / `caution` / `danger` / `unknown` |
| 重打包报错 / safe-delete 拦截 | `rm -rf dist` 触发护栏 | `mv dist/译界 build/old/译界_<时间戳>` 后再 build |
| 发给别人被杀软拦 | 无签名 + Zone.Identifier 传播 | 文档里已写说明；别用微信/QQ 传包 |
| 退出卡 10 秒以上 | 库被独占锁时 `DELETE` + `wal_checkpoint` 各等 5 秒 | 维护路径传 `timeout_ms`（400–800ms），锁冲突直接跳过清理 |
| 间歇报 `attempt to write a readonly database` | `_get_conn()` 无锁，多线程首次访问各建一条连接 | 双检锁 + 初始化失败关闭坏连接（`_conn` 不缓存坏句柄） |
| 一帧文本极多时缓存查询报错 | `IN (...)` 变量数触到 SQLite 上限 | `get_batch` 按 800 条分块 |
| 从未翻译过却出现空 `translate_cache.db` | 退出/定时清理无条件建连 | `has_store()` 判定，没库就跳过清理 |
| 缓存库损坏导致整帧翻译失败 | 缓存读写异常未兜底 | Worker 读失败按未命中、写失败忽略 |

---

## 8. 验证方法（按成本从低到高）

```bash
# 1. 语法编译（10 秒）
.venv/Scripts/python.exe -m compileall -q shiyi tools

# 2. 离线回归 15 项（不联网、不需 Key，最该先跑）
.venv/Scripts/python.exe tools/offline_checks.py
# 期望输出：OFFLINE_CHECKS_OK

# 3. 单元测试 41 项（test_cache_policy 15 项 + test_worker_dedupe 4 项 + 其余 22 项）
.venv/Scripts/python.exe -m pytest tests/ -q     # 需先 pip install pytest

# 4. 实机验证（脚本被 gitignore，不随仓库分发）
.venv/Scripts/python.exe tools/_verify_pkg_e2e.py   # 打包版端到端 + 真实点击退出
.venv/Scripts/python.exe tools/_check_render.py     # 离屏/真实渲染出图
.venv/Scripts/python.exe tools/_diag_cache_edges.py # 缓存边界/并发/故障降级 21 项

# 5. 打包
.venv/Scripts/pyinstaller.exe --noconfirm --clean shiyi_portable.spec
```

离线自检 15 项覆盖：Worker 收尾、点按模式、术语边界、汇总页标签、鼠标穿透（含 Win32 命中验证）、转圈动画、折叠箭头、API 计数、用途切换、首次配置提示、一键退出、清空按钮、创意工坊接口、配置迁移、短命缓存。

---

## 9. 当前状态与待办

**状态（2026-12-07）**

- 功能完整可运行，v3.0.0 已打包验证通过（离线 15 项 + pytest 41 项 + 端到端实机 + 缓存边界 21 项）
- v3.20：页面翻译 / 创意工坊的 AI 译文缓存改为 3 分钟滚动窗口（`cache_policy.py`），点「清空」、退出、每 3 分钟三种时机清理，视觉小说缓存不受影响
- 仓库已初始化，`main` 分支 3 个提交，**尚未推送到远程** `yvluo2877/yijie-translens`
- 远端推送在开发机上曾被 schannel TLS 握手问题阻断，解法：`git -c http.sslBackend=openssl push -u origin main`

**明确未做（别以为是 bug）**

| 项 | 说明 |
|---|---|
| 「最近分析过的 MOD」列表 | 只做过讨论，没有实现；`workshop_dialog` 里没有任何 history 持久化 |
| 宣传配图（竖版长图） | `docs/宣传文案.md` 只有文字，没有出图 |
| GitHub Releases | 用户明确只要源码，146MB 发布包不进 git |

**已知限制**

- 独占全屏（Exclusive Fullscreen）抓不到画面，需窗口化或无边框窗口
- 反作弊保护的进程可能抓不到或触发保护，无通用解法
- 小字体 / 艺术字 / 动态背景上 OCR 有误差，可在性能页调阈值
- MyMemory 免费源有日配额，超限会失败

---

## 10. 不要做的事

- ❌ 不要读取 / 打印 / 提交 `config.json` 里的 `api_key`
- ❌ 不要改包名、目录名、桌面 lnk 名
- ❌ 不要在业务代码里写死颜色值
- ❌ 不要让页面翻译变成常驻循环（用户明确要求点按一次性）
- ❌ 不要让创意工坊分析去抓评论（用户明确要求不抓）
- ❌ 不要删除上游 `LICENSE` 里的 `Copyright (c) 2026 时译`
- ❌ 不要把 `build/` `dist/` `发布/` `config.json` 纳入版本控制
- ❌ 不要用 `rm -rf` 清 `dist`（会被安全护栏拦，改用 `mv` 备份）

---

## 附：一分钟上手命令

```bash
cd "C:/Users/10634/Documents/Default Project/shiyi-translator"
.venv/Scripts/python.exe tools/offline_checks.py    # 确认环境正常
.venv/Scripts/pythonw.exe -m shiyi                  # 启动界面
.venv/Scripts/pythonw.exe -m shiyi --setup-ai       # 启动并直接进设置（桌面 lnk 用的就是这个）
```
