# LLM Terminal Chat MCP 客户端验收清单

> 对应规格：`spec.md`  
> 对应任务：`tasks.md`  
> 任一“阻塞项”失败时，本章不得标记完成。

## A. 基础质量

- [x] **阻塞项** `python -m pytest tests/ -v` 全部通过。
- [x] **阻塞项** `python -m ruff check .` 通过。
- [x] **阻塞项** `python -m ruff format --check .` 通过。
- [ ] `git diff --check` 通过。
- [x] Python 3.11 环境可安装和启动。
- [x] 原有聊天、Agent、工具、权限和流式 UI 无回归。
- [x] 自动测试不依赖真实 Context7、互联网或真实 API Key。
- [x] 仓库中没有新增 secret、缓存或临时文件。

## B. JSON-RPC 2.0

- [x] **阻塞项** 请求消息正确编解码。
- [x] **阻塞项** 成功响应正确编解码。
- [x] **阻塞项** 错误响应正确编解码。
- [x] **阻塞项** 通知正确编解码。
- [x] 强制验证 `jsonrpc == "2.0"`。
- [x] 请求必须有 method 和 id。
- [x] 通知不能有 id。
- [x] 响应 result/error 互斥。
- [x] 布尔值不能作为请求 ID。
- [x] Unicode 正常。
- [x] NaN/Infinity 被拒绝。
- [x] 非法 JSON 返回稳定协议错误。
- [x] 协议错误不输出敏感原文。

## C. MCP 配置

- [x] **阻塞项** 用户级配置可加载。
- [x] **阻塞项** 项目级配置可加载。
- [x] **阻塞项** 本地级配置可加载。
- [x] **阻塞项** 优先级为“本地 > 项目 > 用户”。
- [x] 同名 Server 按字段合并。
- [x] 不同 Server 同时保留。
- [x] `enabled: false` 能禁用低层配置。
- [x] 同层重复 Server 名报错。
- [x] 空 Server 名报错。
- [x] 未知 transport 报错。
- [x] stdio 缺少 command 报错。
- [x] HTTP 缺少 URL 报错。
- [x] command/url 冲突报错。
- [x] timeout 非正数报错。
- [x] args 类型错误报错。
- [x] env/headers 类型错误报错。
- [x] 未知字段报错。
- [x] 配置文件缺失不阻止启动。
- [x] YAML 语法错误包含文件位置。
- [x] YAML 使用安全加载。
- [x] 配置错误和合并日志不输出 secret。

## D. 变量展开和脱敏

- [x] **阻塞项** `${NAME}` 只在显式 env/headers 中展开。
- [x] **阻塞项** 缺失变量使对应 Server 配置失败。
- [x] 错误只显示变量名。
- [x] Authorization 显示为 `[REDACTED]`。
- [x] api_key 显示为 `[REDACTED]`。
- [x] token 显示为 `[REDACTED]`。
- [x] password 显示为 `[REDACTED]`。
- [x] secret 显示为 `[REDACTED]`。
- [x] private_key 显示为 `[REDACTED]`。
- [x] dataclass repr 不包含 secret。
- [x] Debug 模式也不泄露 secret。

## E. Transport 抽象

- [x] connect/send/receive/close 接口明确。
- [x] Transport 不实现 MCP initialize。
- [x] Transport 不注册 Tool。
- [x] Transport 不做权限决策。
- [x] close 幂等。
- [x] 关闭后 send 失败。
- [x] 消息大小限制生效。
- [x] 异常分类稳定。

## F. stdio Transport

