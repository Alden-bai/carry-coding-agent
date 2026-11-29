# spec.md

## 1. 项目名称

**LLM Terminal Chat**

一个可在终端中运行的 LLM 多轮对话客户端：完成 LLM API 接入，提供清晰的命令行交互界面，并在单次会话内维护上下文。

---

## 2. 项目目标

本项目需要交付一个可直接运行的终端聊天程序，满足以下核心目标：

1. 能通过配置调用一个 **OpenAI-compatible LLM API**。
2. 用户可在终端中连续输入消息并获得模型回复。
3. 程序在同一会话中保留历史消息，支持多轮上下文。
4. 支持流式输出，模型内容边生成边显示。
5. 提供必要的错误处理、超时、重试和友好提示。
6. API Key 不写入代码，不输出到日志。
7. 项目结构清晰，可测试，可扩展到其他模型供应商。

---

## 3. 用户故事

### 3.1 基本对话

作为用户，我希望运行一条命令后进入聊天界面，输入问题并看到模型回复。

### 3.2 多轮上下文

作为用户，我希望继续追问时，模型能理解之前的对话内容。

### 3.3 清空会话

作为用户，我希望通过终端命令清空当前上下文，开始一段新对话。

### 3.4 查看状态

作为用户，我希望查看当前模型、API 地址、历史消息数量等状态，但不能泄露 API Key。

### 3.5 退出程序

作为用户，我希望通过 `/exit`、`/quit` 或 `Ctrl+C` 安全退出。

### 3.6 异常恢复

作为用户，当网络超时、鉴权失败或服务端返回错误时，我希望看到可理解的错误提示，并能继续输入，而不是程序直接崩溃。

---

## 4. 技术范围

### 4.1 默认技术栈

- Python 3.11+
- 终端交互：`rich`
- HTTP 客户端：`httpx`
- 配置：环境变量，可选 `.env`
- 测试：`pytest`
- 数据模型：标准库 `dataclasses` 或 `pydantic`
- 包管理：`pip`，可使用 `requirements.txt` 或 `pyproject.toml`

### 4.2 API 兼容协议

默认支持 OpenAI-compatible Chat Completions 接口：

```text
POST {LLM_BASE_URL}/chat/completions
Authorization: Bearer {LLM_API_KEY}
Content-Type: application/json
```

典型请求体：

```json
{
  "model": "your-model",
  "messages": [
    {"role": "system", "content": "You are a helpful assistant."},
    {"role": "user", "content": "你好"}
  ],
  "stream": true,
  "temperature": 0.7
}
```

实现时不能把供应商专属字段散落在业务代码中。API 调用应封装在独立客户端模块中，便于后续适配不同供应商。

---

## 5. 功能需求

## 5.1 启动与配置

程序支持以下环境变量：

| 变量 | 必填 | 默认值 | 说明 |
|---|---:|---|---|
| `LLM_API_KEY` | 是 | 无 | API 密钥 |
| `LLM_BASE_URL` | 否 | `https://api.openai.com/v1` | API 基础地址 |
| `LLM_MODEL` | 是 | 无 | 模型名称 |
| `LLM_SYSTEM_PROMPT` | 否 | `You are a helpful assistant.` | 系统提示词 |
| `LLM_TEMPERATURE` | 否 | `0.7` | 生成温度 |
| `LLM_TIMEOUT_SECONDS` | 否 | `60` | 请求超时 |
| `LLM_MAX_RETRIES` | 否 | `2` | 可重试错误的最大重试次数 |
| `LLM_MAX_CONTEXT_MESSAGES` | 否 | `40` | 最多保留的非 system 历史消息数 |

启动时必须校验必要配置：

- 缺少 `LLM_API_KEY` 时，提示如何设置并退出。
- 缺少 `LLM_MODEL` 时，提示如何设置并退出。
- 温度、超时、重试次数等配置值非法时，给出具体错误。

启动命令建议：

```bash
python -m llm_cli
```

也可额外提供：

```bash
llm-chat
```

---

## 5.2 终端界面

进入程序后显示：

- 应用名称
- 当前模型
- API Base URL
- 可用命令简表
- 输入提示符

示例：

