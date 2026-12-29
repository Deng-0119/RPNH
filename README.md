# RPNH 0.4.0 · ordinary agent Harness

RPNH is an agent Harness that coordinates tasks and tools through typed Petri nets. Its Registry connects selected inputs, task and execution identities, committed checkpoints, tool receipts and settled results. Use the built-in Basic terminal for ordinary work; other frontends are optional. RPNH does not replace your model provider, business system or identity management system.

RPNH 是基于类型化 Petri 网的 Agent Harness。Registry 将任务输入、任务与运行代次、检查点、工具回件及已结算结果关联起来。普通使用可从内置 Basic 终端开始，其他前端按需选择。RPNH 不替代模型供应商、业务系统或身份管理。

## Install · 安装

**[0.4.0 preview](https://github.com/Deng-0119/RPNH/releases/tag/v0.4.0)** · [npm package](https://www.npmjs.com/package/rpnh-bootstrap/v/0.4.0). Run this command to select 0.4.0 explicitly. The default npm `latest` channel remains at `0.1.0`.

**安装 0.4.0 预览版**，请在终端执行下方固定版本命令。npm 默认通道 `latest` 仍为 `0.1.0`。

```sh
npm exec --package=rpnh-bootstrap@0.4.0 -- rpnh
```

The target Basic installation scope is Linux x86_64 (including compatible WSL2), glibc 2.17+, persistent CPython 3.12 with venv, with Node.js 20+ and uv for the npm entry. This is the distribution's Basic target, not a blanket claim about all platforms or optional frontends. The standard Python distribution and corresponding npm tarball use the same version. For availability and exact validated installation scope, consult the public release record; do not infer an active installation from package presence. When using offline material, install the matching wheel and compatible dependencies in an isolated root. The historical public 0.3.0 installation remains separately available.

目标 Basic 安装环境为 Linux x86_64（含兼容 WSL2）、glibc 2.17+、支持 venv 的常驻 CPython 3.12；npm 入口还需 Node.js 20+、uv。标准 Python 分发与对应 npm tarball 使用同一版本。实际发行及验收范围以公开发行记录为准；已装包不等于当前托管根已激活。离线安装请使用匹配 wheel 和兼容依赖，选择独立根。历史公开0.3.0保持不变。

The npm entry asks before a new managed installation and can open setup. It does not overwrite an existing managed installation, automatically log in to a provider, or make a model request on its own. A pinned npm invocation is not proof that the active managed environment has upgraded. Confirm the actually loaded installation before work. Optional `stream-openai` dependencies are absent by default and selected explicitly alongside the original `mcp` and `skills` choices; installation alone does not select streaming, a model or new authority. A public nonempty extra still requires existing exact native qualification. See the [release list](https://github.com/Deng-0119/RPNH/releases) and [0.3.0 historical release](https://github.com/Deng-0119/RPNH/releases/tag/v0.3.0).

npm 新安装前会询问，可打开配置界面；不会覆盖现有托管安装、自动登录模型服务或主动发起模型请求。指定 npm 版本不等当前活跃托管环境已升级。开始前核实实际安装版本。默认无可选流式依赖；需要时在现 `mcp`、`skills` 之外明确选择 `stream-openai`，安装不代表自动启用流式路由或新权限，公开非空 extra 仍需原有确版实际资格。软件回退不是业务数据或远端操作的恢复。

## Start · 开始

```sh
rpnh config setup
rpnh doctor
rpnh --frontend basic
```

Choose your existing authorized provider/model and execution profile. Setup or doctor is not an API qualification. In Basic, enter a task in ordinary language; use `/help` for actual commands. `rpnh doctor --json` gives the current local configuration observation. Verify the installed Python distribution in the interpreter/environment you actually launch (not an unrelated shell). Credentials and local configuration are not example materials.

选择自己获准使用的供应商/模型与执行设置。配置或 doctor 不等 API 验收。在 Basic 中输入自然语言任务，`/help` 查看实际命令。用真正启动所用的环境核实 Python distribution；不要把密钥、本地配置放进普通示例资料。

| Work · 操作 | Entry · 入口 |
| --- | --- |
| Launch an ordinary worker with selected UTF-8 local files · 选定本地文本委派 | `/agent-files --root ABS_ROOT --file RELATIVE_TEXT -- PROMPT` |
| List/select tasks without stopping them · 列表和选定任务 | `/tasks`, `/switch ID`, `/switch main` |
| Check a task and its original result · 查现任务和原结果 | `/task ID status`, `/task ID audit`, `/task ID result` |
| Inspect prior request and select a new follow-up · 原请求回件与新续问 | `rpnh exec receipt --session-dir SESSION --request-id PRIOR`; `rpnh exec followup --session-dir SESSION --after-request-id PRIOR --request-id NEW --prompt TEXT` (or `-` for UTF-8 stdin) |
| Watch selected children in Basic · 观察选定子任务 | `/hooks watch MANIFEST ID1 ID2 [ID ...] [--idle]`, `/hooks poll`, `/hooks off` |
| Inspect selected recovery information · 只读恢复信息 | `/task ID recovery-info` |
| Owner-controlled stop and resume · 原 Owner 停止和续办 | `/task ID stop`, `/task ID resume`; use current checkpoints and explicit reopen only when needed |
| Observe an authorized native Run · 只读原运行 | `rpnh net --run RUN_DIR`; `--execution-report` selects metadata reporting, subject to authorized exact local source |
| Show explicitly selected self-owned session headers · 自有会话工作板 | `rpnh sessions workboard --root SESSION_A --root SESSION_B --json` |
| Preview a typed workflow / reusable selected text · 原工作流/可复用选定文本预览 | `rpnh workflow preview GRAPH`; explicit `--reuse-selection SELECTION` where lawful |
| Inspect installed frontends / examples · 前端与示例 | `rpnh frontend list`, `rpnh examples export --output DIR` |

Use `rpnh help viewer` for offline Viewer guidance. Optional frontends, tools and adapters retain their explicit compatibility and permission conditions. A selected header, registered result, process exit or tool response is not automatically business acceptance. A status read never substitutes for the actual original effect. An uncertain external effect should not be repeated simply because its receipt is missing. Checkpoint recovery does not undo remote writes.

Use followup only as the current lawful canonical Owner of the existing parent, after its exact latest committed technically complete original request is established, with a distinct new request ID and genuinely new work. An unknown effect or missing receipt is not a retry instruction. Basic group hooks are optional process-local metadata notices from expressly selected children of that Owner; attach with a relative project TOML manifest containing `settlement = "terminal-notice"`. No existing events are replayed, result bodies are not opened and notices do not establish business acceptance or automatic task completion. /hooks off detaches the observer, not the tasks.

新续问需同一现有父会话合法 Owner、确切最近已结算且技术完成原请求、不同新 ID 和真实新工作；未知不重发。Basic 组观察仅限该 Owner 明示选定子任务的局部元数据通知，项目相对 TOML 写 `settlement = "terminal-notice"`；不回放旧事件、不打开结果正文、不代表业务接件或自动完成，off 不停任务。

Reader, current Run, session directory and child TaskControl are distinct. Read only the exact source you are authorized to inspect. `--execution-report` uses an explicitly selected local `--run`; it does not provide remote reader authorization and does not read request or response bodies in its default metadata mode. `--include-usage` is separate and subject to the actual response-material authority; unavailable usage is unknown, not zero.

Reader、Run、主会话与子 TaskControl 不是同一对象。只能读取当前有权的确切来源；停止并非完成，历史回件并非当前权限，恢复检查点不撤销远端写入。失联时先查原回件，不能因为结果未知重发。执行报告默认仅选定本地 Run 的元数据，另行选择 usage 仍需原实际材料权限。

## Ordinary Harness capabilities · 常规 Harness 能力

The ordinary product includes Registry-governed workflows, selected schedules, native receipts, installation paths, managed binding preparation, explicit stream-openai selection, multi-product Registry discovery, shared-source retained receipts, selected local execution-report metadata, and managed capacity notifications. Optional features keep their declared selection and authority boundaries. The release notes identify the exact verified scope and any limitations; the presence of a feature is not a claim of production deployment, all frontends, physical parallelism, efficiency gains, or live-model outcomes.

常规产品包含Registry与双层PN、独立工作流、选定定时角色、原生回件、安装路径、受管绑定准备、明确stream-openai选择、多产物Registry发现、原来源已结算回件、选择的本地执行报告元数据与受管容量通知。可选功能维持原配置与授权范围。确切验收范围与限制以发行说明为准；功能存在不等于生产部署、全部前端、物理并行、提效或真实模型效果已经验证。

## Source lineage · 源码沿革

The source line following 0.3.0 adds ordinary task and session operations, selected recovery and execution reports, opt-in prompt/file/workflow reuse paths, improvements to checkpoint continuation and retained read context, mixed-tool effect ordering and selected local transport/diagnostics. See the release notes for the exact tested scope. These changes do not by themselves establish faster completion, lower token cost, improved model quality, production or multi-host reliability. Features may be separately opt-in; do not force an interruption or message merely to exercise them.

0.3.0 后继源码新增普通任务/会话操作、选定恢复与执行报告、可选提示/文件/工作流材料复用、检查点续办和已结算读取上下文、混合工具副作用排序及选定本地转接/诊断等。实际支持范围见发行说明；不能由此推断质量提高、成本/Token节省、整体提速、生产或远端多机效果。可选功能仅按真实任务需要使用。

## Historical case reports · 历史案例

| Case | English | 中文 |
| --- | --- | --- |
| Two-store support handoff · 两店客服交接 | [0.3.0 report](https://github.com/Deng-0119/RPNH/blob/v0.3.0/examples/enterprise-assistance-handoff/README.md) | [0.3.0报告](https://github.com/Deng-0119/RPNH/blob/v0.3.0/examples/enterprise-assistance-handoff/README_ZH.md) |
| Media contract handoff · 媒体合同跨班 | [0.3.0 report](https://github.com/Deng-0119/RPNH/blob/v0.3.0/examples/media-contract-handoff/README.md) | [0.3.0报告](https://github.com/Deng-0119/RPNH/blob/v0.3.0/examples/media-contract-handoff/README_ZH.md) |

These are historical non-production Basic 0.3.0 real-model reports. Their complete npm delivery chain was not independently verified; they do not validate a later distribution, establish customer outcomes or prove efficiency. The installed catalog retains six exportable examples. The two reports are readable online, not installed runnable enterprise applications. The ordinary core does not install the separate enterprise Agent management platform.

两篇为历史 Basic 0.3.0 非生产真实模型报告，完整npm链未单独核验，不证明后继分发、用户采用或提效。安装目录保留六个可导出示例；上述两篇只能在线阅读，不是装包即可运行的企业应用。企业Agent管理平台单独交付，不随普通core安装。

[RPNH license](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md) · [Viewer source locations and licenses](cpn/frontend/static/assets/manifest.json)
