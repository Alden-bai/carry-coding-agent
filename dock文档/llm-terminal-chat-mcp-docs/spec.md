# LLM Terminal Chat MCP 客户端规格

> 目标版本：v0.5.0  
> 状态：Implemented in current workspace; manual Context7 validation pending  
> 适用项目：LLM Terminal Chat / MewCode  
> 关联文档：`tasks.md`、`checklist.md`

## 1. 背景

当前项目已经具备 ReAct Agent Loop、内置文件/Bash 工具、ToolRegistry、权限模式和 HITL。为了接入 Context7、数据库、浏览器、GitHub 等外部生态，本章新增 MCP Client。MewCode 启动时读取配置、连接 MCP Server、发现工具，并把远端工具包装成内部 `Tool`。对模型来说，MCP 工具与内置工具使用同一套 Function Calling、Agent Loop、权限检查和工具结果协议。

## 2. 本章目标

必须实现：

1. **JSON-RPC 2.0 协议类型**：请求、响应、错误响应、通知的编解码。
2. **Transport 抽象和两种实现**：
   - stdio：子进程管道通信；
   - Streamable HTTP：远程 Server 请求/响应。
3. **MCP Client**：
   - 初始化握手；
   - 工具发现；
   - 工具调用；
   - 请求 ID 与异步响应匹配；
   - 通知分流；
   - 生命周期关闭。
4. **MCPToolWrapper**：把 MCP 工具包装成现有 `BaseTool`。
5. **MCPManager**：
   - 配置加载与合并；
   - 连接缓存；
   - 工具动态注册；
   - Server 生命周期管理；
   - 启动状态汇总。
6. **环境变量隔离**：
   - stdio 子进程默认只获得 `PATH`、平台运行必需变量和配置显式声明的变量；
   - 不继承完整父进程环境；
   - 不泄露 API Key、token 等敏感值。
7. 与现有权限系统、Agent、ToolRegistry、Rich UI 和测试体系集成。

## 3. 非目标

本章不实现：

- MCP Resources；
- MCP Prompts；
- Sampling；
- Elicitation；
- Server 端实现；
- OAuth 登录流程；
- 工具市场；
- 自动安装 MCP Server；
- 持续 SSE 推送 UI；
- 远端文件系统映射；
- MCP Server 的系统级沙箱；
- 工具结果跨会话缓存。

若远程 Server 强制要求本章未实现的持续 SSE 能力，应返回清晰的 `unsupported capability`，不能无限等待。

## 4. 用户配置

建议支持三层 YAML 配置：

```text
用户级：~/.config/llm-cli/config.yaml
项目级：<workspace>/.mewcode/config.yaml
本地级：<workspace>/.mewcode/config.local.yaml
```

优先级：

```text
本地级 > 项目级 > 用户级
```

项目配置示例：

```yaml
mcp_servers:
  - name: context7
    transport: stdio
    command: npx
    args:
      - "-y"
      - "@upstash/context7-mcp"
    enabled: true
    required: false
    startup_timeout_seconds: 30
    request_timeout_seconds: 180

  - name: remote-docs
    transport: streamable_http
    url: https://example.com/mcp
    headers:
      Authorization: "Bearer ${REMOTE_MCP_TOKEN}"
    enabled: false
    required: false
    startup_timeout_seconds: 15
    request_timeout_seconds: 60
```

显式传递子进程环境变量：

```yaml
mcp_servers:
  - name: private-server
    transport: stdio
    command: python
    args: ["-m", "private_mcp_server"]
    env:
      PRIVATE_SERVER_TOKEN: "${PRIVATE_SERVER_TOKEN}"
      LOG_LEVEL: "warning"
```

约束：

- `${NAME}` 只在配置明确声明的 `env` 或 `headers` 中展开；
- 未声明变量不得传给子进程；
- 缺失变量时该 Server 启动失败；
- 错误只显示变量名，不显示变量值；
- Authorization、api_key、token、secret、password、private_key 等字段统一脱敏。

配置合并以 Server `name` 为键：

- 高优先级字段覆盖低优先级字段；
- `enabled: false` 可禁用低层配置；
- 不同名称的 Server 同时保留；
- 同一层重复 Server 名报错；
- 合并结果不得输出已经展开的 secret。

## 5. 启动体验

启动成功：

```text
Connected to 1 MCP server(s), 2 tools registered.
```

部分失败：

```text
Connected to 1 MCP server(s), 2 tools registered.
MCP warning: remote-docs failed to connect: request timed out.
```

未配置：

```text
No MCP servers configured.
```

默认情况下，一个非必需 Server 失败不阻止应用启动。若配置：

```yaml
required: true
```

则该 Server 初始化失败时应用启动失败。

## 6. 工具命名