- [x] **阻塞项** 使用 `asyncio.create_subprocess_exec()`。
- [x] **阻塞项** 没有使用 `shell=True`。
- [x] **阻塞项** command 和 args 分离。
- [x] stdin 每条发送一行 JSON-RPC。
- [x] stdout 只解析协议消息。
- [x] stderr 独立读取。
- [x] stderr 不污染协议。
- [x] 空 stdout 行被安全忽略。
- [x] 非 JSON stdout 返回协议错误。
- [x] 超长消息被拒绝。
- [x] EOF 被识别。
- [x] 子进程提前退出返回明确错误。
- [x] 写入失败返回 TransportError。
- [x] 正常 close 等待进程退出。
- [x] 无响应时 terminate。
- [x] terminate 无效时 kill。
- [x] 子进程被回收。
- [x] 重复 close 安全。

## G. stdio 环境隔离

- [x] **阻塞项** 子进程默认看不到 `LLM_API_KEY`。
- [x] **阻塞项** 子进程默认看不到未声明测试 secret。
- [x] **阻塞项** 子进程能获得 PATH。
- [x] 平台最小必需变量正常。
- [x] 显式声明变量后子进程可见。
- [x] 未显式声明的普通父进程变量不可见。
- [x] 环境从空字典构造，而非复制完整 `os.environ`。
- [x] 环境值不进入启动日志。
- [x] Fake Server 不回传真实 secret。

## H. Streamable HTTP

- [x] **阻塞项** 能发送 JSON-RPC POST。
- [x] **阻塞项** 能解析 `application/json` 响应。
- [x] 使用现有 httpx。
- [x] 连接超时生效。
- [x] 请求超时生效。
- [x] 最大响应体生效。
- [x] Session ID 被保存和复用。
- [x] 401/403 分类正确。
- [x] 404 分类正确。
- [x] 429 分类正确。
- [x] 5xx 分类正确。
- [x] invalid JSON 分类正确。
- [x] 连接错误分类正确。
- [x] Authorization 不出现在异常中。
- [x] Authorization 不跨主机重定向。
- [x] 持续 SSE 返回 unsupported。
- [x] 不因不支持 SSE 无限等待。

## I. Client 初始化

- [x] **阻塞项** Client 能连接 Transport。
- [x] **阻塞项** 发送 initialize。
- [x] **阻塞项** 验证 initialize 响应。
- [x] **阻塞项** 保存 protocol version。
- [x] **阻塞项** 保存 serverInfo。
- [x] **阻塞项** 保存 capabilities。
- [x] **阻塞项** 发送 initialized notification。
- [x] 状态按 CREATED/CONNECTING/INITIALIZING/READY 变化。
- [x] 初始化失败进入 FAILED。
- [x] 非 READY 状态调用工具被拒绝。
- [x] close 后为 CLOSED。
- [x] 重复 close 安全。

## J. 请求响应异步匹配

- [x] **阻塞项** 每个请求 ID 唯一。
- [x] **阻塞项** 响应按 ID 完成对应 Future。
- [x] **阻塞项** 乱序响应不串包。
- [x] 两个并发请求均可完成。
- [x] 一个超时不影响另一个。
- [x] timeout 后 pending 被删除。
- [x] 未知 ID 不完成其他请求。
- [x] 重复响应不重复完成 Future。
- [x] Error response 转换为 MCPRemoteError。
- [x] 连接关闭时所有 pending 失败。
- [x] reader 异常传播给 pending。
- [x] 通知不会被当成响应。

## K. 工具发现

- [x] **阻塞项** `tools/list` 能获得工具。
- [x] **阻塞项** name、description、inputSchema 正确解析。
- [x] 支持 `nextCursor` 分页。
- [x] 分页持续到 cursor 为空。
- [x] 缺失 description 使用安全默认值。
- [x] inputSchema 非对象时报错。
- [x] 同 Server 重复工具名时报错。
- [x] 未知 annotations 被保留或安全忽略。
- [x] 工具定义不包含 Server secret。

## L. 工具调用

