# 微软必应奖励每日任务程序

一个基于 Python、pywebview（Edge WebView2）和 Requests 的 Windows 桌面小工具，把油猴脚本中的必应奖励任务整合成一键式图形界面。后台任务页面隐藏执行，主界面只展示账号状态和五个阶段的实时进度。

本项目基于 Brian 的 MIT 开源油猴脚本改造，原作者与许可说明见 [NOTICE.md](NOTICE.md)。

## 功能特点

- **五个阶段按顺序执行**：每日活动（固定 3 项）→ 日常任务（动态数量）→ APP 签到 → APP 阅读 → 必应搜索。
- **明确的前置流程**：先点击「登录账号」，再点击「检测连通性」，两者都通过后「一键签到」才会解锁。
- **签到过程不打扰**：任务窗口后台隐藏执行；点「一键签到」后不会在任务中途弹出登录窗口。
- **搜索按实际积分缺口补齐**：读取微软账号面板中的搜索积分进度，按差额补跑，而不是机械地认为打开 20 次就一定拿到 60 分；再次核对时保留当日进度，不会从 0 重来。
- **单账号使用**：当前版本仅启用单账号流程，登录状态和界面状态在本机持久保存。
- **简洁界面**：支持浅色 / 深色 / 跟随系统，适配高分屏 DPI，右下角提供数据目录入口与学习交流二维码。

## 下载与运行

### 方式一：直接下载 Release（推荐）

前往 [Releases 页面](https://github.com/WYH-5620/bing-rewards-daily-task/releases/latest) 下载最新版的 `BingRewardsDailyTask-2.3.2.exe`（页面显示中文标签「微软必应奖励每日任务程序」）和 `SHA256SUMS.txt`。

Windows 10 / 11 x64 一般已自带 Edge WebView2 运行时；如果启动时提示缺少 WebView2，请先安装微软官方 Edge WebView2 Runtime。

下载后可以用 PowerShell 核对文件哈希：

```powershell
Get-FileHash -Algorithm SHA256 .\BingRewardsDailyTask-2.3.2.exe
```

将输出的 `Hash` 与 `SHA256SUMS.txt` 中记录的哈希对比，一致即可。

> 提示：EXE 未购买代码签名证书，Windows SmartScreen 或部分杀毒软件（包括 PyInstaller 常见的误报）可能弹出提示，请自行核对哈希后决定是否运行。

### 使用步骤

1. 双击运行 EXE。如果之前开过旧实例，先关闭旧窗口再启动。
2. 点击右上角「登录账号」，在弹出的微软窗口中完成登录。登录成功后窗口会自动隐藏，按钮显示「已登录」。
3. 点击「检测连通性」，确认账号状态显示「已连接」。
4. 点击「一键签到」，在界面中查看五个阶段的进度即可。
5. 如需补齐遗漏的搜索积分，可在检测通过后再次点击「一键签到」。

### 数据保存位置

所有运行数据默认保存在：

```text
%LOCALAPPDATA%\微软必应奖励每日任务程序
```

其中包括 WebView2 浏览器登录配置（`browser/`）、使用 Windows DPAPI 加密的 APP 令牌（`auth.bin`）、设置与进度 JSON 文件以及日志。程序不会把这些本地数据上传到自己的服务器。

## 从源码构建

环境要求：

- Windows 10 / 11 x64
- Python 3.11（64 位）
- 系统已安装 Edge WebView2 Runtime

安装依赖并执行构建脚本：

```powershell
py -3.11 -m pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

`build.ps1` 会先运行核心、离线任务、窗口生命周期、门控、账号状态、登录流程和界面状态测试，全部通过后用 PyInstaller 打包单文件 EXE 到 `release/微软必应奖励每日任务程序.exe`，并生成 `release/SHA256.txt`。

## 目录结构

```text
src/
  main.py            程序入口、单实例与窗口生命周期
  api.py             前后端桥接 API（当前仅启用单账号）
  runner.py          登录/检测/签到状态机与五阶段任务编排
  automation.py      WebView2 浏览器管理、Rewards 页面任务扫描与点击
  app_tasks.py       APP 签到与 APP 阅读接口
  rewards_status.py  账号面板与搜索积分进度解析
  keywords.py        中文热搜、英文热词与自定义搜索词
  storage.py         本地设置、状态与 DPAPI 凭据存储
  ui/                单文件界面与图标素材
tests/               回归测试、离线 E2E 与打包冒烟脚本
tools/make_icons.py  图标生成脚本
build.ps1            测试与 PyInstaller 打包脚本
```

## 开源许可与致谢

- 代码以 [MIT License](LICENSE) 开源。
- 原始油猴脚本作者：**Brian**（MIT），原脚本及来源链接见 [NOTICE.md](NOTICE.md)。
- 桌面版维护与改造：山归时有雾（GitHub [@WYH-5620](https://github.com/WYH-5620)）。

## 免责声明

本项目仅供学习交流使用，与微软公司无任何隶属或官方合作关系。自动化操作可能触发微软服务条款限制或风控，实际积分发放以微软页面为准，使用者需自行承担使用风险。
