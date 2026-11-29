# personalcode 的 MTAC-IFBench Lite 对照实验

固定使用 AgentProbe 提交 `e291570fe915b4efe4e35cb737faa0c1eef46b16`、MTAC-IFBench 提交 `10d037f4f738cfbaa2a14eb7f8f8736ae7fa7004` 的 `data/lite/questions.jsonl`。全部 20 题共 141 轮，含 1,853 项轮次约束和 288 项最终功能要求。两个实验组共享同一个项目代码快照，在各自的任务容器内调用项目的 Agent。旧版保留 40 条消息，新版使用 32,000 token 摘要阈值。

## 运行

在官方 AgentProbe checkout 安装其依赖并按官方说明准备 OpenSandbox 和 Claude Code 2.1.199 离线包。离线包放在该 checkout 的 `data/offline_package`。给测试 Agent 准备单独的只读运行包，其中 `python/bin/python3` 为可重定位的 Linux CPython 3.11 或以上版本，`vendor/` 包含该 Python 版本的项目依赖 httpx、PyYAML 和 rich。OpenSandbox 必须允许只读挂载这两个目录。项目根目录的 `.env` 提供 MiMo 的 OpenAI 协议地址、模型名和密钥。两种官方裁判均使用同一 MiMo 的 Anthropic 接口。原始输入和密钥文件不挂载到任务工作区。

从项目根目录使用 AgentProbe 的 Python 运行以下命令。当前服务器 rootless Docker 禁用了 CPU CFS 配额，需要附加 `--no-cfs`，两组均保留相同的内存与进程数限制。

```bash
"$AGENTPROBE/.venv/bin/python" scripts/mtac_ifbench/run.py \
  --agentprobe "$AGENTPROBE" --questions "$LITE_DATA/questions.jsonl" \
  --runtime "$MTAC_RUNTIME" --sandbox-config "$MTAC_SERVER_CONFIG" \
  --output "$MTAC_RESULTS" --stage pilot --no-cfs
```

要在首题运行期间同时启动其余 19 对，可使用 `--stage remaining --concurrency 32`，此阶段会给在途首题预留沙箱名额。首题通过后，同一命令使用 `--stage full --concurrency 32`，复用已评分的首题。推理、构建、约束裁判和浏览器裁判共享 32 个沙箱名额，每个会话仍按顺序处理各轮。每轮记录存放在各任务的 `infer/` 子目录，`compression.json` 保留按轮次排列的触发状态。原始评分保留在各组的 `result/` 子目录。只有各题的推理和评分均有效时，脚本才输出相应阶段的得分表和逐题 CSV。

五项指标调用固定版本的官方 `collect_metrics`。CSR 对应 IFCSR，C-ISR 对应 IFISR，BSR 对应 BSR，FSR 使用每题功能满足比例的平均值 average，F-ISR 对应 ISR。输出 JSON 同时保存框架原始字段，包括跨题合并功能检查的 CSR。两个组各跑一次，同一任务两次生成的随机差异也会反映在分差中。结果适用于这里选择的 MiMo 裁判配置。
