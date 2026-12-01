# 混合汇总工作流

[English](README.md) | 中文

## 官方 Viewer 全景

下图是保留的官方 Viewer 初始声明 PN：normalize、原生 summarize 与 explain，共 10 节点／14 弧。它来自冻结源码候选；[graph.json](graph.json) 输入与当前示例逐字节相同，未声称当前版本重新编译或原运行完成态。

[![Hybrid 初始声明 PN：10 节点／14 弧，无运行状态](assets/hybrid-summary-initial-petri.png)](assets/hybrid-summary-initial-petri.png)

[图像与输入来源](assets/initial-petri-provenance.json) · [原完成态 Detailed flow](assets/hybrid-summary-flow.png)

[在线 Viewer 与读图说明](https://github.com/Deng-0119/RPNH/blob/main/docs/guides/viewer_ZH.md) · 点击全景打开原始大图。

从已安装 RPNH 获取完整的可修改依赖闭包：

```bash
rpnh examples export --example hybrid_summary --output /absolute/absent/my-hybrid
cd /absolute/absent/my-hybrid
python -m pip install -e ./examples/native_plugin
```

必须保留同级的 `examples/_support` 和 `examples/native_plugin`；只复制 hybrid_summary 不够。同样的运行命令也适用于源码根目录。可修改 `input.txt`、`graph.json` 或 editable 安装的插件 handler。脚本化 fixture 只理解随附任务协议；任意 prompt/graph 改动可能需同步修改 `examples/_support/scripted_model.py`，或明确授权真实 profile。脚本化运行仍需支持的本地进程/IPC 权限。

脚本默认读取随附的 `examples/native_plugin/plugins.json`；安装其他插件不会自动为此流程选中它。
若替换为兼容的原生 operation，使用同一份插件配置查询可用 operation 并运行自定义图。按[完整复制与编辑指南](https://github.com/Deng-0119/RPNH/blob/main/docs/guides/examples_ZH.md#修改包含完整依赖的混合案例副本)准备两份文件，再从导出目录或源码根目录运行。将两处绝对路径分别换成实际文件：

```bash
rpnh plugins --config /absolute/path/to/my-plugins.json list
DEMO_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/rpnh-hybrid.XXXXXX")"
python examples/hybrid_summary/run.py --run-dir "$DEMO_ROOT/run" \
  --graph /absolute/path/to/my-graph.json --plugins /absolute/path/to/my-plugins.json
```

将查询结果中的 `selector` 填入替换节点的 `execution.plugin`，并保持图和脚本化 fixture
要求的输入/输出约定。列出 operation 只核对所选插件目录（catalog），不代表流程已经执行；找不到 selector
时不会回退到随附插件。

这个三节点 DAG 会真正读取 `graph.json`，并通过 `AgentWorkflowGraph` 和
`run_agent_task` 执行：

```text
脚本化/模型整理 -> demo/summarize -> 脚本化/模型解释
```

上方链接的原 Detailed flow 来自已完成的确定性运行，展示原生 `demo/summarize` operation 前后的两个 Agent 节点及已登记交接；它与内嵌的初始声明 PN 分开记录。

安装 RPNH 和 `examples/native_plugin` 后运行确定性模式：

```bash
DEMO_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/rpnh-hybrid.XXXXXX")"
python examples/hybrid_summary/run.py --run-dir "$DEMO_ROOT/run"
rpnh net --run "$DEMO_ROOT/run" --show-resources
```

加入 `--input examples/hybrid_summary/variant-input.txt` 可运行总量 `39`、平均值 `13`
的变体。若使用已授权真实路线，则加入
`--execution /absolute/path/to/execution.json`；案例不硬编码 provider/model，也不降级。

预期证据以及脚本化模式与真实模型模式的区别见[案例指南](https://github.com/Deng-0119/RPNH/blob/main/docs/guides/examples_ZH.md)。
