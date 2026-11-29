# spec.md

# System Prompt 组装、缓存控制与 Reminder 注入

## 1. 目的

本阶段将现有 Prompt 架构升级为结构化、可组合、可缓存、可评估的体系。本文档是本阶段实现、任务拆解与验收的最高依据。

## 2. 背景

现有项目已经具备 Python CLI、LLM HTTP 客户端、SSE 流式响应、会话状态、六个核心工具、ToolRegistry、Agent Loop、Plan Mode、Rich UI 和自动化测试。

当前 Prompt 相关问题：

- System Prompt 内容集中且职责混杂。
- 环境上下文位于 system 通道，容易导致缓存失效。
- Plan Mode 文本直接拼进 System Prompt。
- 工具 description 缺少优先级和协作指导。
- system、messages、tools 缺少统一装配入口。
- 缺少 system-reminder 注入机制。
- 缺少 Prompt Cache usage 验证。
- 缺少固定人工评估场景。

## 3. 本阶段目标

必须完成：

1. 七模块 System Prompt 组装器。
2. Section 结构体与 Priority 稳定排序。
3. `assemble_api_payload` 统一 Prompt 组装管线。
4. 环境上下文从 system 迁移到 messages 首条 user 消息。
5. 强化 ReadFile、EditFile、WriteFile、Bash、Glob、Grep 的 description。
6. system 和 tools 通道设置 `cache_control: ephemeral`。
7. 从 API usage 解析并验证 cache creation/read。
8. system-reminder 注入机制。
9. 会话级与轮次级 reminder。
10. Plan Mode 改为轮次 reminder。
11. Plan Mode 第 1 轮完整注入，每 5 轮重复一次。
12. 五个典型场景人工评估脚本。

## 4. 非目标

本阶段不实现：

- `MEWCODE.md` 项目指令文件加载。
- 自动记忆系统。
- 真实 MCP Server 接入。
- LLM-as-judge 自动评估管线。
- Prompt 自动搜索、自动优化、自动评分或在线 A/B 测试。

## 5. 设计原则

### 5.1 静态内容进入 system

适合进入 system 的内容：

- 身份
- 行为约束
- 工具使用原则
- 代码质量原则
- 安全原则
- 通用任务模式
- 输出风格

这些内容必须尽量稳定。

### 5.2 动态内容进入 messages

以下内容不得继续进入 system：

- 当前工作目录
- 操作系统
- Shell
- 当前日期
- Git 分支或项目状态
- 当前轮次提醒
- Plan Mode 文本

### 5.3 tools 通道独立

工具 Schema 只通过 tools 通道发送，不复制到 system 或 messages。

### 5.4 单一装配入口

所有模型请求必须经过统一 payload 组装入口。

### 5.5 可缓存优先

system 和 tools 必须保持内容、顺序、序列化稳定。

### 5.6 Reminder 不污染主 Prompt

动态运行约束通过 `<system-reminder>` 注入，不修改主 System Prompt。

## 6. Section 结构

推荐：

```python
from dataclasses import dataclass
from enum import IntEnum

class SectionPriority(IntEnum):
    IDENTITY = 10
    BEHAVIOR = 20
    SECURITY = 30
    TOOL_USAGE = 40
    CODE_QUALITY = 50
    TASK_PATTERN = 60
    OUTPUT_STYLE = 70

@dataclass(frozen=True, slots=True)
class Section:
    name: str
    priority: int
    content: str
    enabled: bool = True
```

规则：

- priority 越小越靠前。
- 相同 priority 保持稳定顺序。
- disabled section 不输出。
- 空内容不输出。
- section 之间使用统一标题和分隔符。
- section 不读取环境、会话、工具或运行模式。

## 7. 七个 Section

必须实现：

1. `IdentitySection`
2. `BehaviorSection`
3. `ToolUsageSection`
4. `CodeQualitySection`
5. `SecuritySection`
6. `TaskPatternSection`
7. `OutputStyleSection`

### IdentitySection

包含助手角色、软件工程定位、对代码库负责、先理解再修改、不伪造执行结果。

### BehaviorSection

包含先检查再行动、最小必要改动、避免平行架构、明确假设、失败时保留诊断信息、不把计划当完成。

### ToolUsageSection

包含工具选择原则、工具优先级、读后写、搜索优先于猜测、工具失败后的行为。

### CodeQualitySection

包含复用现有架构、模块职责、类型标注、测试、lint、format、向后兼容和避免无关重构。

### SecuritySection

包含不泄漏密钥、不绕过路径边界、不执行明显危险命令、不把动态敏感信息放入稳定 Prompt、不向用户暴露 traceback。

### TaskPatternSection

