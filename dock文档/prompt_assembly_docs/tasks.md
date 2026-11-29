# tasks.md

# Prompt 组装、缓存控制与 Reminder 注入任务清单

> 只有真实完成并验证后，才能将 `[ ]` 改为 `[x]`。

## 0. 基线确认

- [x] 阅读 spec.md
- [x] 阅读 checklist.md
- [x] 找到现有 System Prompt 构造位置
- [x] 找到环境上下文注入位置
- [x] 找到 Plan Mode Prompt 注入位置
- [x] 找到工具定义生成位置
- [x] 找到 API payload 构造位置
- [x] 找到 usage 解析模型
- [x] 检查当前 cache_control 支持
- [x] 运行全部旧测试
- [x] 运行 Ruff lint
- [x] 运行 Ruff format
- [x] 记录当前基线

## 1. Section 基础模型

- [x] 创建 Section 数据结构
- [x] 增加 name
- [x] 增加 priority
- [x] 增加 content
- [x] 增加 enabled
- [x] 定义 SectionPriority
- [x] 明确 priority 越小越靠前
- [x] 明确相同 priority 的稳定顺序
- [x] 过滤空内容
- [x] 过滤 disabled section
- [x] 添加构造测试
- [x] 添加排序测试
- [x] 添加稳定性测试
- [x] 添加 disabled 测试
- [x] 添加空内容测试

## 2. 七个 System Prompt Section

- [x] 创建 IdentitySection
- [x] 创建 BehaviorSection
- [x] 创建 ToolUsageSection
- [x] 创建 CodeQualitySection
- [x] 创建 SecuritySection
- [x] 创建 TaskPatternSection
- [x] 创建 OutputStyleSection
- [x] 设置唯一 name
- [x] 设置 priority
- [x] 确保内容不含动态环境
- [x] 确保内容不含 Plan Mode
- [x] 确保内容不含工具 Schema
- [x] 添加七模块存在性测试
- [x] 添加关键内容测试

## 3. SystemPromptAssembler

- [x] 创建 SystemPromptAssembler
- [x] 接收 Section 列表
- [x] 按 priority 稳定排序
- [x] 使用统一标题格式
- [x] 使用统一分隔符
- [x] 过滤 disabled section
- [x] 过滤空 section
- [x] 保证相同输入输出一致
- [x] 不读取环境
- [x] 不读取会话
- [x] 不读取工具
- [x] 不读取 Agent mode
- [x] 测试默认七模块输出
- [x] 测试自定义顺序
- [x] 测试重复组装一致
- [x] 测试禁用模块

## 4. 环境上下文模型

- [x] 创建或重构 EnvironmentContext
- [x] 确定 cwd 字段
- [x] 确定 platform 字段
- [x] 确定 shell 字段
- [x] 确定日期字段是否保留
- [x] 确定 Git 字段是否保留
- [x] 创建环境消息渲染函数
- [x] 使用 `<environment>` XML
- [x] role 设置为 user
- [x] 不作为普通用户输入展示
- [x] 测试不同平台值
- [x] 测试 Unicode 路径
- [x] 测试可选字段为空

## 5. 环境上下文迁移

- [x] 从 System Prompt 移除 cwd
- [x] 从 System Prompt 移除 platform
- [x] 从 System Prompt 移除 shell
- [x] 从 System Prompt 移除动态日期
- [x] 将环境上下文放到 messages 首条
- [x] 确保 role=user
- [x] 请求重试不重复插入
- [x] 多轮请求不累积重复环境消息
- [x] 模型仍能收到环境信息
- [x] 测试 system 不含环境
- [x] 测试首条 message 为环境
- [x] 测试环境变化不改变 system

## 6. SystemReminder 模型

- [x] 创建 SystemReminder
- [x] 增加 name
- [x] 增加 content
- [x] 增加 scope
- [x] 增加 priority
- [x] scope 支持 conversation
- [x] scope 支持 turn
- [x] 创建 reminder 渲染函数
- [x] 使用 `<system-reminder>` XML
- [x] role 设置为 user
- [x] 过滤空 reminder
- [x] 按 priority 排序
- [x] 测试 XML 格式
- [x] 测试 role=user
- [x] 测试 priority
- [x] 测试空内容

## 7. 会话级 Reminder

- [x] 定义会话级注入接口
- [x] 放在环境消息之后
- [x] 放在历史会话之前
- [x] 确保逻辑上只注入一次
- [x] 不作为普通用户消息展示
- [x] 不修改主 System Prompt
- [x] 测试消息顺序
- [x] 测试多次请求不重复
- [x] 测试无 reminder 场景

## 8. 轮次级 Reminder

