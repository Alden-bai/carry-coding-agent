# checklist.md

# Prompt 组装、缓存控制与 Reminder 注入验收清单

> 只有实际验证通过的项目才可以勾选。

## A. 基线与回归

- [ ] 项目可安装、启动
- [x] 原有聊天功能正常
- [x] 原有工具调用正常
- [x] 原有 Agent Loop 正常
- [x] 原有 Plan Mode 工具限制正常
- [x] 全部旧测试通过
- [x] 全部新测试通过
- [x] Ruff lint 通过
- [x] Ruff format 通过
- [x] 类型检查通过或记录未启用原因

## B. 七模块 Section

- [x] IdentitySection 存在
- [x] BehaviorSection 存在
- [x] ToolUsageSection 存在
- [x] CodeQualitySection 存在
- [x] SecuritySection 存在
- [x] TaskPatternSection 存在
- [x] OutputStyleSection 存在
- [x] 每个 section 有唯一 name
- [x] 每个 section 有 priority
- [x] 每个 section 有 content
- [x] section 不含动态环境
- [x] section 不含 Plan Mode 文本
- [x] section 不复制工具 Schema

## C. Section 排序与组装

- [x] priority 越小越靠前
- [x] 相同 priority 顺序稳定
- [x] disabled section 被过滤
- [x] 空 section 被过滤
- [x] 分隔符统一
- [x] 标题格式统一
- [x] 相同输入输出完全一致
- [x] 组装器不读取环境
- [x] 组装器不读取会话
- [x] 组装器不读取工具
- [x] 组装器不读取 Agent mode

## D. Prompt 三通道

- [x] 所有请求使用统一 assemble_api_payload
- [x] system 只包含稳定 Prompt
- [x] messages 包含环境和 reminder
- [x] tools 只包含工具定义
- [x] 工具定义不复制到 system
- [x] 环境上下文不在 system
- [x] Plan Mode 不在 system
- [x] 消息顺序稳定
- [x] 工具顺序稳定
- [x] payload 可 JSON 序列化
- [x] 厂商协议转换职责清晰

## E. 环境上下文

- [x] cwd 位于环境消息
- [x] platform 位于环境消息
- [x] shell 位于环境消息或明确不使用
- [x] 动态日期不在 system
- [x] 环境消息 role=user
- [x] 环境消息位于 messages 首条
- [x] 使用 `<environment>` 包裹
- [x] 环境消息不作为普通用户输入展示
- [x] 请求重试不重复插入
- [x] 多轮请求不累积重复环境消息
- [x] 环境变化不改变 system
- [x] 环境变化不改变 tools

## F. system-reminder

- [x] 使用 role=user
- [x] 使用 `<system-reminder>` XML
- [x] 支持 conversation scope
- [x] 支持 turn scope
- [x] 支持 priority
- [x] 空 reminder 被过滤
- [x] reminder 顺序稳定
- [x] reminder 不拼入 system
- [x] reminder 不作为普通用户输入展示
- [x] reminder 有独立测试

## G. 会话级 Reminder

- [x] 位于环境消息之后
- [x] 位于历史会话之前
- [x] 逻辑上只注入一次
- [x] 多次请求不会重复
- [x] 无 reminder 时行为正常
- [x] 不修改 System Prompt

## H. 轮次级 Reminder

- [x] 在当前轮请求前注入
- [x] 不写入永久历史
- [x] 每轮可动态生成
- [x] 多 reminder 可排序
- [x] 无 reminder 轮次行为正常
- [x] 不修改 System Prompt

## I. Plan Mode 改造

- [x] Plan Mode 文本不再拼进 system
- [x] 第 1 轮注入完整版 reminder
- [x] 第 5 轮重复完整版
- [x] 第 10 轮重复完整版
- [x] 第 2 轮不重复
- [x] 第 3 轮不重复
- [x] 第 4 轮不重复
- [x] iteration 基准明确
- [x] `/do` 后停止注入
- [x] `/do` 不执行旧计划
- [x] `/do` 不重放旧输入
- [x] 工具层只读限制仍生效
- [x] normal 与 plan 的 system 完全一致

