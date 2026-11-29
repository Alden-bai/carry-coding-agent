# LLM Terminal Chat 权限系统规格

> 目标版本：v0.4.0  
> 状态：Implemented  
> 适用仓库：LLM Terminal Chat / MewCode  
> 关联文档：`tasks.md`、`checklist.md`

## 1. 目标

本章定义本地工具权限系统的确定性 Python 执行层行为。权限不能只依赖 System Prompt。所有本地工具调用在执行前必须经过 `PermissionChecker`，最终决策只能是：

- `allow`：直接执行；
- `ask`：暂停 Agent，向用户确认；
- `deny`：拒绝执行，并把结构化工具错误返回给模型。

## 2. 对外权限模式

对外只展示四种模式：

| 模式 | 配置值 | 终端显示 | 默认行为 |
|---|---|---|---|
| Default | `default` | Default | `read_file`、`glob`、`grep` 自动；`write_file`、`edit_file`、`bash` 询问 |
| Accept Edits | `accept_edits` | Accept Edits | 读/search/写/edit 自动；`bash` 询问 |
| Plan | `plan` | Plan | 只允许 `read_file`、`glob`、`grep`；普通写/edit/Bash 直接拒绝 |
| Bypass Permissions | `bypass_permissions` | YOLO / Bypass Permissions | 普通工具自动执行，不弹 HITL；硬安全仍生效 |

默认模式是 `default`。

兼容别名：

- `guarded -> default`
- `normal -> accept_edits`
- `trusted -> bypass_permissions`
- `locked -> plan`
- `yolo -> bypass_permissions`

`locked` 不会映射到更危险模式；旧配置只会落到只读 Plan。新旧环境变量同时存在且解析后不同，启动必须报错。

## 3. 决策优先级

权限决策顺序固定为：

1. 工具存在性和参数校验。
2. 不可绕过的硬安全防线。
3. 会话级内存规则。
4. 项目级规则。
5. 用户级全局规则。
6. 当前权限模式默认策略。
7. HITL 确认。

硬安全规则高于所有 `allow` 规则，包括 YOLO 和会话级始终允许。

## 4. 硬安全防线

以下检查在所有模式下生效：

- 危险命令硬黑名单；
- 工作区路径沙箱；
- 符号链接逃逸检查；
- 敏感凭据文件保护；
- 无效工具参数检查。

命中硬安全时直接返回 `deny`，不显示确认框，不允许“始终允许”，并返回结构化原因码，例如：

- `dangerous_command_blocked`
- `sensitive_path_blocked`
- `path_outside_workspace`
- `symlink_escape_blocked`
- `invalid_tool_arguments`

### 4.1 危险 Bash

危险命令检测覆盖：

- `rm -rf /`、`rm -rf /*`、对 `/etc`、`/usr`、`/var`、`/bin`、`/sbin`、`/lib` 等系统目录递归强删；
- `rm -rf`、`rm -fr`、`rm -r -f`、`rm --recursive --force`、`rm -rf --` 等无明确目标删除；
- `sudo rm -rf`、`command rm -rf`、`env rm -rf`；
- `rm -rf .`、`rm -rf ..`、`rm -rf *`、`rm -rf ./*`、`rm -rf .*`、`rm -rf ../*`；
- `rm -rf $DIR`、`rm -rf "${DIR}"`、`rm -rf $(pwd)`、反引号命令替换；
- 命令拼接、换行、`bash -c` / `sh -c` 包裹；
- `mkfs`、块设备覆盖、`shutdown`、`reboot`、`halt`、`poweroff`、fork bomb；
- `curl ... | sh/bash/python/perl`、`wget ... | sh/bash/python/perl`。

不会因硬黑名单拒绝普通明确目标删除，例如 `rm file.txt`、`rm -f output.txt`、`rm -rf build/`、`rm -rf dist/`、`rm -rf .pytest_cache/`。这些继续按当前模式处理。

### 4.2 路径沙箱

文件工具必须限制在工作区内：

- `read_file`
- `write_file`
- `edit_file`
- `glob`
- `grep`

沙箱阻止空路径、NUL、`../` 逃逸、工作区外绝对路径、前缀相似目录绕过、符号链接指向工作区外，以及待创建路径通过符号链接父目录逃逸。权限检查得到的规范化路径会传给工具执行。