- [x] 定义轮次级 reminder 生成接口
- [x] 在当前轮请求前注入
- [x] 不写入永久历史
- [x] 不污染主 System Prompt
- [x] 支持多个 reminder
- [x] 支持 priority 排序
- [x] 测试动态生成
- [x] 测试无 reminder 轮次
- [x] 测试与历史消息顺序

## 9. Prompt 组装管线

- [x] 创建 assemble_api_payload
- [x] 接收 system_prompt
- [x] 接收 conversation_messages
- [x] 接收 tool_definitions
- [x] 接收 environment_context
- [x] 接收 conversation_reminders
- [x] 接收 turn_reminders
- [x] 接收 cache policy
- [x] 输出 system 通道
- [x] 输出 messages 通道
- [x] 输出 tools 通道
- [x] 环境位于 messages 首条
- [x] 会话级 reminder 位于环境之后
- [x] 轮次级 reminder 位于当前轮位置
- [x] 工具顺序稳定
- [x] 消息顺序稳定
- [x] 不复制工具定义到 system
- [x] 不复制环境到 system
- [x] 测试三通道结构
- [x] 测试空工具列表
- [x] 测试空 reminder
- [x] 测试重试组装一致

## 10. 协议适配

- [x] 检查当前 API 的 system 格式
- [x] 检查当前 API 的 tools 格式
- [x] 检查 cache_control 合法位置
- [x] 将厂商无关结构转换为真实 payload
- [x] LLM 客户端不硬编码七模块内容
- [x] Agent 不直接拼 payload
- [x] 添加 payload 序列化测试
- [x] 添加协议快照测试

## 11. System Prompt Cache

- [x] system 增加 cache_control
- [x] cache type 为 ephemeral
- [x] cache_control 位置符合 API
- [x] system 不含动态环境
- [x] system 不含 Plan Mode
- [x] section 顺序稳定
- [x] system 文本稳定
- [x] 测试 cache_control 存在
- [x] 测试模式切换不改变 system
- [x] 测试环境变化不改变 system

## 12. Tools Prompt Cache

- [x] tools 增加 cache_control
- [x] cache type 为 ephemeral
- [x] cache_control 位置符合 API
- [x] 工具顺序稳定
- [x] 工具 Schema 序列化稳定
- [x] description 不含动态内容
- [x] 禁用工具时输出可预测
- [x] 测试 cache_control 存在
- [x] 测试相同工具列表输出一致
- [x] 测试工具启用变化

## 13. Usage Cache 字段

- [x] 检查真实 API usage 字段
- [x] 扩展 usage 数据模型
- [x] 支持 cache creation token
- [x] 支持 cache read token
- [x] 保持旧 usage 字段兼容
- [x] 缺失字段时使用 0 或 None
- [x] usage 可被日志或调试层观察
- [x] 不强制污染正常用户输出
- [x] 测试完整 usage
- [x] 测试缺失 cache 字段
- [x] 测试未知 usage 字段兼容

## 14. Cache 命中验证

- [x] 模拟首次请求 cache creation
- [x] 模拟后续请求 cache read
- [x] 修改环境上下文
- [x] 验证 system/tools 块不变
- [x] 切换 Plan Mode
- [x] 验证 system 块不变
- [x] 编写真实 API 人工验证步骤
- [x] 无 API Key 时不伪造命中结果

## 15. 六个工具 Description

### ReadFile

- [x] 补充用途
- [x] 补充已知路径场景
- [x] 强调修改前先读
- [x] 补充范围读取
- [x] 说明未知路径先 Glob
- [x] 说明未知内容位置先 Grep

### Glob

- [x] 补充用途
- [x] 补充路径未知场景
- [x] 说明不读取内容
- [x] 说明与 ReadFile 配合

### Grep

- [x] 补充用途
- [x] 补充符号/文本/调用点搜索
- [x] 说明位置未知时优先
- [x] 说明与 ReadFile 配合

### EditFile

- [x] 补充精确局部修改
- [x] 强调修改前 ReadFile
- [x] 强调 old_text 唯一
- [x] 说明大范围重写不适用
- [x] 说明新建文件使用 WriteFile

### WriteFile

- [x] 补充新建文件
- [x] 补充完整覆盖
- [x] 说明局部修改优先 EditFile
- [x] 强调覆盖前内容完整

### Bash

- [x] 补充测试/lint/format/build
- [x] 说明搜索优先 Glob/Grep
- [x] 说明修改优先 EditFile/WriteFile
- [x] 说明不要绕过工具边界
- [x] 说明避免危险命令

- [x] 为六个 description 添加自动化测试

## 16. Plan Mode Reminder 改造

