# 参与贡献指南（CONTRIBUTING）

欢迎报告问题、提出建议或提交 Pull Request！请先花两分钟阅读本指南，这能帮我们避免返工，也能保护你的账号与凭据安全。参与社区讨论与协作请同时遵守 [社区行为准则（CODE_OF_CONDUCT.md）](CODE_OF_CONDUCT.md)。

## 一、许可证与署名底线（必读）

- 本项目代码采用 **MIT License**，是在 **Brian** 的 MIT 油猴脚本基础上改造而来的桌面版本。
- 提交 PR 即表示你同意你的代码贡献同样以 MIT 许可证授权发布。
- **请保留版权与许可证声明**：不要删除 `LICENSE`、`NOTICE.md` 或 `Temper monkey脚本源码.txt` 中的作者与许可证头；如果新增大段来自其他开源项目的代码，必须确认许可证兼容并在 `NOTICE.md` 中注明来源与许可证。
- 项目仅供学习交流使用。请勿提交撞库、盗号、绕过付费验证、批量恶意注册或明显破坏平台规则的功能。

## 二、保护凭据与隐私（PR 与 Issue 共通红线）

- **绝不提交真实数据目录**：`%LOCALAPPDATA%\微软必应奖励每日任务程序\` 下的 `browser/`、`auth.bin`、`settings.json`、`state.json`、`account_status.json`、`app_progress.json` 和 `logs/` 一律不得复制进仓库。
- 测试代码中的凭据必须是明显的假字符串（如 `unit-test-access`、`smoke-token`），不得在注释或测试数据里粘贴真实抓包 Cookie / Token。
- 仓库文档中的界面截图统一使用隔离模拟数据生成（`tools/capture_docs_screenshots.py`），不得包含真实邮箱、个人昵称或登录二维码。README 不额外展示或传播微信二维码图片（二维码仅保留为软件内「学习交流」弹窗素材）。
- 编译生成的 EXE 不进入 Git 提交（`.gitignore` 已排除 `release/*.exe`），正式二进制只通过 GitHub Releases 分发；`build/`、`tests/_temp/`、`__pycache__/` 也不提交。

## 三、本地开发环境搭建

要求：Windows 10 / 11 x64、Git、Python 3.11 x64（推荐 `py -3.11`）、Microsoft Edge WebView2 Runtime。

```powershell
git clone https://github.com/WYH-5620/bing-rewards-daily-task.git
cd bing-rewards-daily-task

py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

开发调试时**强烈建议**把数据目录隔离到项目内，避免读写你平时正式使用的 `%LOCALAPPDATA%\微软必应奖励每日任务程序` 账号数据：

```powershell
$env:BING_REWARDS_DATA_DIR = "$PWD\tests\_temp\dev_data"
$env:BING_REWARDS_ALLOW_MULTIPLE = "1"   # 仅隔离测试使用；日常运行不要设置
$env:PYTHONDONTWRITEBYTECODE = "1"
.\.venv\Scripts\python.exe src\main.py
```

## 四、必须守住的核心行为约束

当前业务交互已经过使用者实机验证，修改代码时请特别注意以下回归红线：

1. **前置门控不可绕过**：
   - 未登录时，「检测连通性」和「一键签到」必须禁用且后端拒绝执行；
   - 登录成功后（`logged_in=True`）仍需一次成功的「检测连通性」（`detected=True`、`connected=True`）才解锁签到；
   - 旧版仅含 `connected` 字段的状态文件升级后必须要求重新检测。
2. **签到过程绝不触发登录**：
   - 「一键签到」执行期间，每日活动/日常任务、搜索状态查询、APP 令牌刷新都不得弹出登录或授权窗口；
   - 只有明确点击「登录账号」（`mode == 'login'`）时才允许交互式登录或 APP 授权；
   - 签到中途会话失效应中止本轮、清除登录与检测状态并提示重新登录，不能静默改用不受控的本地计数冒充成功。
3. **状态显示真实可信**：
   - 检测（`detect`）、登录（`login`）、签到（`tasks`）三种运行模式互不串扰；点检测不能让一键签到变成「签到进行中」；
   - 错误阶段计数显示 `—` 且不计入总进度百分比；不能把「已点击」直接等同于「已完成」。
4. **搜索按积分缺口核对**：
   - 优先使用微软面板接口的 `progress / max` 与 `points_per_pc_search` 计算真实剩余缺口；
   - 再次核对保留当日进度，不能从 0 重跑；仅接口不可用时才退回本地兜底计数。
5. **登录窗口不来回切换**：
   - 点击「登录账号」直接在同窗口打开 Rewards 登录入口，不先显示 Bing 首页；
   - 登录回跳后先隐藏窗口，再在后台重试验证会话，不在可见窗口反复导航 Rewards 与 Bing。
6. **单账号与窗口生命周期**：
   - 当前默认只启用单账号；`accounts.py` / `worker.py` 及 API、HTML 中的多账号代码保持注释停用状态，除非维护者明确决定重新启用；
   - 关闭主窗口必须销毁隐藏的 WebView2 窗口并退出进程；重复双击应还原现有主窗口而非报残留锁死。

## 五、界面与文档约定

- 界面保持简洁、对齐、一屏可读：新增控件需检查 200% 缩放（PerMonitorV2）、深浅色主题与窄窗口（720×600 附近）下的表现，弹窗不能黑底或裁字。
- 用户提出的测试或验收标准用于代码与测试把关，不要把技术验收口号做成主界面徽标或卡片文案。
- 若改动打包后的二进制行为，请重新执行 `build.ps1` 打包并更新 `release/SHA256.txt`、`项目交接文档.md` 与 `CHANGELOG.md`；纯文档改动不需要重打包或移动已有 tag。

## 六、测试要求

提交 PR 前请至少运行 `build.ps1` 中的完整测试序列（也可单独运行，命令见 [README - 运行测试](README.md#运行测试)）：

```powershell
.\build.ps1 -SkipTests:$false   # 默认就会先跑测试再打包
```

各测试脚本使用项目内 `tests/_temp/` 隔离目录与本地回环 Mock HTTP 服务，不会触碰你的真实微软账号领分。如果测试失败，请在 PR 中说明原因，不要删除断言或绕过测试。

## 七、提交与 Pull Request 规范

- 分支建议：`fix/<简短说明>`、`feat/<简短说明>`、`docs/<简短说明>`。
- Commit message 建议：`fix: ...` / `feat: ...` / `docs: ...` / `test: ...`（中英文均可，描述具体改动点）。
- PR 描述请包含：问题背景、修改方案、运行过哪些测试、是否影响登录/门控/搜索缺口逻辑、是否修改了打包产物及其 SHA256。
- 较大的功能变更（尤其是多账号、定时任务、开机自启等改变当前产品边界的功能）建议先开 Issue 讨论，再动手写代码。