MCP 工具注册到内部 ToolRegistry 时使用：

```text
mcp__<server_name>__<tool_name>
```

示例：

```text
mcp__context7__resolve_library_id
mcp__context7__query_docs
```

规范化规则：

- 转为小写；
- 仅保留字母、数字和下划线；
- 其他字符替换为 `_`；
- 连续下划线折叠；
- 规范化后冲突必须报错；
- 原始 Server 名和工具名保存在元数据中；
- 禁止静默覆盖内置工具或其他 MCP 工具。

## 7. 建议目录

```text
llm_cli/
├── mcp/
│   ├── __init__.py
│   ├── errors.py
│   ├── jsonrpc.py
│   ├── models.py
│   ├── config.py
│   ├── config_loader.py
│   ├── transport.py
│   ├── stdio_transport.py
│   ├── http_transport.py
│   ├── client.py
│   ├── runtime.py
│   ├── tool_wrapper.py
│   └── manager.py
```

现有模块可能修改：

```text
llm_cli/app.py
llm_cli/config.py
llm_cli/ui.py
llm_cli/tools/base.py
llm_cli/tools/registry.py
llm_cli/permissions/*
README.md
CHANGELOG.md
.env.example
pyproject.toml
```

## 8. JSON-RPC 2.0

### 8.1 数据类型

```python
JsonRpcId = str | int
```

至少定义：

- `JsonRpcRequest`
- `JsonRpcNotification`
- `JsonRpcSuccessResponse`
- `JsonRpcErrorObject`
- `JsonRpcErrorResponse`

使用 `dataclass(frozen=True, slots=True)`。

### 8.2 解码要求

- 必须验证 `jsonrpc == "2.0"`；
- 请求包含 `method` 和 `id`；
- 通知包含 `method` 且没有 `id`；
- 响应只能包含 `result` 或 `error`，不能同时存在；
- 拒绝布尔值 ID；
- 保留合法的任意 JSON params/result；
- 无效消息抛出稳定 `JsonRpcProtocolError`；
- 协议错误不得输出完整敏感消息体。

### 8.3 编码要求

- UTF-8；
- 紧凑 JSON；
- 不允许 NaN/Infinity；
- stdio 每条消息一行；
- stdout 只承载 JSON-RPC，日志必须走 stderr。

## 9. Transport 抽象

异步接口：

```python
class MCPTransport(Protocol):
    async def connect(self) -> None: ...
    async def send(self, message: JsonRpcMessage) -> None: ...
    async def receive(self) -> JsonRpcMessage: ...
    async def close(self) -> None: ...

    @property
    def is_connected(self) -> bool: ...
```

Transport 只负责建立通道、发送、接收和关闭，不负责 initialize、工具发现、请求 ID、响应 Future、ToolRegistry 或权限决策。

## 10. stdio Transport

### 10.1 子进程

使用：

```python
asyncio.create_subprocess_exec(command, *args, ...)
```

禁止：

- `shell=True`；
- 把 command 和 args 拼成 Shell 字符串。

管道：

- stdin：发送 JSON-RPC；
- stdout：读取 JSON-RPC；
- stderr：单独读取受控日志。

### 10.2 环境隔离

环境从空字典开始构造。允许：

- `PATH`；
- Windows 等平台启动所需的最小系统变量；
- 配置显式声明的变量。

默认禁止传递：

- `LLM_API_KEY`；
- 模型服务密钥；
- Authorization；
- `.env` 中的其他变量；
- 整份 `os.environ`。

建议接口：

```python
def build_isolated_env(
    configured_env: Mapping[str, str],
    parent_env: Mapping[str, str],
) -> dict[str, str]:
    ...
```

测试必须证明：父进程设置了测试 secret，配置未声明时子进程不可见。

### 10.3 收发

发送：

- 一条 JSON-RPC 编码为一行；
- 写入后 `drain()`；
- 连接关闭后发送报错。

接收：

- stdout 按行读取；
- 空行忽略；
- 单条消息有大小上限；
- 非 JSON 行视为协议错误；
- EOF 视为连接关闭或进程退出；
- stderr 不能送入协议解析器。

### 10.4 关闭

1. 标记 closing；
2. 取消 reader task；
3. 关闭 stdin；
4. 等待 grace period；
5. 超时后 terminate；
6. 再超时后 kill；
7. 回收子进程；
8. 失败全部 pending request。

关闭必须幂等，不留下僵尸进程。

## 11. Streamable HTTP Transport

使用现有 `httpx`。

支持：

- POST JSON-RPC；
- `application/json` 响应；
- Session ID header 保存与复用；
- 连接/读取超时；
- 最大响应体；
- 401/403、404、429、5xx 分类；
- JSON 解码错误；
- Header 脱敏。