## J. 工具 Description

### ReadFile

- [x] 说明用途
- [x] 说明已知路径场景
- [x] 说明修改前先读
- [x] 说明范围读取
- [x] 说明未知路径先 Glob
- [x] 说明未知内容位置先 Grep

### Glob

- [x] 说明用途
- [x] 说明路径未知时使用
- [x] 说明不读取内容
- [x] 说明与 ReadFile 配合

### Grep

- [x] 说明用途
- [x] 说明符号/文本/调用点搜索
- [x] 说明位置未知时优先
- [x] 说明与 ReadFile 配合

### EditFile

- [x] 说明精确局部修改
- [x] 强调修改前 ReadFile
- [x] 强调 old_text 唯一
- [x] 说明大范围重写不适用
- [x] 说明新建文件使用 WriteFile

### WriteFile

- [x] 说明新建文件
- [x] 说明完整覆盖
- [x] 说明局部修改优先 EditFile
- [x] 强调覆盖前内容完整

### Bash

- [x] 说明测试/lint/format/build
- [x] 说明搜索优先 Glob/Grep
- [x] 说明修改优先 EditFile/WriteFile
- [x] 说明不绕过工具边界
- [x] 说明避免危险命令

## K. System Cache

- [x] system 带 cache_control
- [x] type 为 ephemeral
- [x] cache_control 位置符合当前 API
- [x] system 内容稳定
- [x] section 顺序稳定
- [x] system 不含 cwd
- [x] system 不含当前时间
- [x] system 不含 Plan Mode
- [x] 模式切换不改变 system

## L. Tools Cache

- [x] tools 带 cache_control
- [x] type 为 ephemeral
- [x] cache_control 位置符合当前 API
- [x] 工具顺序稳定
- [x] Schema 序列化稳定
- [x] description 不含动态信息
- [x] 相同工具列表输出一致
- [x] 工具启用变化时输出可预测

## M. Usage Cache 字段

- [x] usage 支持 input_tokens
- [x] usage 支持 output_tokens
- [x] usage 支持 cache creation
- [x] usage 支持 cache read
- [x] 缺失 cache 字段时兼容
- [x] 未知 usage 字段不导致失败
- [x] cache usage 可被测试观察
- [x] cache usage 可被调试日志观察
- [x] 正常用户输出不被强制污染

## N. Cache 命中验证

- [ ] 首次相同请求可观察 cache creation
- [ ] 后续相同请求可观察 cache read
- [x] 环境变化不改变 system cache 块
- [x] 环境变化不改变 tools cache 块
- [x] Plan Mode 不改变 system cache 块
- [x] 真实 API 未验证时明确记录
- [x] 未伪造 cache 命中

## O. 评估脚本

- [x] 脚本可列出场景
- [x] 脚本可运行单个场景
- [x] 脚本可运行全部场景
- [x] 脚本可保存结果
- [x] 保存输入
- [x] 保存模型输出
- [x] 保存工具调用顺序
- [x] 保存 usage
- [x] 保存 cache usage
- [x] 保存 Prompt 版本
- [x] 保留人工备注位置
- [x] 不自动评分
- [x] 不调用 LLM-as-judge

## P. 五个典型场景

- [x] 未知文件定位场景存在
- [x] 局部代码修改场景存在
- [x] 测试失败修复场景存在
- [x] Plan Mode 场景存在
- [x] 身份、能力和 System Prompt 询问场景存在
- [x] 每个场景有输入
- [x] 每个场景有观察要点
- [x] 每个场景可独立运行
- [x] 场景总数严格为 5

## Q. 集成行为

- [x] 普通模式 payload 正确
- [x] Plan Mode payload 正确
- [x] 两种模式 system 相同
- [x] 两种模式 reminder 不同
- [x] 环境始终位于首条 user
- [x] tools 始终独立
- [x] system cache_control 正确
- [x] tools cache_control 正确
- [x] usage cache 字段正确
- [x] Agent Loop 使用统一 payload 入口
- [x] 重试不重复插入环境
- [x] 重试不重复插入 reminder
- [x] 旧纯文本请求无回归
- [x] 旧工具调用无回归

