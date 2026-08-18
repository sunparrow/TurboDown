# TurboDown · 极速下载器

> 🐙 GitHub: https://github.com/sunparrow/TurboDown ｜ 下载最新版请查看 Releases

免费、不限速、支持断点续传的本地下载工具，专为科研场景设计：
**HuggingFace 大模型**、**GEO 数据集**、**TCGA/GDC 原始数据**，以及任意 HTTP 直链。

> 原理：把每个文件切成多段并发下载（类似 IDM / aria2），断线后自动重试、重启后自动续传，
> 不依赖浏览器下载器，不受任何限速或收费约束。

---

## ✨ 特性

| 特性 | 说明 |
| --- | --- |
| 🚀 多连接分段加速 | 每个文件默认 8 连接并发，单文件大模型速度拉满 |
| 🔁 断点续传 | 暂停 / 断网 / 重启程序后，从已下载位置继续，绝不重来 |
| 🛡️ 自动重试 | 网络抖动、5xx、429 自动退避重试 |
| ✅ 完整性校验 | 合并后校验文件大小，可选 SHA256（HF LFS）/ MD5（TCGA 清单）校验 |
| 🌐 HF 镜像自动优选 | huggingface.co 不通时自动切换到 hf-mirror.com |
| 🖥️ 原生 macOS App | 无边框毛玻璃窗口、原生菜单、Dock 图标，双击即用 |
| 📋 复制链接即下载 | 剪贴板监听 + 拖拽 URL 到窗口，自动弹出下载确认 |
| 🎨 主题皮肤 | 8 套预设主题（深海青/极光绿/霓虹紫/樱花粉/落日橙/翡翠/石墨金/绯红）+ 自定义色相滑块，即时生效自动保存 |
| 🔓 免费无限制 | 本地运行，无广告、无会员、不限速 |

## 🚀 快速开始（macOS 原生 App）

**双击 `~/Desktop/TurboDown.app` 即可使用** —— 原生 macOS 应用：
- 无边框毛玻璃窗口、原生菜单（⌘N 新建下载、⌘U 检查更新、⌘Q 退出）、Dock 图标
- **复制链接自动弹出下载气泡**（检测到剪贴板中的 URL，一键添加）
- **把链接拖拽进窗口**也能直接添加下载
- 内置下载引擎，双击即用，无需终端
- 主题皮肤（8 套预设 + 自定义色相）、自动更新检查（可选）

> 重新构建 App（改代码后）：`cd ~/Desktop/TurboDown && ./macOS/build_app.sh`

### Windows 原生版

在 **Windows 电脑**上（需 Python 3.9+）：
```
双击 windows\build_win.bat   →  产出 dist\TurboDown.exe（原生窗口，双击即用）
```
（pywebview 原生窗口 + 进程内引擎，同样支持复制链接下载、主题皮肤）

### 备用：命令行 / 浏览器模式

```bash
cd ~/Desktop/TurboDown
./run.sh          # 未构建 App 时自动退回此模式
```

启动后浏览器打开 **http://127.0.0.1:8866** 即可使用。

> 换端口：`TURBODOWN_PORT=9000 ./run.sh`

### Windows

双击 `run.bat`（需已安装 Python 3.9+），浏览器打开 http://127.0.0.1:8866。

## 📖 使用说明

### 通用 URL
粘贴任意文件直链（如 NCBI、UCSC、SRA 等），可选填文件名，点「开始下载」。

### HuggingFace（大模型）
1. 输入仓库 ID，如 `Qwen/Qwen2.5-7B-Instruct`（类型可选 模型 / 数据集）；
2. 点「获取文件列表」，勾选需要的文件（可搜索、可全选、可填子目录过滤）；
3. 点「添加下载」。LFS 大文件会自动附带 SHA256 校验。

- 私有/受限（gated）仓库：在「设置」中填入 HuggingFace Token（`hf_…`）。
- 国内网络 huggingface.co 不通时，软件会自动走 hf-mirror.com 镜像；也可在设置中手动指定。
- 建议连接数 ≤ 8，避免触发 429。

### GEO（基因表达数据库）
1. 输入 GSE 编号，如 `GSE208653`；
2. 点「获取文件」，列出 **series matrix**（标准化表达矩阵，全样本）与 **supplementary**（原始上传文件）；
3. 单个添加或全部添加。

### TCGA / GDC（肿瘤数据）
1. 在 GDC Data Portal 勾选文件 → 下载清单 `gdc_manifest.txt`；
2. 把清单内容粘贴进文本框 → 「解析清单」→ 添加；每个文件自动带 MD5 校验；
3. 或直接粘贴单个文件的 UUID。
4. 受控数据（controlled）需在「设置」中配置 GDC Token。