### 4.3 敏感文件保护

真实凭据文件硬拒绝：

- `.env`、子目录 `.env`、`.env.local`、`.env.production`、`.env.development`、`.env.test`、其他真实 `.env.*`；
- `credentials.json`、`service-account.json`、`.netrc`、`.pypirc`；
- `id_rsa`、`id_ed25519`、`*.key`、`*.pem`。

模板允许读取：

- `.env.example`
- `.env.sample`
- `.env.template`
- `.env.example.*`
- `.env.sample.*`
- `.env.template.*`

保护覆盖文件工具和明显 Bash 直接访问，例如 `cat .env`、`head .env`、`grep ... .env`、`sed ... .env`、`awk ... .env`、`base64 .env`、`cp .env ...`、Python `open('.env')`。`glob` 会过滤真实敏感路径，`grep` 会在打开文件前过滤敏感路径。

工具结果、UI 和 debug 输出还会做第二层脱敏，将 API key、Authorization Bearer、token、password、secret、private_key 等显示为 `[REDACTED]`。脱敏不是访问控制的替代。

## 5. 规则系统

规则效果：

- `allow`
- `ask`
- `deny`

匹配条件：

- 工具名；
- 文件路径 glob；
- Bash 命令 glob；
- 权限模式。

规则位置：

- 用户级：`~/.config/llm-cli/permissions.toml`
- 项目级：`<workspace>/.mewcode/permissions.toml`
- 会话级：当前进程内存，不写入磁盘。

旧本地规则文件字段仍兼容，但优先级低于用户级，不属于本章主规则模型。

同一层级中从上到下第一个匹配规则生效。规则不能覆盖硬安全。

## 6. HITL 确认

只有最终决策为 `ask` 时显示确认框。确认框至少显示：

- Tool
- Summary
- Reason
- Risk
- Preview

输入：

- 允许一次：`1`、`y`、`yes`、`是`、`允许`
- 本会话始终允许：`2`、`a`、`always`、`始终允许`、`本会话允许`
- 拒绝：`3`、`n`、`no`、`否`、`拒绝`
- 详情：`d`、`detail`、`details`、`详情`

输入前后去空格，英文大小写不敏感。空输入、Ctrl+C、Ctrl+D、非 TTY、UI 异常默认拒绝当前调用。

“本会话始终允许”会创建一条内存 session `allow` 规则，尽可能精确到同一工具和同一路径，或同一 Bash 命令。进程退出后规则消失。

## 7. Agent 状态机

Agent 使用可恢复生成器处理 HITL：

1. 模型返回 tool calls。
2. `PermissionChecker` 返回 `ask`。
3. Agent 发出 `PermissionRequested`。
4. App 暂停流式 UI 并读取确认。
5. App 发送 `PermissionResponse` 回 Agent。
6. Agent 校验 `request_id`。
7. 允许则执行工具；拒绝则写入拒绝型 tool result。
8. 模型继续推理。

Agent 不通过重新调用 `Agent.run()` 实现确认。多工具调用会先完成权限判断和所有 ASK 询问，再执行允许的调用；DENY 不进入线程池，一个调用被拒绝不取消其他独立允许调用。

## 8. 结构化错误码

至少支持：

- `dangerous_command_blocked`
- `sensitive_path_blocked`
- `path_outside_workspace`
- `symlink_escape_blocked`
- `tool_not_allowed_in_mode`
- `permission_rule_denied`
- `user_denied`
- `invalid_tool_arguments`
- `permission_internal_error`

用户拒绝、模式拒绝、规则拒绝和系统硬拦截必须可区分。

## 9. 模式切换

支持：

- `/mode`
- `/mode default`
- `/mode accept-edits`
- `/mode plan`
- `/mode yolo`

兼容快捷命令：

- `/plan`：切换 Plan。
- `/do`：切换 Accept Edits。

切换 YOLO 时必须提示：YOLO 会绕过普通权限确认，但危险命令、路径沙箱和敏感文件保护仍然有效。

## 10. 非目标

本章不实现：

- 网络访问限制；
- CPU、内存、磁盘、进程数等资源配额；
- 持久化审计日志；
- 完整操作系统沙箱。

Bash 不是完整操作系统沙箱。
