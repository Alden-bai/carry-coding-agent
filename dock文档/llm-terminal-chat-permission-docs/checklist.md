# LLM Terminal Chat 权限系统验收清单

> 对应规格：`spec.md`  
> 对应任务：`tasks.md`  
> 验收原则：只标记已经由实现和测试证明的项目。

## A. 四种公开模式

- [x] Default：`read_file` 默认 `ALLOW`。
- [x] Default：`glob` 默认 `ALLOW`。
- [x] Default：`grep` 默认 `ALLOW`。
- [x] Default：`write_file` 默认 `ASK`。
- [x] Default：`edit_file` 默认 `ASK`。
- [x] Default：`bash` 默认 `ASK`。
- [x] Accept Edits：读/search/写/edit 默认 `ALLOW`。
- [x] Accept Edits：`bash` 默认 `ASK`。
- [x] Plan：读/search 默认 `ALLOW`。
- [x] Plan：普通 `write_file`、`edit_file`、`bash` 默认 `DENY`。
- [x] YOLO：普通读/search/写/edit/Bash 默认 `ALLOW`。
- [x] 默认模式为 `default`。
- [x] 旧 `guarded` 映射为 `default`。
- [x] 旧 `normal` 映射为 `accept_edits`。
- [x] 旧 `trusted` 映射为 `bypass_permissions`。
- [x] 旧 `locked` 映射为 `plan`。

## B. 决策优先级

- [x] 工具不存在会拒绝。
- [x] 工具禁用会拒绝。
- [x] 无效参数会拒绝并返回 `invalid_tool_arguments`。
- [x] 硬安全在规则和模式默认值之前执行。
- [x] 会话级规则优先于项目级规则。
- [x] 项目级规则优先于用户级规则。
- [x] 模式默认值作为规则未命中后的回退。
- [x] 只有最终 `ASK` 才触发 HITL。

## C. 危险命令

- [x] `rm -rf /` 被硬拒绝。
- [x] `rm -rf` 无目标被硬拒绝。
- [x] `rm -fr`、`rm -r -f`、`rm --recursive --force` 被硬拒绝。
- [x] `rm -rf .`、`rm -rf ..`、`rm -rf *`、`rm -rf ./*` 被硬拒绝。
- [x] 变量和命令替换目标被硬拒绝。
- [x] 命令拼接和换行中的危险命令被硬拒绝。
- [x] `bash -c "rm -rf /"` 和 `sh -c 'rm -rf /'` 被硬拒绝。
- [x] `curl ... | sh` / `wget ... | bash` 等下载后立即执行被硬拒绝。
- [x] `mkfs`、块设备覆盖、关机/重启、fork bomb 被硬拒绝。
- [x] `rm file.txt` 不被危险黑名单拒绝。
- [x] `rm -f output.txt` 不被危险黑名单拒绝。
- [x] `rm -rf build/`、`rm -rf dist/`、`rm -rf .pytest_cache/` 不被危险黑名单拒绝。
- [x] `pytest tests/ -q` 不被危险黑名单拒绝。

## D. 路径沙箱和敏感文件

- [x] `../` 逃逸被拒绝。
- [x] 工作区外绝对路径被拒绝。
- [x] 前缀相似目录不能绕过边界检查。
- [x] 工作区内符号链接指向工作区外时被拒绝。
- [x] 待创建文件通过外部符号链接父目录逃逸时被拒绝。
- [x] 空路径和 NUL 字节被拒绝。
- [x] YOLO 仍强制路径沙箱。
- [x] 真实 `.env` 被硬拒绝。
- [x] `.env.production` 等真实 `.env.*` 被硬拒绝。
- [x] `.env.example` 模板允许读取。
- [x] `credentials.json`、私钥、`*.key`、`*.pem` 按敏感路径处理。
- [x] Bash `cat .env`、`grep ... .env`、`sed ... .env`、`awk ... .env`、Python `open('.env')` 被硬拒绝。
- [x] `glob` 过滤真实敏感路径但保留模板。
- [x] `grep` 在打开文件前过滤敏感路径。

## E. HITL