```text
LLM Terminal Chat
Model: gpt-4.1-mini
Commands: /help /clear /history /status /exit

You >
```

显示要求：

- 用户输入与模型输出视觉上可区分。
- 模型回复使用流式输出。
- 等待首个 token 时显示加载状态。
- 不打印完整请求头，不打印 API Key。
- 普通错误使用简短提示；调试模式可显示更详细信息。

---

## 5.3 多轮对话

会话消息结构：

```python
{"role": "system" | "user" | "assistant", "content": str}
```

规则：

1. 每次启动创建一个新会话。
2. system 消息始终位于消息列表首位。
3. 用户输入后，先把 user 消息加入上下文，再发起请求。
4. 模型回复完整结束后，将 assistant 消息加入上下文。
5. 如果请求失败，本次 user 消息应回滚，避免留下没有对应回复的脏上下文。
6. `/clear` 清空 user 和 assistant 消息，但保留 system 消息。
7. 达到 `LLM_MAX_CONTEXT_MESSAGES` 时，按最旧优先删除历史消息。
8. 截断时尽量按完整 user/assistant 对删除，避免只留下半轮对话。

本期只要求**单次进程内多轮对话**，不要求重启后恢复历史。

---

## 5.4 内置命令

所有命令以 `/` 开头，不作为消息发送给模型。

| 命令 | 行为 |
|---|---|
| `/help` | 显示命令说明 |
| `/clear` | 清空当前对话历史，保留 system prompt |
| `/history` | 显示当前历史摘要或完整历史 |
| `/status` | 显示模型、Base URL、消息数、超时等安全状态 |
| `/system <text>` | 修改当前 system prompt，并清空旧对话 |
| `/retry` | 重新发送上一条失败或最近一条用户消息 |
| `/exit`、`/quit` | 退出程序 |

命令解析要求：

- 命令大小写可不敏感。
- 空输入不发起 API 请求。
- 未知命令给出提示，不退出程序。
- `/system` 未附带内容时显示用法。

---

## 5.5 流式响应

启用 `stream=true` 时：

1. 逐块读取服务端事件流。
2. 提取增量文本并立即输出。
3. 正确处理空增量、结束标志和非文本事件。
4. 收集所有增量，拼接为完整 assistant 消息。
5. 流中断时提示“响应未完成”，且不把不完整回复写入正式历史。
6. 终端输出结束后补换行，保持下一个提示符格式正常。

如果供应商不支持流式接口，可通过配置或客户端能力降级为非流式请求；但默认实现必须优先支持流式输出。

---

## 5.6 错误处理

至少区分以下错误：

| 类型 | 处理方式 |
|---|---|
| 配置缺失 | 启动失败，给出设置方法 |
| 401/403 | 提示鉴权失败，检查 API Key |
| 404 | 提示 Base URL、接口路径或模型名可能错误 |
| 429 | 提示限流；按退避策略重试 |
| 5xx | 提示服务暂时不可用；可重试 |
| 网络连接失败 | 提示检查网络和 Base URL；可重试 |
| 超时 | 提示请求超时；可重试 |
| 响应格式异常 | 提示接口返回不兼容；调试模式记录安全摘要 |
| Ctrl+C | 取消当前输入或请求；再次触发可退出 |
| EOF/Ctrl+D | 安全退出 |

重试策略：

- 只对网络错误、超时、429、部分 5xx 自动重试。
- 401、403、404 和请求参数错误不自动重试。
- 使用指数退避，例如 0.5 秒、1 秒、2 秒。
- 总重试次数受 `LLM_MAX_RETRIES` 控制。
- 重试时在终端显示简短状态。

---

## 5.7 日志与安全

必须满足：

- API Key 只从环境变量或安全配置中读取。
- 不在代码、测试样例、日志、异常信息中输出 API Key。
- `.env` 加入 `.gitignore`。
- 提供 `.env.example`，只放占位值。
- 日志默认记录事件类型、耗时、状态码，不记录完整 Authorization 头。
- 默认不记录完整对话内容。
- 错误信息中若包含请求 URL，可显示域名和路径，但不能拼接密钥。
- 终端历史中可能保存用户输入，此风险应在 README 中说明。

---

## 6. 非功能需求