- [x] **阻塞项** `tools/call` 正确发送 name 和 arguments。
- [x] **阻塞项** text content 映射为 ToolResult。
- [x] structured content 可返回。
- [x] `isError=true` 映射为失败结果。
- [x] JSON-RPC error 映射为 MCPRemoteError。
- [x] 调用 timeout 生效。
- [x] 未支持 content 类型不让 Agent 崩溃。
- [x] 结果大小上限生效。
- [x] 截断有明确提示。
- [x] 结果不包含 headers/env。
- [x] 远端控制字符不破坏终端。

## M. 后台异步运行时

- [x] **阻塞项** 同步 Tool 可调用异步 Client。
- [x] **阻塞项** 没有在运行 loop 中调用 `asyncio.run()`。
- [x] 不为每次 Tool 调用创建新 loop。
- [x] 后台 loop 只启动一次。
- [x] 两个工具可并发提交。
- [x] coroutine 异常正确传播。
- [x] timeout 正确传播。
- [x] close 后拒绝新任务。
- [x] 退出后后台线程结束。
- [x] 没有 `event loop already running` 错误。

## N. MCPToolWrapper

- [x] **阻塞项** 注册名为 `mcp__server__tool`。
- [x] 非法字符被规范化。
- [x] 连续下划线折叠。
- [x] 规范化冲突时报错。
- [x] 原始 Server 名被保存。
- [x] 原始 Tool 名被保存。
- [x] description 包含来源。
- [x] inputSchema 成为内部 parameters。
- [x] execute 调用正确 Client。
- [x] 成功结果映射正确。
- [x] isError 映射正确。
- [x] timeout 映射正确。
- [x] metadata 标记 source=mcp。
- [x] Wrapper 不持有或显示 secret。

## O. MCPManager

- [x] **阻塞项** 同一 Server 只创建一个 Client。
- [x] **阻塞项** connect_all 完成 initialize 和 tools/list。
- [x] **阻塞项** 工具动态注册到 ToolRegistry。
- [x] enabled false 不连接。
- [x] 非 required Server 失败时应用继续。
- [x] required Server 失败时应用启动失败。
- [x] 一个 Server 失败不影响其他成功 Server。
- [x] 注册中途失败回滚该 Server 工具。
- [x] 工具冲突不静默覆盖。
- [x] Manager 汇总 Server 数和工具数。
- [x] close_all 关闭全部 Client。
- [x] 一个 close 失败不阻止其他 close。
- [x] close_all 幂等。
- [x] 关闭后 MCP 工具被注销。

## P. Agent 和 ToolRegistry 集成

- [x] **阻塞项** MCP 工具进入模型 tools payload。
- [x] **阻塞项** 模型 tool_call 能路由到 MCPToolWrapper。
- [x] **阻塞项** MCP 结果写回 Conversation。
- [x] MCP 和内置工具使用相同 Agent Loop。
- [x] MCP 使用相同 ToolStarted/ToolCompleted 事件。
- [x] MCP 调用失败不被误判成 LLM 网络错误。
- [x] MCP 工具不能覆盖内置工具。
- [x] 一个 MCP Server 不能覆盖另一个 Server 工具。
- [x] Agent 创建前完成 MCP 注册。

## Q. 权限系统

- [x] **阻塞项** MCP 工具不能绕过 PermissionChecker。
- [x] Default 模式默认 ASK。
- [x] Accept Edits 模式默认 ASK。
- [x] Plan 模式默认 DENY。
- [x] YOLO 模式普通 MCP 工具默认 ALLOW。
- [x] allow 规则能匹配 `mcp__server__*`。
- [x] deny 规则能匹配 MCP 工具。
- [x] ask 规则能匹配 MCP 工具。
- [x] 会话 allow 能按具体 MCP 工具生效。
- [x] Plan 拒绝后 Server 未收到请求。
- [x] HITL 显示 MCP Server 和远端工具。
- [x] HITL 参数预览脱敏。
- [x] 权限日志不显示 headers/env。

## R. App 生命周期和 UI