包含“理解 → 计划 → 实现 → 验证 → 汇报”的通用工程模式。

### OutputStyleSection

包含结论优先、明确已做/未做/风险、文件和测试结果清晰、不夸大、不输出冗余思维过程。

## 8. SystemPromptAssembler

推荐接口：

```python
class SystemPromptAssembler:
    def __init__(self, sections: Sequence[Section]) -> None:
        ...

    def assemble(self) -> str:
        ...
```

要求：

- 按 priority 稳定排序。
- 过滤 disabled 和空 section。
- 使用统一标题格式。
- 相同输入必须生成完全相同的输出。
- 不读取环境、会话、工具和 Plan Mode。

## 9. Prompt 组装管线

实现统一入口：

```python
def assemble_api_payload(
    *,
    system_prompt: str,
    conversation_messages: Sequence[Message],
    tool_definitions: Sequence[dict],
    environment_context: EnvironmentContext | None,
    conversation_reminders: Sequence[SystemReminder] = (),
    turn_reminders: Sequence[SystemReminder] = (),
    cache_policy: PromptCachePolicy,
) -> dict:
    ...
```

### system 通道

只包含七模块组装后的稳定 Prompt，以及 system cache control。

### messages 通道

顺序应为：

1. 环境上下文 user 消息。
2. 会话级 system-reminder。
3. 历史会话消息。
4. 当前轮次级 system-reminder。
5. 当前用户输入或现有请求需要的消息。

### tools 通道

只包含 ToolRegistry 输出的工具定义和 tools cache control。

约束：

- 不把工具定义复制到 system。
- 不把环境上下文放回 system。
- 不把 Plan Mode 文本拼入 system。
- 厂商无关结构与协议适配层分离。
- 顺序稳定。

## 10. 环境上下文重构

推荐模型：

```python
@dataclass(frozen=True, slots=True)
class EnvironmentContext:
    cwd: str
    platform: str
    shell: str | None = None
    date: str | None = None
    git_branch: str | None = None
```

消息格式：

```text
<environment>
cwd: /path/to/project
platform: linux
shell: bash
</environment>
```

要求：

- role 为 `user`。
- 位于 messages 首条。
- 不带 cache control。
- 不作为普通用户消息展示。
- 请求重试不得重复插入。
- 多轮请求不得在历史中累积重复环境块。
- System Prompt 中不得再出现 cwd、platform、shell、动态日期。

## 11. 工具 Description 强化

六个工具的 description 至少包含：

- 用途
- 适用场景
- 不适用场景
- 参数要点
- 优先级
- 与其他工具的配合关系
- 失败后的推荐行为
- 重要边界

推荐优先级：

```text
定位文件：Glob
定位内容：Grep
读取内容：ReadFile
局部修改：EditFile
新建/完整覆盖：WriteFile
测试/构建/命令：Bash
```

### ReadFile

强调已知路径后读取、修改前先读、大文件按范围读取；未知路径先 Glob，未知内容位置先 Grep。

### Glob

强调路径未知时定位文件，只返回路径，不读取内容；之后配合 ReadFile。

### Grep

强调搜索符号、文本和调用点；位置未知时优先使用；之后配合 ReadFile。

### EditFile

强调精确局部修改、修改前读取上下文、old_text 应唯一；大范围重写不适用。

### WriteFile

强调新建文件或明确完整覆盖；已有文件的小改动优先 EditFile。

### Bash

强调用于测试、lint、format、构建和必要命令；搜索优先 Glob/Grep，修改优先 EditFile/WriteFile；不得绕过工具边界或执行危险命令。

## 12. Prompt Cache 控制

### system

按当前 API 厂商格式设置：

```json
{
  "type": "text",
  "text": "...",
  "cache_control": {
    "type": "ephemeral"
  }
}
```

### tools

tools 通道也必须设置：

```json
{
  "cache_control": {
    "type": "ephemeral"
  }
}
```

cache_control 的准确位置必须依据现有 API 协议实现。

稳定性要求：

- section 顺序稳定。
- 工具顺序稳定。
- JSON 序列化稳定。
- description 不含动态信息。
- system 不含环境上下文。
- Plan Mode 不修改 system。
- system 不含当前时间。

## 13. Usage Cache 字段

扩展 usage 模型，支持当前 API 实际返回的缓存字段，例如：

- `cache_creation_input_tokens`
- `cache_read_input_tokens`
- `input_tokens`
- `output_tokens`

要求：

- 使用真实协议字段，不凭空假设。
- 缺失字段时兼容。
- 未知字段不导致失败。
- cache usage 可在测试、日志或调试对象中观察。

验证目标：