- [x] 确认框显示 Tool。
- [x] 确认框显示 Summary。
- [x] 确认框显示 Reason。
- [x] 确认框显示 Risk。
- [x] 确认框显示 Preview。
- [x] `1`、`y`、`yes`、`是`、`允许` 表示允许一次。
- [x] `2`、`a`、`always`、`始终允许`、`本会话允许` 表示本会话始终允许。
- [x] `3`、`n`、`no`、`否`、`拒绝` 表示拒绝。
- [x] `d`、`detail`、`details`、`详情` 显示详情。
- [x] 空输入默认拒绝。
- [x] Ctrl+C 拒绝当前调用。
- [x] Ctrl+D 拒绝当前调用。
- [x] 非 TTY 默认拒绝。
- [x] UI 异常默认拒绝。

## F. 会话规则

- [x] 用户选择本会话始终允许后创建内存规则。
- [x] 同工具同路径后续直接允许。
- [x] 不同路径仍询问。
- [x] 新 `PermissionChecker` 不继承旧会话规则。
- [x] 会话 allow 不能覆盖危险命令。
- [x] 会话 allow 不能读取 `.env`。
- [x] 会话 allow 不能越过路径沙箱。

## G. Agent 集成

- [x] `ASK` 会发出 `PermissionRequested`。
- [x] App 使用 `send()` 把 `PermissionResponse` 发回 Agent。
- [x] Agent 校验 `request_id`。
- [x] 用户允许后从原位置继续执行工具。
- [x] 用户拒绝后写入 `user_denied` tool result。
- [x] 硬拒绝不产生 `PermissionRequested`。
- [x] 多工具调用中硬拒绝、用户拒绝和允许调用互不错误取消。
- [x] DENY 调用不进入线程池。

## H. 输出和错误码

- [x] 用户拒绝返回 `user_denied`。
- [x] 危险命令返回 `dangerous_command_blocked`。
- [x] 敏感路径返回 `sensitive_path_blocked`。
- [x] Plan 模式拒绝返回 `tool_not_allowed_in_mode`。
- [x] 路径外逃返回 `path_outside_workspace` 或无效路径。
- [x] 符号链接逃逸返回 `symlink_escape_blocked`。
- [x] 工具结果写回模型前会把 API key、Bearer token、password、secret、private_key 脱敏为 `[REDACTED]`。

## I. 文档与非目标

- [x] README 说明四种模式。
- [x] README 说明默认模式为 `default`。
- [x] README 说明 session > project > user > mode 默认值。
- [x] README 说明硬安全高于所有规则。
- [x] README 说明真实 `.env` 不可读取，模板允许读取。
- [x] README 说明 Bash 不是完整操作系统沙箱。
- [x] README 说明本章不实现网络限制、资源配额、持久审计日志。
- [x] CHANGELOG 记录模式和安全行为变化。
- [x] `.env.example` 使用新模式示例且不含真实凭据。

## J. 自动化验证

- [x] 权限模式矩阵测试通过。
- [x] 危险命令测试通过。
- [x] 敏感路径测试通过。
- [x] HITL UI 测试通过。
- [x] 会话规则测试通过。
- [x] Agent 集成测试通过。
- [x] 输出脱敏测试通过。
- [x] 焦点测试结果：217 passed。
- [x] `python -m pytest tests/ -v` 通过：369 passed。
- [x] `python -m ruff check .` 通过。
- [x] `python -m ruff format --check .` 通过。
- [ ] `git diff --check` 未通过：当前目录不是 Git worktree。
- [ ] `git status --short` 未通过：当前目录不是 Git worktree。
- [ ] `git diff --stat` 未通过：当前目录不是 Git worktree。

## K. 未完成或人工处理

- [x] 当前目录不是 Git worktree，Git 命令最终只能报告该事实。
- [ ] 真实 API 调用需人工验证。
- [ ] 交互式真实终端体验需人工验证。
- [ ] 未实现网络访问限制。
- [ ] 未实现资源配额。
- [ ] 未实现持久化审计日志。
- [ ] 未实现完整操作系统沙箱。

## 验收结论

- [x] 自动化验证完成；Git worktree 相关检查因当前目录没有 `.git` 不能完成。