- [x] **阻塞项** App 启动时初始化 MCPManager。
- [x] **阻塞项** App 退出时调用 close_all。
- [x] 正常退出回收 Server。
- [x] Ctrl+C 回收 Server。
- [x] Ctrl+D 回收 Server。
- [x] 启动中断回收已启动 Server。
- [x] Agent 异常后回收 Server。
- [x] 无 MCP 配置时正常启动。
- [x] 启动显示连接 Server 数。
- [x] 启动显示注册工具数。
- [x] 部分失败显示安全 warning。
- [x] warning 不包含 secret。
- [x] `/mcp` 能查看状态。
- [x] `/mcp` 不显示 env/header 值。

## S. Fake Server 和自动测试

- [x] Fake stdio Server 不依赖网络。
- [x] Fake Server 支持 initialize。
- [x] Fake Server 支持 tools/list。
- [x] Fake Server 支持 tools/call。
- [x] Fake Server 支持延迟和乱序。
- [x] Fake Server 支持错误响应。
- [x] Fake Server 支持非法 JSON。
- [x] Fake Server 支持提前退出。
- [x] Fake Server 支持环境隔离验证。
- [x] HTTP 使用 MockTransport。
- [x] 自动测试不调用真实 Context7。
- [x] 自动测试不执行真实 npx 安装。

## T. 端到端验收

- [x] **阻塞项** 配置 Fake stdio Server 后启动成功。
- [x] **阻塞项** UI 显示一个 Server 已连接。
- [x] **阻塞项** UI 显示正确工具数量。
- [x] **阻塞项** MCP 工具进入模型 payload。
- [x] **阻塞项** MCP 工具被调用。
- [x] **阻塞项** Server 结果进入 Agent 回答。
- [x] **阻塞项** 退出后子进程和后台 loop 被回收。
- [x] 两个并发 MCP 调用不串包。
- [x] 一个调用超时不影响另一个。
- [x] 一个 Server 失败不影响另一个。
- [x] 权限拒绝时 Server 未收到调用。
- [x] HTTP Mock 端到端流程通过。

## U. 手动 Context7 验证

仅在用户明确允许联网和执行 npx 时验收：

- [ ] 配置 Context7 stdio Server。
- [ ] MewCode 显示连接成功。
- [ ] 显示 Context7 工具数。
- [ ] 模型调用 resolve-library-id 类工具。
- [ ] 模型调用 query-docs 类工具。
- [ ] MCP Server 返回文档结果。
- [ ] 模型根据结果回答。
- [ ] 退出后 Context7 子进程结束。

未执行时不得声称通过，但不阻止自动测试完成。

## V. 能力边界

- [x] 文档未宣称支持 Resources。
- [x] 文档未宣称支持 Prompts。
- [x] 文档未宣称支持 Sampling。
- [x] 文档未宣称支持 Elicitation。
- [x] 文档未宣称支持持续 SSE。
- [x] 文档未宣称 MCP Server 是沙箱。
- [x] 文档明确外部 Server 可能访问网络或产生副作用。
- [x] 文档明确只应配置可信 Server。

## W. 文档

- [x] README 包含 MCP 简介。
- [x] README 包含三层配置路径。
- [x] README 包含 stdio 示例。
- [x] README 包含 Streamable HTTP 示例。
- [x] README 包含 env 显式传递示例。
- [x] README 包含工具命名规则。
- [x] README 包含权限行为。
- [x] README 包含常见错误。
- [x] README 包含能力边界。
- [x] `.mewcode/config.example.yaml` 可被真实加载器解析。
- [x] 示例不包含真实 token。
- [x] CHANGELOG 与实际实现一致。

## 验收结论

- [x] 所有阻塞项通过。
- [x] 自动测试全部通过。
- [x] 代码和三份施工文档一致。
- [x] 未完成的手动 Context7 验证被明确标记。
- [x] 本章可以标记完成并进入上下文管理章节。
