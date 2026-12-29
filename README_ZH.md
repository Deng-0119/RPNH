# RPNH Harness 0.4.0 预览版

[GitHub 预发布版](https://github.com/Deng-0119/RPNH/releases/tag/v0.4.0) · [npm 0.4.0](https://www.npmjs.com/package/rpnh-bootstrap/v/0.4.0) · [安装环境与产品说明](README.md) · [真实 PYMIG-314 示例](examples/pymig_314/README_ZH.md) · [变更记录](CHANGELOG_ZH.md)

npm 的 `preview` 通道已指向 `0.4.0`，默认通道 `latest` 仍为 `0.1.0`。在 Linux x86_64 或兼容的 WSL2 上准备 glibc 2.17+、Node.js 20+、npm、uv 和带 venv 的常驻 CPython 3.12，再执行固定版本命令。

```sh
npm exec --package=rpnh-bootstrap@0.4.0 -- rpnh
```

按终端提示确认安装。下载启动包后，请核对实际激活的受管版本。已有安装不会自动切换到 0.4.0。

## 历史安装说明

以下保留 v0.2.0 的 GitHub 安装方法和 v0.1.0 的 npm 入口。

> [RPNH v0.2.0](https://github.com/Deng-0119/RPNH/releases/tag/v0.2.0) 通过 GitHub wheel 提供。当时的 npm 安装入口为 v0.1.0。

[English](README.md) | 中文

RPNH 是不绑定特定模型服务商的 Agent 执行框架，用于**构建、运行和复用由语言模型与原生工具组成的工作流**。

类型化的 **PetriNet** 将任务依赖与资源要求转化为执行规则：步骤只有在声明的
前提满足后才可能执行，完成结算的输出再供后续工作使用。持久化的 **Registry**
连接工作流定义、资源版本、执行记录与检查点。

[第一次运行](docs/guides/getting-started_ZH.md) ·
[技术报告](docs/technical-report_ZH.md) · [案例](examples/README_ZH.md) ·
[文档导航](docs/index_ZH.md) ·
[仓库目录图](docs/guides/repository-layout_ZH.md)

## 快速开始：通过 GitHub 安装 v0.2.0

**v0.2.0 wheel。** [GitHub 下载](https://github.com/Deng-0119/RPNH/releases/download/v0.2.0/rpnh_harness-0.2.0-py3-none-any.whl)。这份 wheel 已在 WSL2 Linux x86-64、CPython 3.12.14 上验证干净安装。请使用新环境，不覆盖旧安装。下载到当前目录，将 `WHEELHOUSE` 设为本地离线依赖目录：

```sh
uv venv --offline --python python3.12 .venv-rpnh-020
uv pip install --offline --no-index --find-links "$WHEELHOUSE" --python .venv-rpnh-020/bin/python \
  "./rpnh_harness-0.2.0-py3-none-any.whl[mcp,skills]"
uv pip check --python .venv-rpnh-020/bin/python
.venv-rpnh-020/bin/python -c 'from importlib.metadata import version; print(version("rpnh-harness"))'
```

预期显示 `0.2.0`。可选 `[mcp,skills]` 只安装依赖，不选择插件或授权。本版通过 GitHub wheel 获取；[`rpnh-bootstrap@0.1.0`](https://www.npmjs.com/package/rpnh-bootstrap/v/0.1.0) 是独立旧版 npm 安装入口，不会安装 v0.2.0。

## 旧版 npm 安装入口：v0.1.0

已验证的首次安装范围是 **WSL2 Linux x86_64／Basic**。请准备 **Node.js 20+（含 npm）**、[uv](https://docs.astral.sh/uv/getting-started/installation/) 和**持久 CPython 3.12.13（含 `venv`）**，让 `python3` 指向该解释器。先在**将运行 npm 的同一个 WSL 终端**执行 `command -v uv`。如果 uv 已安装却找不到，将其安装目录加入该终端的 `PATH`，或打开新终端后重新检查，再开始安装。

```bash
npm exec --package=rpnh-bootstrap@0.1.0 -- rpnh
```

在终端中运行，按提示确认 npm 首次下载，再输入 `UPDATE` 安装并激活 Basic。随后自动进入原有 `rpnh init`，填写自己的 provider 和精确模型配置，再选择 `basic`。初始化只保存配置，不登录或调用模型。后续命令使用激活后打印的受管 `rpnh` 启动器路径。

上方固定版本命令已在匿名环境的新安装根通过首次安装、Basic 激活、初始化和版本读回。npm [通道](https://registry.npmjs.org/-/package/rpnh-bootstrap/dist-tags)为 `latest=0.1.0`、`next=0.1.0-rc.9`。不带版本的命令只核验了版本解析和已安装代状态，没有另做一次冷装。验收不涵盖升级、回滚、macOS、原生 Windows 或 DSH 等可选前端。

[发行说明与安装范围](https://github.com/Deng-0119/RPNH/releases/tag/v0.1.0).

## 可以做什么

- **组合 Agent、工具与工作流模块。** 直接定义受支持的工作流，或使用内置 Designer；
  通过类型化依赖、并行分支和全输入汇合连接已注册操作，再通过显式接口组合可复用模块。
- **通过版本化资源协调独立任务。** 任务拥有自己的 Registry 和结果，Agent 显式获得
  每次交接所需材料与资源版本的访问权限。
- **审阅和合并工作流定义。** 提出并比较受支持的定义修订、解决冲突，再将选定版本
  显式采用到运行中。
- **打包并复用工作方法。** 分享受支持的定义、输入与环境要求，让另一个项目使用自己的
  Registry、本地配置和授权完成准备与独立运行。

[技术报告](docs/technical-report_ZH.md)进一步说明组合方式、各类定义的合并契约，
以及修订如何进入实际执行。

**检查与续接真实运行。** [只读 Viewer](docs/guides/viewer_ZH.md)展示结构、已记录输入、
输出与工作区版本。[续接 owner 主动停止的工作](docs/guides/checkpoint-recovery_ZH.md)
从最新已提交检查点继续，也可显式重开当前 net lineage 中的检查点。
先前历史会保留；重开不会撤销外部效果。

## 备选：从源码安装

需要 **Linux/WSL2、Python 3.11+（含 venv）、Git、curl 和 Bash**。
先[查看安装脚本](scripts/install.sh)，然后执行一条命令：

```bash
bash -c 'set -e; installer=$(mktemp); curl -fsSL https://raw.githubusercontent.com/Deng-0119/RPNH/main/scripts/install.sh -o "$installer"; bash "$installer"; rm -- "$installer"'
```

安装当前公开源码及演示插件到 `~/.local/share/rpnh/{source,venv}`。
目标目录已存在时拒绝安装；不用 sudo，不改系统 Python 或 shell 启动文件。
需要联网，不调用模型。[自定义目录、固定提交与手动安装](docs/guides/installation_ZH.md)。

## 使用案例：两数相加并查看运行

完成上述源码安装后，执行这个零模型案例；需要本地子进程与 Unix socket 权限：

```bash
cd "$HOME/.local/share/rpnh/source"
. ../venv/bin/activate
RUN_DIR="$(mktemp -d)/add-run"
rpnh plugins --config examples/native_plugin/plugins.json run demo/add \
  --input examples/native_plugin/input.json --run-dir "$RUN_DIR"
rpnh net --run "$RUN_DIR" --view --no-open
```

输入为 `2 + 3`，预期输出包含 `output.value: 5` 和终态证据引用。
最后一条命令打印本地只读 Viewer 地址；保留运行目录即可再次查看。

![PetriNet Viewer 中已记录的原生加法运行](examples/native_plugin/assets/native-plugin-petrinet.png)

这是已有的原生工具完成运行截图，不是模型运行，也不是对本次版本的新测试。
[案例说明](examples/native_plugin/README_ZH.md) · [更多工作流](examples/workflow_patterns/README_ZH.md)。

如需对话，先按[模型指南](docs/guides/models_ZH.md)配置自己的 provider 和精确模型，
再运行 `rpnh --frontend basic`；系统不预选 provider。

## 看一个完整项目

| 项目 | 已记录结果 | 如何复现 |
|---|---|---|
| Terminal-Bench 2 多源数据合并 | 源项目与独立接收项目各通过 3/3 条原 Python 断言，只调整了输出路径。见 [2026-11-24 的 RC9 回执](examples/project_collaboration/verification/rc9-wsl2/result.json)。 | [在 WSL2 上运行 RC9 案例](examples/project_collaboration/README_ZH.md#在-wsl2-上运行-rc9-数据合并案例)。npm 安装 Basic；业务另用同一公开发行 wheel、pandas、PyArrow 和获准的模型配置。未运行上游 `test.sh`。 |
| 十操作电费结算 | Owner 采用两次前后相接的贡献后，[原生历史运行](examples/user_collaboration/native_billing/README_ZH.md#历史结果与源码身份)得到 **2.000 kWh／人民币 1.70 元**。业务输入是合成数据。 | [运行电费案例并打开 Viewer](examples/user_collaboration/native_billing/README_ZH.md#运行与查看)。用兼容的源码 checkout 和新工作目录，无模型或 provider 调用；历史记录不代表 RC9 已验。 |

[![RC9 数据合并：源项目业务 PetriNet](examples/project_collaboration/verification/rc9-wsl2/source/business-pn.png)](examples/project_collaboration/verification/rc9-wsl2/source/business-pn.png)

上图是 RC9 实测的源项目。可在[案例页](examples/project_collaboration/README_ZH.md#在-wsl2-上运行-rc9-数据合并案例)核对独立接收项目的图和两端回执。
更小的模型与程序协作案例见[混合汇总](examples/hybrid_summary/README_ZH.md)，
多个独立角色围绕共享资源 Source 的流程见[多用户发布交接](examples/multiuser_release_handoff/README_ZH.md)。

## 兼容与发布边界

WSL2 x86_64／Basic 安装范围见 [v0.1.0 发行说明](https://github.com/Deng-0119/RPNH/releases/tag/v0.1.0)。10 月 30 日发布的
[v0.1.0rc3 wheel 与 DSH 插件](https://github.com/Deng-0119/RPNH/releases/tag/v0.1.0rc3)
**不包含** 11 月 1 日的源码修复；详见[源码与发布包边界](docs/guides/compatibility_ZH.md)。

- **Codex：**默认 0.163.0；0.166.0 和 0.171.0 是需要显式选择的候选版本。
  0.171.0 已通过 WSL2 真实 `batch-summary-v1` 任务及同根非空重开；
  见[精确模型与验收范围](docs/guides/compatibility_ZH.md)。
- **OpenCode：**默认 1.19.4；2.2.5 仅为显式启用的 REST／认证／非持久化事件子集，不是完整原生前端。
  既有 2.2.6 opt-in 支持绑定单一普通文本会话，不授予原生工具执行能力或完整客户端认证。
- **DSH Web 前端：**默认 0.2.2-alpha.2 官方 Web UI，绑定一个 RPNH MainSession；
  0.2.2-rc.1 是既有 opt-in；0.2.2-rc.5 候选已通过限定 WSL2 零模型检查，
  另行授权的新输入集真实任务及同根只读重开已通过；此前被驱动关闭、结果未知的首次提交单独保留。
  见 [Web 指南](docs/guides/dsh_ZH.md)。
- **Stock DSH operator 插件：**与 DSH 0.2.2-alpha.2 手动配对，查看既有 RPNH 任务并
  可选启用控制；不代表通过托管升级验收。见 [operator 指南](integrations/dsh/operator/README_ZH.md)。

这些集成只覆盖限定的兼容范围，不代表支持任意版本。

## 显式配置受控工具调度

[受控工具指南](docs/controlled-managed-tools.zh.md)说明如何按选定策略与效果／冲突约束，
为显式绑定的 managed 操作启用并行执行。混合 builtin/managed 的工具轮次仍按顺序执行。
共享容量仅限同一个 run，不是跨 run 锁；选用策略不会增加业务权限。

## 更多资料

[文档](docs/index_ZH.md) · [案例](examples/README_ZH.md) ·
[Registry 资料与控件图解](docs/guides/viewer-materials_ZH.md) ·
[技术报告](docs/technical-report_ZH.md) ·
[架构](docs/architecture/design_ZH.md) · [参与贡献](CONTRIBUTING_ZH.md)

## 许可证

[MIT](LICENSE)。第三方组件保留各自许可证，见[第三方声明](THIRD_PARTY_NOTICES.md)。
