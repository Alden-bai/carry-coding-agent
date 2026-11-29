# carry coding agent:面向长程编程任务的上下文压缩与进度保留

## 安装与配置

准备 Python 3.11 或更高版本，以及支持 Chat Completions、流式响应和工具调用的模型 API。以下命令适用于 Linux 和 macOS。

```bash
git clone https://github.com/Alden-bai/carry-coding-agent.git
cd carry-coding-agent
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e . python-dotenv
cp .env.example .env
```

打开刚复制的 `.env`，填写服务商提供的 API 密钥和模型名。如果使用自定义服务地址，再填写 `LLM_BASE_URL`。把 `LLM_WORKSPACE_ROOT` 设为要处理的代码仓库的绝对路径，省略时会使用启动命令所在的目录。

```dotenv
LLM_API_KEY=替换为你的密钥
LLM_MODEL=替换为你的模型名
LLM_WORKSPACE_ROOT=/absolute/path/to/your/project
```

在已激活的虚拟环境中启动：

```bash
python -m llm_cli
```

## 执行编程任务

在交互终端里逐行输入下面的示例，每次提问后等待回答。用 `/plan` 先让 Agent 只读检查代码，用 `/do` 切换到允许编辑的模式，再告诉它要执行计划中的哪一步。运行 shell 命令时，按终端提示确认。

```text
/plan
找到项目中读取配置的入口，给出为缺失配置项添加错误提示的计划。
/do
按刚才的计划修改代码，运行相关测试，并告诉我验证结果。
```

## 在长任务中保留进度

在同一会话里继续输入后续要求。默认情况下，估算输入达到 32,000 tokens 时，Agent 会调用当前模型，把较早的记录整理成摘要，保留任务约束、已改文件、验证结果和待办步骤。下一轮会带上摘要、当前请求和本轮最近一批工具结果。输入 `/status` 可查看压缩阈值和已压缩次数。

要调整阈值，在 `.env` 中设置 `LLM_COMPACTION_THRESHOLD_TOKENS` 后重新启动。阈值应低于模型的上下文上限，为回答留出空间。会话进度保存在内存中；如果需要下次启动后接着做，可以在退出前输入：

```text
把当前目标、已修改的文件、测试结果和下一步写入工作区的 HANDOFF.md。
```

下次启动后输入 `读取 HANDOFF.md，核对当前代码后继续下一步。`

## 常用命令

| 命令 | 用法 |
| --- | --- |
| `/history` | 查看当前会话记录 |
| `/retry` | 请求中断或临时失败后重试 |
| `/clear` | 清空当前会话记录和进度摘要，开始新任务 |
| `/help` | 查看全部交互命令 |
| `/exit` | 退出程序 |