### 6.1 可维护性

建议模块边界：

```text
llm_cli/
├── __init__.py
├── __main__.py
├── app.py
├── commands.py
├── config.py
├── conversation.py
├── client.py
├── errors.py
└── ui.py
tests/
├── test_config.py
├── test_conversation.py
├── test_commands.py
└── test_client.py
```

职责：

- `config.py`：读取和校验配置。
- `conversation.py`：管理 system/user/assistant 消息和上下文截断。
- `client.py`：封装 HTTP、流式解析、重试和错误映射。
- `commands.py`：解析内置命令。
- `ui.py`：终端显示、提示符、加载状态。
- `app.py`：主循环，串联各模块。
- `errors.py`：定义项目异常类型。

### 6.2 可测试性

- API 客户端必须支持注入 mock transport。
- 会话管理不依赖终端和网络。
- 命令解析为纯函数或低副作用模块。
- 核心逻辑具备单元测试。
- 自动化测试不能调用真实付费 API。

### 6.3 兼容性

- Linux、macOS、Windows Terminal 可运行。
- UTF-8 中文输入输出正常。
- 窄终端下不应因固定宽度排版崩溃。

### 6.4 性能

- 启动时间目标：普通环境下小于 2 秒。
- 用户提交后应立即显示等待状态。
- 流式内容到达后应尽快渲染，不做明显缓冲。
- 单次会话历史只保存在内存中。

---

## 7. 边界与不做事项

本期范围内不包含：

- Web 界面、桌面 GUI 或移动端。
- 用户账号体系。
- 多会话持久化。
- 数据库存储。
- 文件上传与多模态输入。
- Function Calling / Tool Calling。
- RAG、向量数据库或知识库。
- 多 Agent 编排。
- 消息 token 精确计费统计。
- 自动摘要超长上下文。
- 语音输入输出。

这些能力可以在后续版本扩展，但不能影响本期核心功能按时完成。

---

## 8. 关键设计决策与权衡

### 8.1 采用 OpenAI-compatible 协议

优点：

- 生态广。
- 大量模型服务可直接适配。
- 便于替换供应商。

权衡：

- 各供应商对流式事件和错误格式可能存在差异，因此解析层需要容错。

### 8.2 历史只保存在内存

优点：

- 实现简单。
- 不引入隐私和数据迁移问题。
- 满足“多轮对话”的最小目标。

权衡：

- 程序退出后历史丢失。

### 8.3 使用消息数量做上下文上限

优点：

- 不依赖特定 tokenizer。
- 跨模型兼容。

权衡：

- 不能精确控制 token 数量。
- 后续可增加 tokenizer 或自动摘要。

### 8.4 失败请求回滚 user 消息

优点：

- 避免上下文中出现无回答的孤立消息。
- 重试语义更清晰。

权衡：

- 需要单独保存最近一次用户输入以支持 `/retry`。

---

## 9. 建议目录与交付物

```text
project/
├── llm_cli/
│   ├── __init__.py
│   ├── __main__.py
│   ├── app.py
│   ├── client.py
│   ├── commands.py
│   ├── config.py
│   ├── conversation.py
│   ├── errors.py
│   └── ui.py
├── tests/
├── .env.example
├── .gitignore
├── pyproject.toml
├── README.md
├── spec.md
├── tasks.md
└── checklist.md
```

---

## 10. 验收标准

项目只有在以下条件全部满足时才算完成：

1. 配置正确时，可成功调用真实 LLM API。
2. 可在终端连续完成至少 5 轮对话。
3. 后续问题能携带之前的历史消息。
4. 模型回复可流式显示。
5. `/help`、`/clear`、`/history`、`/status`、`/system`、`/retry`、`/exit` 可用。
6. 缺少配置、鉴权失败、超时、限流和 5xx 有明确提示。
7. API Key 不出现在代码、日志和终端状态中。
8. 请求失败后，历史上下文不残留脏 user 消息。
9. 单元测试覆盖配置、会话、命令和客户端核心分支。
10. README 包含安装、配置、启动、命令和常见错误说明。
11. Linux/macOS/Windows Terminal 至少完成基本人工验证。
12. `checklist.md` 中所有必须项通过。