## ⚙️ 设置

| 项 | 说明 |
| --- | --- |
| 默认下载目录 | 所有任务的默认保存位置（默认 `~/Downloads/TurboDown`） |
| 默认连接数 | 每个新任务的并发连接数 |
| 全局最大连接 | 所有任务同时占用的连接总数上限 |
| 全局限速 | 0 = 不限速（默认） |
| 主题皮肤 | 设置 → 主题皮肤：8 套预设一键切换，或拖动色相滑块自定义任意主色（即时生效、自动保存、重启保持） |
| HuggingFace 服务地址 | 留空自动优选；可指定 `https://hf-mirror.com` 或 `https://huggingface.co` |
| HF / GDC Token | 存于本地 `data/settings.json`，用于受限仓库 / 受控数据 |

## 🗂️ 目录结构

```
TurboDown/
├── TurboDown.app         # macOS 原生应用（双击即用）
├── macOS/
│   ├── main.swift        # Swift 原生壳（窗口/菜单/剪贴板监听/后端托管）
│   ├── make_icon.py      # 应用图标生成器
│   └── build_app.sh      # 一键打包 .app
├── server.py             # FastAPI 本地服务 + SSE 实时推送
├── engine/
│   ├── downloader.py     # 分段下载引擎（断点续传/重试/校验）
│   └── sources.py        # HuggingFace / GEO / GDC 数据源解析
├── web/                  # 前端页面（无需构建）
├── data/                 # 命令行模式的任务状态（App 模式存于 ~/Library/Application Support/TurboDown）
└── run.sh / run.bat      # 备用启动脚本
```

## ❓ 常见问题

**Q: 下载一半断了怎么办？**
无需担心。任务会自动重试；重启软件后，之前「下载中」的任务会自动从断点继续。

**Q: HuggingFace 很慢 / 连不上？**
软件会自动检测并切换到 hf-mirror.com 镜像（顶栏右侧会显示当前地址）。也可以在设置里手动指定。

**Q: 提示 429（请求过于频繁）？**
把连接数调低（4~6），或稍等片刻再试；引擎会自动退避重试。

**Q: 提示 401/403？**
仓库是私有或受限的：去 HF 网站生成 Token（`hf_…`），填到「设置 → HuggingFace Token」。
GDC 受控数据同理，需配置 GDC Token。

**Q: 下载的文件怎么校验？**
HF 文件合并后自动做 SHA256 校验；TCGA 清单文件自动做 MD5 校验。校验失败会标红提示，可删除重下。

**Q: 关闭程序会影响正在下载的任务吗？**
不会丢进度。程序退出时任务会被标记为暂停，下次启动自动恢复。

## 📤 发布指南：自用 vs 公开分发 vs App Store

### 1. 自己用（当前状态 ✓）
App 已 ad-hoc 签名，本机双击即用，无需任何账号或证书。数据都在本机，无任何联网上报。

### 2. 分享给同事 / 公开分发（推荐）
1. 注册 **Apple Developer Program**（$99/年）：https://developer.apple.com/programs/
2. 用 Developer ID 证书签名：`codesign --force --deep --sign "Developer ID Application: 你的名字 (TEAMID)" TurboDown.app`
3. **公证**（免费，Gatekeeper 放行必需）：
   ```bash
   xcrun notarytool submit TurboDown.app --apple-id 你的邮箱 --team-id TEAMID --password 应用专用密码 --wait
   xcrun stapler staple TurboDown.app
   ```
4. 打包 DMG（`hdiutil create -volname TurboDown -srcfolder TurboDown.app TurboDown.dmg`）
5. 上传到 **GitHub Releases**，把自动更新指向你的仓库（见下）

### 3. 自动更新（已内置，可选开启）
- App 已内置 GitHub Releases 更新检查（启动时静默检查，发现新版本页面顶部弹更新横幅）
- 开启方法：把 `macOS/build_app.sh` 里的 `__GITHUB_REPO__` 改成你的 `用户名/仓库名`，重新打包
- 之后发布新版本：在 GitHub 创建 Release，tag 填版本号（如 `1.2.0`），App 即会提示更新
- 不配置该字段则完全禁用

### 4. Mac App Store（不推荐本应用走这条路）
- 需要 App Sandbox 适配（内嵌 Python 引擎涉及子进程、任意文件写入、本地网络，沙盒限制多）
- 需 Xcode 工程化 + 审核流程，改造成本高、被拒风险大
- **结论**：这类本地工具用第 2 种方式（Developer ID + GitHub Releases）分发最合适、成本最低

## ❓ 常见问题