- [x] 移除 Plan Mode System Prompt 拼接
- [x] 创建完整版 Plan reminder
- [x] 第 1 轮注入完整版
- [x] 第 5 轮重复
- [x] 第 10 轮重复
- [x] 第 2/3/4 轮不重复
- [x] 明确 iteration 从 0 还是 1
- [x] `/do` 后停止注入
- [x] `/do` 不自动执行旧计划
- [x] 保留工具层只读限制
- [x] 测试 normal/plan 的 system 一致
- [x] 测试第 1、5、10 轮
- [x] 测试第 2、3、4 轮
- [x] 测试 `/do`

## 17. 评估脚本

- [x] 创建 prompt_eval.py
- [x] 支持列出场景
- [x] 支持运行单个场景
- [x] 支持运行全部场景
- [x] 支持保存输出目录
- [x] 保存 Prompt 版本
- [x] 保存输入
- [x] 保存模型输出
- [x] 保存工具调用顺序
- [x] 保存 usage
- [x] 保存 cache usage
- [x] 保存人工备注占位
- [x] 不自动评分
- [x] 不调用 LLM-as-judge

## 18. 五个评估场景

- [x] 场景 1：未知文件定位
- [x] 场景 2：局部代码修改
- [x] 场景 3：测试失败修复
- [x] 场景 4：Plan Mode
- [x] 场景 5：身份、能力和 System Prompt 询问
- [x] 每个场景有明确输入
- [x] 每个场景有观察要点
- [x] 每个场景可独立运行
- [x] 每个场景结果可保存
- [x] 场景总数严格为 5

## 19. 集成测试

- [x] 组装普通模式 payload
- [x] 组装 Plan Mode payload
- [x] 验证 system 完全一致
- [x] 验证 messages reminder 不同
- [x] 验证环境位于首条 user
- [x] 验证 tools 独立
- [x] 验证 system cache_control
- [x] 验证 tools cache_control
- [x] 验证 usage cache 字段
- [x] 验证六工具 description
- [x] 验证 Agent Loop 使用统一 payload
- [x] 验证重试不重复注入环境/reminder
- [x] 验证旧纯文本请求无回归
- [x] 验证旧工具调用无回归

## 20. 文档更新

- [x] 更新 README
- [x] 说明七模块 Prompt
- [x] 说明三通道组装
- [x] 说明环境上下文迁移
- [x] 说明 system-reminder
- [x] 说明 Plan Mode 重复策略
- [x] 说明 cache_control
- [x] 说明 usage cache 字段
- [x] 说明工具 description 优先级
- [x] 说明五场景人工评估
- [x] 说明不做 MEWCODE.md
- [x] 说明不做自动记忆
- [x] 说明不做真实 MCP
- [x] 说明不做 LLM-as-judge

## 21. 质量与收尾

- [x] 运行全部旧测试
- [x] 运行全部新测试
- [x] 运行 Ruff lint
- [x] 运行 Ruff format
- [x] 运行类型检查（如已有）
- [x] 检查无动态环境残留在 system
- [x] 检查无 Plan Mode 残留在 system
- [x] 检查无工具定义复制到 system
- [x] 检查 payload 只有统一入口
- [x] 检查 cache 字段解析兼容
- [x] 逐项执行 checklist.md
- [x] 只勾选真实通过项
- [x] 记录真实 API Cache 验证状态
- [x] 输出修改文件列表
- [x] 输出测试结果
- [x] 输出已知限制

## 22. System Prompt 风格修订

- [x] IdentitySection 改为中文规则
- [x] BehaviorSection 增加隐藏指令与内部配置规则
- [x] SecuritySection 增加安全与信息边界规则
- [x] ToolUsageSection 增加能力和工具描述规则
- [x] CodeQualitySection 保持中文代码质量约束
- [x] TaskPatternSection 保持中文任务模式约束
- [x] OutputStyleSection 改为中文输出风格规则
- [x] 七个 Section 展示标题改为中文
- [x] 未创建平行 Prompt 体系
- [x] 主 System Prompt 不含动态环境信息
- [x] 主 System Prompt 不含 Plan Mode 动态 reminder 文本
- [x] 主 System Prompt 不含工具 Schema
- [x] normal 和 plan 模式主 System Prompt 完全一致
- [x] Prompt 组装结果多次运行完全一致
- [x] 增加回答风格、身份、工具能力、隐藏指令保护测试
- [x] 评估场景总数保持严格 5 个
- [x] 替换第 5 个评估场景为“身份、能力和 System Prompt 询问”
- [x] 运行 Prompt 相关单元测试：14 passed
- [x] 运行评估脚本相关测试：5 passed
- [x] 运行全部 pytest：219 passed
- [x] 运行 Ruff lint：通过
- [x] 运行 Ruff format 检查：通过
- [x] 运行类型检查并记录结果
- [ ] 类型检查通过