安全要求：

- Authorization 不出现在日志或异常；
- 不向跨主机重定向转发 Authorization；
- 非 2xx 转换为明确异常；
- 原始敏感响应体不直接输出；
- 收到本章不支持的持续 `text/event-stream` 时返回 `MCPUnsupportedCapabilityError`。

## 12. MCP Client

### 12.1 状态机

```text
CREATED
CONNECTING
INITIALIZING
READY
CLOSING
CLOSED
FAILED
```

只有 `READY` 状态可调用工具。

### 12.2 请求与响应匹配

Client 维护：

```python
_next_request_id: int
_pending: dict[JsonRpcId, asyncio.Future[JsonValue]]
_reader_task: asyncio.Task[None] | None
```

请求流程：

1. 分配唯一 ID；
2. 创建 Future；
3. 放入 `_pending`；
4. 发送请求；
5. reader 收到响应后按 ID 完成对应 Future；
6. 超时后删除 pending；
7. JSON-RPC error 转成 `MCPRemoteError`；
8. 连接关闭时失败全部 pending。

必须支持响应乱序。未知 ID 只记录受控警告，不能完成其他请求。

### 12.3 初始化握手

1. Transport connect；
2. Client 发送 `initialize`；
3. 请求携带 protocol version、client capabilities、clientInfo；
4. 验证 Server 响应；
5. 保存 negotiated version、serverInfo、capabilities；
6. 发送 `notifications/initialized`；
7. 状态进入 READY。

### 12.4 工具发现

调用：

```text
tools/list
```

要求：

- 解析 tools 数组；
- 支持 `nextCursor` 分页；
- 校验 name、description、inputSchema；
- description 缺失时使用安全默认值；
- inputSchema 必须是对象；
- 同一 Server 重复工具名时报错。

### 12.5 工具调用

调用：

```text
tools/call
```

参数：

```json
{
  "name": "query_docs",
  "arguments": {
    "libraryId": "...",
    "query": "..."
  }
}
```

至少支持：

- text content；
- structured content；
- `isError=true`；
- JSON-RPC error；
- 请求超时；
- 结果大小上限；
- 未支持内容类型降级为说明文本，不让 Agent 崩溃。

### 12.6 通知

通知不能被误当响应。未知通知可以安全忽略并记录 debug。`tools/list_changed` 本章可只记录“重连后刷新”，不要求热更新。

## 13. 同步/异步桥接

现有 Tool 执行器大概率是同步接口，而 MCP Transport/Client 是异步接口。禁止在已经运行的事件循环中调用 `asyncio.run()`。

推荐：

- MCPManager 启动专用后台线程；
- 在线程内创建单一 asyncio loop；
- MCP Client 和 Transport 都运行在该 loop；
- `MCPToolWrapper.execute()` 使用 `asyncio.run_coroutine_threadsafe()`；
- 同步等待结果并应用 timeout；
- App 退出时停止 loop。

禁止每次工具调用创建新 loop。必须测试并发调用、乱序响应、超时和关闭。

## 14. MCPToolWrapper

`MCPToolWrapper` 继承现有 `BaseTool`。

模型看到：

- name：`mcp__server__tool`；
- description：远端描述 + 来源 Server；
- parameters：远端 `inputSchema`。

执行链路：

```text
Agent
 -> ToolRegistry
 -> PermissionChecker
 -> MCPToolWrapper.execute()
 -> MCPClient.call_tool()
 -> MCP Server
 -> ToolResult
 -> Conversation
```

建议为 BaseTool 增加：

```python
source: Literal["builtin", "mcp"] = "builtin"
source_name: str | None = None
remote_tool_name: str | None = None
external_side_effects: bool = False
```

成功 ToolResult metadata：

```json
{
  "source": "mcp",
  "server": "context7",
  "remote_tool": "query_docs"
}
```

失败至少区分：

- `mcp_connection_error`
- `mcp_request_timeout`
- `mcp_remote_error`
- `mcp_tool_error`
- `mcp_protocol_error`

不得把 headers、env 或远端敏感调试对象直接写给模型。

## 15. 权限系统集成

MCP 工具不能绕过现有 PermissionChecker。

建议默认决策：

| 权限模式 | MCP 工具默认决策 |
|---|---|
| Default | ASK |
| Accept Edits | ASK |
| Plan | DENY |
| YOLO / Bypass Permissions | ALLOW |

规则可匹配：

```toml
[[rules]]
id = "allow-context7"
effect = "allow"
tools = ["mcp__context7__*"]
reason = "允许查询 Context7"
```

HITL 必须展示：

```text
Source: MCP
Server: context7
Remote tool: query_docs
```

