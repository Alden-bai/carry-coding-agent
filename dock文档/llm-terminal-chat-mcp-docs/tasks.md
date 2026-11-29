# LLM Terminal Chat MCP 客户端任务分解

> 对应规格：`spec.md`  
> 目标版本：v0.5.0  
> 规则：只有代码、测试和验证全部完成后才能勾选。

## 0. 基线与准备

- [x] **T0.1 检查仓库状态**
  - `git status --short`
  - `git diff --stat`
  - 保留已有人工修改。
  - 不执行 reset、clean、commit、push。

- [x] **T0.2 运行基线**
  - `python -m pytest tests/ -q`
  - `python -m ruff check .`
  - `python -m ruff format --check .`
  - 记录原有失败和测试数量。

- [x] **T0.3 确认异步桥接方案**
  - 阅读 BaseTool、ToolBatchExecutor、Agent 和 App。
  - 默认采用 MCP 专用后台事件循环。
  - 禁止在运行中的 loop 调用 `asyncio.run()`。

- [x] **T0.4 确认 YAML 依赖**
  - 检查项目是否已有安全 YAML 解析。
  - 若没有，增加最小成熟依赖并更新 `pyproject.toml`。
  - 禁止自行实现不完整 YAML 解析器。

## 1. JSON-RPC 2.0

- [x] **T1.1 创建 `llm_cli/mcp/` 包**
- [x] **T1.2 实现请求、通知、成功响应、错误响应模型**
- [x] **T1.3 实现紧凑 UTF-8 JSON 编码**
- [x] **T1.4 实现严格解码和协议校验**
- [x] **T1.5 增加 `JsonRpcProtocolError`**
- [x] **T1.6 编写 `tests/test_jsonrpc.py`**
  - 四类消息往返；
  - Unicode；
  - 空 params；
  - 无效版本；
  - 缺少字段；
  - result/error 冲突；
  - 布尔 ID；
  - 非法 JSON；
  - NaN/Infinity。

## 2. MCP 模型和异常

- [x] **T2.1 实现 `llm_cli/mcp/errors.py`**
  - 配置错误；
  - Transport 错误；
  - 连接错误；
  - 进程退出；
  - HTTP 错误；
  - 协议错误；
  - 初始化错误；
  - 请求超时；
  - 远端错误；
  - 工具错误；
  - 不支持能力。

- [x] **T2.2 实现 `llm_cli/mcp/models.py`**
  - Server/Client 信息；
  - 能力；
  - 工具定义；
  - Content；
  - 工具调用结果；
  - Server 状态。

- [x] **T2.3 测试不可变性和安全 repr**
  - 敏感值不能进入 repr 或错误字符串。

## 3. MCP 配置

- [x] **T3.1 实现 `MCPServerConfig`**
  - name；
  - transport；
  - enabled/required；
  - command/args；
  - url；
  - env/headers；
  - startup/request timeout；
  - 配置来源。

- [x] **T3.2 实现字段校验**
  - Server 名；
  - transport；
  - command/url 必填和互斥；
  - timeout；
  - args；
  - env/headers；
  - URL scheme；
  - 未知字段。

- [x] **T3.3 实现变量展开**
  - 只展开显式 `${NAME}`；
  - 缺失变量报错；
  - 错误不输出变量值；
  - 敏感字段脱敏。

- [x] **T3.4 实现三层 YAML 加载**
  - 用户级；
  - 项目级；
  - 本地级；
  - 本地 > 项目 > 用户。

- [x] **T3.5 实现按 Server 名合并**
  - 高层覆盖；
  - enabled false；
  - 不同名称保留；
  - 重复名报错；
  - 不输出 secret。

- [x] **T3.6 编写配置测试**
  - 正常；
  - 缺失文件；
  - YAML 错误；
  - 未知字段；
  - 三层覆盖；
  - env 展开；
  - 缺失 env；
  - header 脱敏；
  - 重复 Server。

## 4. Transport 抽象

- [x] **T4.1 定义 `MCPTransport`**
  - connect；
  - send；
  - receive；
  - close；
  - is_connected。

- [x] **T4.2 定义通用限制**
  - 消息大小；
  - 响应体大小；
  - 状态；
  - 幂等关闭；
  - 异常映射。

- [x] **T4.3 创建 FakeTransport 供 Client 单测使用**

## 5. stdio Transport