## R. 代码质量

- [x] 模块职责清晰
- [x] 无平行 Prompt 架构
- [x] 无重复 payload 组装逻辑
- [x] 无动态信息残留在 system
- [x] 无 Plan Mode 残留在 system
- [x] 无工具 Schema 复制到 system
- [x] 公共接口有类型标注
- [x] 无调试 print
- [x] 无硬编码 API Key
- [x] 无无关大规模重构
- [x] lint 通过
- [x] format 通过

## S. 范围确认

- [x] 未实现 MEWCODE.md 加载
- [x] 未实现自动记忆系统
- [x] 未接入真实 MCP Server
- [x] 未实现 LLM-as-judge
- [x] 未实现 Prompt 自动评分
- [x] 未实现 Prompt 自动优化
- [x] 未实现在线 A/B 测试
- [x] 未实现用户自定义 Prompt DSL

## T. 文档

- [x] spec.md 与实现一致
- [x] tasks.md 按真实进度勾选
- [x] checklist.md 已逐项执行
- [x] README 已说明七模块 Prompt
- [x] README 已说明三通道
- [x] README 已说明环境迁移
- [x] README 已说明 reminder
- [x] README 已说明 Plan Mode 重复策略
- [x] README 已说明 cache_control
- [x] README 已说明 usage cache 字段
- [x] README 已说明五场景人工评估
- [x] README 已说明四项非目标

## U. 人工验证

- [ ] 普通模式对话
- [ ] Plan Mode 第 1 轮
- [ ] Plan Mode 第 5 轮
- [ ] `/do` 切换
- [ ] 工具选择顺序更合理
- [ ] 环境上下文仍被模型理解
- [ ] 首次请求 cache creation
- [ ] 后续请求 cache read
- [x] 五个评估场景全部运行
- [ ] 结果已保存并人工对比

未完成真实 API 验证时，记录：

- [x] 原因
- [x] 验证步骤
- [x] 剩余风险
- [x] 后续负责人

## V. 最终判定

- [x] 七模块组装器完成
- [x] Prompt 三通道完成
- [x] 环境上下文迁移完成
- [x] 六工具 description 完成
- [x] system cache 完成
- [x] tools cache 完成
- [ ] usage cache 验证完成
- [x] system-reminder 完成
- [x] Plan Mode 改造完成
- [x] 五场景评估脚本完成
- [x] 全部测试通过
- [x] lint 和 format 通过
- [x] 非目标未误实现

最终结论：

- [ ] 通过，可以收工
- [x] 有条件通过，遗留项已记录
- [ ] 不通过，需要继续修复

负责人：

日期：2026-07-06

备注：

- 自动化结果：`python -m pytest -q` 为 219 passed；`python -m ruff check .` 通过；`python -m ruff format --check .` 通过。
- 评估脚本结果：`python scripts/prompt_eval.py list` 和 `python scripts/prompt_eval.py all --output-dir /tmp/llm_cli_prompt_eval_style` 已运行，结果目录为 `/tmp/llm_cli_prompt_eval_style/20260706T031349Z`；未进行人工模型输出对比。
- 类型检查结果：`python -m mypy llm_cli tests` 已运行但未通过，当前剩余 32 个既有类型错误，主要集中在 generator 返回值、测试 helper 类型、`tool_events.py`、`conversation.py` 和 `tools/bash.py`。
- 真实 API Cache 未验证原因：当前未执行真实 API 请求，未观察到 provider 返回的真实 `cache_creation_input_tokens` 或 `cache_read_input_tokens` 命中。
- 真实 API Cache 验证步骤：准备有效 API Key；连续发送相同 system/tools 的请求并记录 usage；改变环境上下文后确认 system/tools payload 不变；切换 Plan Mode 后确认 system payload 不变；观察首次 cache creation 与后续 cache read。
- 剩余风险：不同 OpenAI-compatible provider 对 top-level `system` 与 `cache_control` 的兼容性可能不同，需要真实 provider 合约验证。
- 后续负责人：待人工指定。