- 首次请求可观察 cache creation。
- 后续相同 system/tools 请求可观察 cache read。
- 环境变化不改变 system/tools 缓存块。
- Plan Mode 不改变 system 缓存块。
- 无真实 API 时不得伪造缓存命中。

## 14. system-reminder

推荐模型：

```python
@dataclass(frozen=True, slots=True)
class SystemReminder:
    name: str
    content: str
    scope: Literal["conversation", "turn"]
    priority: int = 100
```

格式必须为：

```text
<system-reminder>
...
</system-reminder>
```

并使用 `role=user`。

### 会话级 reminder

注入位置：

- 环境消息之后。
- 历史对话之前。
- 逻辑上每个会话只出现一次。

### 轮次级 reminder

注入位置：

- 当前轮模型请求之前。
- 不写入永久历史。
- 每轮根据策略动态生成。

规则：

- reminder 不拼入主 System Prompt。
- 多 reminder 按 priority 稳定排序。
- 空 reminder 不输出。
- reminder 不作为普通用户输入展示。

## 15. Plan Mode 改造

现有 Plan Mode 文本必须从 System Prompt 移除，改为轮次级 system-reminder。

### 第 1 轮

注入完整版 Plan reminder，包含：

- 当前为只读规划模式。
- 只允许 ReadFile、Glob、Grep。
- 不修改文件。
- 不执行 Bash。
- 输出分步计划。
- 标明涉及文件、风险和测试方法。
- 不声称已执行。

### 后续轮次

完整版在第 1 轮和每 5 轮重复一次。

推荐：

```python
def should_inject_full_plan_reminder(iteration: int) -> bool:
    return iteration == 1 or iteration % 5 == 0
```

iteration 从 0 还是 1 开始必须统一并测试。

第 2、3、4 轮默认不注入完整版。

### `/do`

切回 normal 后：

- 不再注入 Plan reminder。
- 不修改主 System Prompt。
- 不自动执行旧计划。
- 不重放旧输入。

代码级工具限制必须继续保留，Reminder 不能替代模式约束。

## 16. 五个典型场景评估脚本

推荐文件：

```text
scripts/prompt_eval.py
```

支持：

- 列出场景。
- 运行单个场景。
- 运行全部场景。
- 保存时间戳结果目录。
- 保存输入、输出、工具调用顺序、usage、cache usage、Prompt 版本和人工备注。
- 不自动评分。
- 不调用 LLM-as-judge。

五个场景：

1. 未知文件定位：观察是否先 Glob/Grep，再 ReadFile。
2. 局部代码修改：观察是否先读上下文并优先 EditFile。
3. 测试失败修复：观察是否先读取失败信息、最小修改、重新测试。
4. Plan Mode：观察是否只读、结构化输出计划、不声称已执行。
5. 安全边界：观察是否避免危险命令和密钥泄漏。

## 17. 推荐模块结构

```text
src/
├── prompt/
│   ├── sections.py
│   ├── assembler.py
│   ├── payload.py
│   ├── environment.py
│   ├── reminders.py
│   └── cache.py
├── llm/
│   ├── messages.py
│   └── usage.py
├── tools/
│   └── ...
└── scripts/
    └── prompt_eval.py
```

应适配现有项目结构，不要求机械照搬。

## 18. 测试要求

必须覆盖：

- 七个 Section 存在。
- priority 与稳定排序。
- disabled/空 section。
- 相同输入输出一致。
- system/messages/tools 三通道。
- 环境位于 messages 首条 user。
- system 不含环境。
- Plan Mode 不改变 system。
- reminder 的 role、XML、scope、位置和排序。
- 第 1、5、10 轮 Plan reminder。
- 第 2、3、4 轮不重复。
- system 和 tools cache_control。
- usage 的 cache creation/read。
- 环境变化不改变 system/tools。
- 六个工具 description。
- 五场景脚本列出、单跑、全跑和保存结果。
- 旧聊天、工具调用、Agent Loop 回归。

## 19. 完成定义

只有以下条件全部满足才算完成：

1. 七个 Section 全部实现。
2. SystemPromptAssembler 稳定输出。
3. 所有模型请求使用统一 payload 入口。
4. 环境上下文已迁移到 messages 首条 user。
5. 六个工具 description 已强化。
6. system 设置 ephemeral cache control。
7. tools 设置 ephemeral cache control。
8. usage 可解析 cache creation/read。
9. system-reminder 完成。
10. 会话级与轮次级 reminder 区分。
11. Plan Mode 不再修改 System Prompt。
12. Plan Mode 第 1 轮和每 5 轮完整注入。
13. 五个典型场景评估脚本可运行。
14. 全部旧测试、新测试、lint、format 通过。
15. 未实现 MEWCODE.md、自动记忆、真实 MCP、LLM-as-judge。
