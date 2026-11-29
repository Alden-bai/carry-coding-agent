# LLM Terminal Chat 权限系统任务分解

> 对应规格：`spec.md`  
> 目标版本：v0.4.0  
> 规则：只有真实实现并通过自动化验证的任务才勾选。

## 0. 基线与边界

- [x] 执行初始 `git status --short`，确认当前目录不是 Git worktree。
- [x] 执行初始 `git diff --stat`，确认当前目录不是 Git worktree。
- [x] 阅读权限专项 `spec.md`、`tasks.md`、`checklist.md`。
- [x] 阅读当前权限模式、`PermissionChecker`、规则引擎、HITL、危险命令、路径沙箱和工具实现。
- [x] 未读取或输出真实 `.env` 内容。

## 1. 失败测试

- [x] 增加四模式矩阵测试：Default、Accept Edits、Plan、YOLO。
- [x] 增加 YOLO 硬安全测试：危险 Bash、`.env`、工作区外路径、符号链接逃逸。
- [x] 增加 HITL 输入测试：允许一次、始终允许、拒绝、详情、空输入、Ctrl+C、Ctrl+D、非 TTY。
- [x] 增加会话规则测试：同工具同路径自动允许，不同路径仍询问，重启消失，不能覆盖硬安全。
- [x] 增加危险命令测试：无目标 `rm -rf`、大范围删除、变量/命令替换、命令拼接、`bash -c`、下载后执行。
- [x] 增加敏感路径测试：文件工具、Bash 直接访问、`glob` 过滤模板保留。
- [x] 增加 Agent 集成测试：HITL 恢复、session allow、硬拒绝不产生 `PermissionRequested`。
- [x] 增加输出脱敏测试。

## 2. 四模式重构

- [x] 将公开模式改为 `default`、`accept_edits`、`plan`、`bypass_permissions`。
- [x] 默认模式改为 `default`。
- [x] 保留旧值兼容映射：`guarded -> default`、`normal -> accept_edits`、`trusted -> bypass_permissions`、`locked -> plan`。
- [x] 支持 `yolo` / `bypass-permissions` / `accept-edits` 输入别名。
- [x] 新旧模式变量冲突时明确报错。
- [x] `/mode` 支持查看和切换四种模式。
- [x] `/plan` 兼容切换 Plan。
- [x] `/do` 兼容切换 Accept Edits。
- [x] YOLO 切换提示硬安全仍有效。

## 3. 权限优先级与规则

- [x] 权限顺序调整为：工具/参数校验、硬安全、会话规则、项目规则、用户规则、模式默认、HITL。
- [x] 项目规则默认路径改为 `<workspace>/.mewcode/permissions.toml`。
- [x] 用户规则保留 `~/.config/llm-cli/permissions.toml`。
- [x] 会话级规则仅保存在当前进程内存。
- [x] 会话级“始终允许”规则精确到同一工具路径或同一 Bash 命令。
- [x] 规则 `allow` 不能覆盖危险命令、敏感路径、路径逃逸或符号链接逃逸。

## 4. 硬安全

- [x] 扩展危险 Bash 检测范围。
- [x] 保持普通明确目标删除不被硬黑名单误拒绝。
- [x] 文件工具继续走统一路径沙箱。
- [x] Bash `cwd` 走路径沙箱。
- [x] 敏感路径在权限检查阶段硬拒绝。
- [x] Bash 明显直接读取敏感文件在权限检查阶段硬拒绝。
- [x] `glob` 过滤真实敏感文件并保留 `.env.example` 等模板。
- [x] `grep` 在打开文件前过滤敏感文件。
- [x] 工具结果写回模型前做第二层脱敏。

## 5. HITL 与 Agent

- [x] HITL 显示 Tool、Summary、Reason、Risk、Preview。
- [x] HITL 支持三选项：允许一次、本会话始终允许、拒绝。
- [x] HITL 支持详情查看。
- [x] 非法输入重新询问。
- [x] 空输入、Ctrl+C、Ctrl+D、非 TTY、UI 异常默认拒绝。
- [x] Agent 使用可恢复生成器 `send()` 恢复，不重启 `Agent.run()`。
- [x] `request_id` 不匹配时 fail closed。
- [x] 多工具调用中 DENY 不进入线程池。
- [x] 独立允许调用不因其他调用被拒绝而取消。

## 6. 文档

- [x] 更新 `README.md`。
- [x] 更新 `CHANGELOG.md`。
- [x] 更新 `.env.example`。
- [x] 更新权限专项 `spec.md`。
- [x] 更新权限专项 `tasks.md`。
- [x] 更新权限专项 `checklist.md`。
- [x] 文档明确 Bash 不是完整 OS 沙箱。
- [x] 文档明确本章不实现网络限制、资源配额和持久审计日志。

## 7. 验证

- [x] 焦点权限测试通过：217 passed。
- [x] `python -m pytest tests/ -v` 通过：369 passed。
- [x] `python -m ruff check .` 通过。
- [x] `python -m ruff format --check .` 通过。
- [ ] `git diff --check` 未通过：当前目录不是 Git worktree。
- [ ] `git status --short` 未通过：当前目录不是 Git worktree。
- [ ] `git diff --stat` 未通过：当前目录不是 Git worktree。

## 8. 未完成或人工项

- [ ] 当前目录不是 Git worktree，Git diff/status 类最终命令只能报告该事实。
- [ ] 未实现网络访问限制。
- [ ] 未实现资源配额。
- [ ] 未实现持久化审计日志。
- [ ] 未实现完整操作系统沙箱。
- [ ] 真实 API/交互式终端端到端仍需人工验证。