- [x] **T5.1 实现隔离环境构造**
  - 从空环境开始；
  - 传 PATH；
  - 传平台最小变量；
  - 传配置显式 env；
  - 不继承完整环境。

- [x] **T5.2 实现子进程启动**
  - `asyncio.create_subprocess_exec()`；
  - 禁止 shell=True；
  - command/args 分离；
  - stdin/stdout/stderr 管道。

- [x] **T5.3 实现 JSON-RPC 发送**
  - 单行；
  - drain；
  - 关闭后报错。

- [x] **T5.4 实现 stdout 接收**
  - 按行；
  - 空行；
  - 大小限制；
  - 非 JSON；
  - EOF；
  - 进程退出。

- [x] **T5.5 实现 stderr 读取**
  - 独立 task；
  - 长度限制；
  - 控制字符处理；
  - 敏感值脱敏。

- [x] **T5.6 实现关闭**
  - stdin close；
  - grace period；
  - terminate；
  - kill；
  - 回收；
  - 幂等。

- [x] **T5.7 创建 Fake stdio MCP Server**
  - initialize；
  - tools/list；
  - tools/call；
  - 延迟；
  - 乱序；
  - 错误；
  - 非法 JSON；
  - 提前退出；
  - 环境变量可见性测试。

- [x] **T5.8 编写 stdio 测试**
  - 正常收发；
  - stderr 不污染协议；
  - EOF/退出；
  - 非法 JSON；
  - 超长消息；
  - 重复关闭；
  - 未声明 secret 不可见；
  - 显式 env 可见；
  - 无 Shell 拼接。

## 6. Streamable HTTP Transport

- [x] **T6.1 使用 httpx 实现 JSON-RPC POST**
- [x] **T6.2 实现 Session ID 保存和复用**
- [x] **T6.3 实现 timeout 和响应体上限**
- [x] **T6.4 实现 401/403/404/429/5xx 错误映射**
- [x] **T6.5 实现 invalid JSON 和连接错误映射**
- [x] **T6.6 对持续 SSE 返回 unsupported**
- [x] **T6.7 实现 Header 脱敏和安全重定向**
- [x] **T6.8 使用 `httpx.MockTransport` 编写测试**

## 7. MCP Client

- [x] **T7.1 实现 Client 状态机**
  - CREATED；
  - CONNECTING；
  - INITIALIZING；
  - READY；
  - CLOSING；
  - CLOSED；
  - FAILED。

- [x] **T7.2 实现请求 ID 和 pending Future**
- [x] **T7.3 实现 reader loop**
  - 响应匹配；
  - 乱序；
  - 未知 ID；
  - 重复 ID；
  - 通知分流；
  - 关闭失败 pending。

- [x] **T7.4 实现 initialize**
  - initialize request；
  - 保存协议版本；
  - serverInfo；
  - capabilities；
  - initialized notification。

- [x] **T7.5 实现 tools/list**
  - 工具校验；
  - cursor 分页；
  - 重复工具；
  - inputSchema。

- [x] **T7.6 实现 tools/call**
  - arguments；
  - text content；
  - structured content；
  - isError；
  - remote error；
  - timeout；
  - 结果上限。

- [x] **T7.7 实现幂等 close**
- [x] **T7.8 编写 Client 单元测试**
  - 初始化成功/失败；
  - 初始化前调用拒绝；
  - 分页；
  - 并发乱序；
  - 单请求超时；
  - unknown ID；
  - notification；
  - remote error；
  - close pending。

## 8. 后台异步运行时

- [x] **T8.1 实现 `llm_cli/mcp/runtime.py`**
  - 独立线程；
  - 单一 asyncio loop；
  - 启动就绪同步；
  - submit coroutine；
  - 安全关闭。

- [x] **T8.2 禁止嵌套 `asyncio.run()`**
- [x] **T8.3 测试并发提交、异常、timeout 和关闭**
- [x] **T8.4 检查没有线程和 event loop 泄漏**

## 9. MCPToolWrapper

- [x] **T9.1 实现工具名规范化**
  - `mcp__server__tool`；
  - 非法字符；
  - 下划线折叠；
  - 冲突检测。

- [x] **T9.2 包装 description 和 inputSchema**
- [x] **T9.3 保存 source/server/remote tool 元数据**
- [x] **T9.4 实现同步 execute 到异步 Client**
- [x] **T9.5 映射成功、isError、timeout 和协议错误**
- [x] **T9.6 实现结果大小限制和安全错误**
- [x] **T9.7 编写 Wrapper 测试**