参数预览继续使用现有脱敏机制。Plan 模式拒绝时不能向 Server 发送请求。YOLO 只绕过普通确认，不能绕过参数有效性和现有硬安全规则。

## 16. MCPManager

职责：

- 保存 Server 配置；
- 创建 Transport；
- 创建和缓存 MCPClient；
- connect_all；
- list_tools；
- 构造 Wrapper；
- 动态注册；
- 汇总状态；
- close_all。

要求：

- 同一 Server 名只创建一个 Client；
- 并发初始化同一 Server 时只执行一次；
- 一个非 required Server 失败不影响其他 Server；
- `required: true` 失败阻止启动；
- 某 Server 注册中途失败时回滚它已注册的工具；
- 工具冲突不能静默覆盖；
- close_all 幂等；
- 一个 Client 关闭失败时继续关闭其他 Client；
- 关闭后动态工具从 ToolRegistry 注销。

运行状态建议：

```python
@dataclass(slots=True)
class MCPServerRuntime:
    config: MCPServerConfig
    client: MCPClient | None
    tool_names: list[str]
    state: MCPServerState
    error: str | None
```

## 17. App 集成

启动：

```text
load_settings
create_default_registry
load_mcp_config
create MCP runtime/manager
connect_all
register MCP tools
create Agent
show welcome
enter REPL
```

退出时在 `finally` 中执行：

```text
MCPManager.close_all()
```

必须覆盖：

- 正常退出；
- Ctrl+C；
- Ctrl+D；
- 初始化中断；
- Agent 异常。

建议增加命令：

```text
/mcp
/mcp list
/mcp tools
```

最低显示：

- Server 名；
- transport；
- 状态；
- 工具数量；
- 安全错误摘要。

禁止显示 env/header 值。

## 18. 异常体系

建议：

```text
MCPError
├── MCPConfigError
├── MCPTransportError
│   ├── MCPConnectionError
│   ├── MCPProcessExitedError
│   └── MCPHTTPError
├── MCPProtocolError
│   ├── JsonRpcProtocolError
│   └── MCPInitializeError
├── MCPRequestTimeoutError
├── MCPRemoteError
├── MCPToolError
└── MCPUnsupportedCapabilityError
```

异常必须带 Server 名，但不能包含 secret。

## 19. 测试策略

自动测试不得连接真实 Context7、互联网或真实 API。

新增建议：

```text
tests/test_jsonrpc.py
tests/test_mcp_config.py
tests/test_mcp_config_loader.py
tests/test_mcp_stdio_transport.py
tests/test_mcp_http_transport.py
tests/test_mcp_client.py
tests/test_mcp_runtime.py
tests/test_mcp_tool_wrapper.py
tests/test_mcp_manager.py
tests/test_mcp_permissions.py
tests/test_mcp_integration.py
```

### 19.1 Fake stdio Server

提供最小 Python Fake Server：

- 从 stdin 按行读取 JSON-RPC；
- 支持 initialize；
- 支持 tools/list；
- 支持 tools/call；
- 可模拟延迟、乱序、错误、非法 JSON 和提前退出；
- 可报告某个测试变量“存在/不存在”，不能回传真实 secret。

### 19.2 HTTP Mock

使用 `httpx.MockTransport` 测试：

- initialize；
- tools/list；
- tools/call；
- Session ID；
- 401/429/500；
- timeout；
- invalid JSON；
- oversized response；
- unsupported SSE；
- Authorization 脱敏。

### 19.3 端到端

1. 配置 fake stdio Server；
2. Manager 连接；
3. UI 汇总连接数；
4. 注册两个 MCP 工具；
5. Agent/模拟调用选择 MCP 工具；
6. Server 返回结果；
7. ToolResult 写回；
8. 应用退出；
9. 子进程和后台 loop 被回收。

## 20. 手动 Context7 验证

只有用户明确允许联网和执行 `npx` 时才做：

```yaml
mcp_servers:
  - name: context7
    transport: stdio
    command: npx
    args: ["-y", "@upstash/context7-mcp"]
```

预期：

- 启动显示连接成功；
- 工具注册；
- 模型调用 resolve-library-id 类工具；
- 模型调用 query-docs 类工具；
- Server 返回文档；
- 模型依据结果回答。

该手动验证不能成为自动测试依赖。

## 21. 文档要求

README 增加：

- MCP 简介；
- 三层配置；
- stdio 示例；
- Streamable HTTP 示例；
- 环境变量显式传递；
- 工具命名；
- 权限行为；
- 常见错误；
- 能力边界；
- “MCP Server 不是沙箱”的警告。

CHANGELOG 记录：

- JSON-RPC；
- 两种 Transport；
- MCP Client；
- 动态工具注册；
- 环境变量隔离；
- 当前不支持的能力。