## 10. MCPManager

- [x] **T10.1 实现 Manager 和 Server runtime**
- [x] **T10.2 实现 connect_all**
  - enabled 过滤；
  - Transport；
  - Client initialize；
  - list_tools；
  - wrapper；
  - ToolRegistry register。

- [x] **T10.3 实现连接缓存和并发初始化互斥**
- [x] **T10.4 实现 required/optional 失败语义**
- [x] **T10.5 实现注册失败回滚**
- [x] **T10.6 实现工具冲突拒绝**
- [x] **T10.7 实现幂等 close_all 和注销**
- [x] **T10.8 编写 Manager 测试**
  - 多 Server；
  - 部分失败；
  - required；
  - enabled false；
  - 连接缓存；
  - 工具冲突；
  - 回滚；
  - close_all。

## 11. 权限系统集成

- [x] **T11.1 设置 MCP 工具默认决策**
  - Default -> ASK；
  - Accept Edits -> ASK；
  - Plan -> DENY；
  - YOLO -> ALLOW。

- [x] **T11.2 支持规则匹配 `mcp__server__*`**
- [x] **T11.3 HITL 显示 Source/Server/Remote tool**
- [x] **T11.4 参数预览使用现有脱敏**
- [x] **T11.5 Plan 拒绝时不发送远端请求**
- [x] **T11.6 编写四模式和规则测试**

## 12. App、Registry 和 UI 集成

- [x] **T12.1 完善 ToolRegistry 动态注册/注销**
- [x] **T12.2 App 启动时加载配置和连接 MCP**
- [x] **T12.3 Agent 创建前完成 MCP 工具注册**
- [x] **T12.4 `finally` 中关闭 Manager**
- [x] **T12.5 覆盖 Ctrl+C、Ctrl+D、启动中断和异常**
- [x] **T12.6 欢迎 UI 显示 Server/Tool 数**
- [x] **T12.7 增加 `/mcp` 状态命令**
- [x] **T12.8 编写 App 集成测试**

## 13. 安全专项

- [x] **T13.1 未声明 `LLM_API_KEY` 对子进程不可见**
- [x] **T13.2 未声明测试 secret 对子进程不可见**
- [x] **T13.3 显式 env 可见但日志仍脱敏**
- [x] **T13.4 HTTP Authorization 不泄露**
- [x] **T13.5 Authorization 不跨主机重定向**
- [x] **T13.6 stderr 和工具文本控制字符安全**
- [x] **T13.7 超长结果和日志被限制**
- [x] **T13.8 Server 无响应时进程最终被回收**

## 14. 文档和示例

- [x] **T14.1 更新 README**
  - MCP 简介；
  - 三层配置；
  - stdio；
  - HTTP；
  - env；
  - 工具命名；
  - 权限；
  - 常见错误；
  - 非目标；
  - 安全警告。

- [x] **T14.2 更新 `.env.example`**
  - 仅添加非敏感配置提示。

- [x] **T14.3 新增 `.mewcode/config.example.yaml`**
  - Context7 风格 stdio；
  - disabled HTTP；
  - env 引用；
  - 无真实凭据。

- [x] **T14.4 更新 CHANGELOG**
- [x] **T14.5 同步更新 spec/tasks/checklist**

## 15. 回归和验收

- [x] **T15.1 运行全部 MCP 针对性测试**
- [x] **T15.2 运行 `python -m pytest tests/ -v`**
- [x] **T15.3 运行 Ruff check 和 format check**
- [ ] **T15.4 运行 `git diff --check`**
- [x] **T15.5 检查无缓存、secret、临时文件**
- [ ] **T15.6 手动 Context7 验证**
  - 仅在用户明确允许联网和执行 npx 时；
  - 不作为自动测试依赖。

## 16. 建议提交顺序

- [ ] `feat: add json-rpc message models`
- [ ] `feat: add mcp configuration loader`
- [ ] `feat: add mcp transport abstraction`
- [ ] `feat: add stdio mcp transport`
- [ ] `feat: add streamable http transport`
- [ ] `feat: add mcp client lifecycle`
- [ ] `feat: adapt mcp tools to tool registry`
- [ ] `feat: add mcp manager`
- [ ] `feat: integrate mcp permissions`
- [ ] `feat: initialize mcp servers in app`
- [ ] `test: cover mcp end to end`
- [ ] `docs: document mcp configuration`
