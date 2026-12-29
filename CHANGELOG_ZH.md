---
name: rpnh-changelog
description: "记录 RPNH 发布中的用户可见变更。"
metadata:
  document-kind: project-record
  audience: user-and-developer
  language: zh-CN
  counterpart: CHANGELOG.md
  revision: "2026-11-02.1"
  status: maintained
---

## v0.4.0 — 常规 Harness 源码（2026-12-29）

- 新增常规任务/会话操作、选定执行报告、可选提示/文件/工作流复用、检查点续办、已结算读取上下文、混合工具副作用排序及选定转接/诊断改进。可选能力仍遵守已有选择与权限边界。
- [PYMIG-314 真实示例](examples/pymig_314/README_ZH.md)保留冻结同版0.4.0的原任务、来源清单及真实首件：一个实际本地 Worker 经订阅桥完成4次记录的 CLI 往返、真实 Registry 结算和独立有权 Reader 读取。独立业务评分11/12，漏一项历史CPython预警，不声称全面提效或所有功能已验证。
- 源码同步与分发发布分开，以[发行列表](https://github.com/Deng-0119/RPNH/releases)及 [npm 版本](https://www.npmjs.com/package/rpnh-bootstrap?activeTab=versions)确认实际可取。若需复现标准分发源码，应使用确版发行 sdist；仓库保留历史案例及文档，不一定都在标准 sdist 内。企业平台候选及后续私有开发版不属本版。

## v0.2.0

- **Basic：自配独立 Agent 与 Skill。** 用 `/agent-profile FILE -- PROMPT` 选择单 Worker 角色，可显式选用一个带 `SKILL.md` 的本地目录。角色只能缩小 HOST 已批准的工具范围，配置或 Skill 不授予权限，也不切换模型提供方。用 `/task ID audit` 查所选任务的终态与结果引用，不打开正文，也不代表业务验收。
- **MCP 与插件查验。** 可在 `rpnh plugins … list` 或 `check` 显式选择本地 MCP 工具。列表只证明声明，不证明可调用或已调用。`rpnh plugins inspect --wheel FILE` 只读取本地 wheel 的静态元数据，不安装或加载；普通 `inspect` 不接受 MCP 选择。
- **可选 Hook 与有限定时。** Basic 可显式为一个任务附加终态结算观察器，并轮询、等待或解除。空闲自动提示需要可选终端依赖；不重放旧结算，也不提供持久通知服务。定时每次最多处理一个符合条件的 UTC 时段，定时角色不带受管工具；显式选择的时段按自己的宽限期判断，不自动改跑相邻时段。
- **Viewer 与 Checker。** 可显式跟随实时贡献；从历史返回时，收到有效实时响应前仍保留固定画面。贡献读取被拒后停止跟随、清除贡献证据。原 Owner 内容契约可对确切拟议结果作只读 Checker 预览；它不提交、不结算，也不是公开 Checker 命令。
- **安装计划。** 人读输出明确：本地候选不能原地替换已发布安装，也不能在同一根目录跨版本更换，应另用新的根目录；兼容的同版候选重配置另计。JSON、退出码和安装规则不变。
- **分组物料清单示例。** 新增可导出的 `large_team_grouped_bom_mini`，14 个文件包含虚构输入、确定性本地适配器、中英运行/续接说明、独立重算与原 Registry 读回。旧 WSL2 实验在四个预发行构建之间续接完成 20 个独立任务，另有 4 个未初始化启动不计入。最终 v0.2.0 wheel 已核对目录和示例闭包；未用同一最终包全新冷启 20 项，不代表父 PN 汇合、生产或五秒性能。

**验收范围。** 最终 `rpnh_harness-0.2.0-py3-none-any.whl` 在 WSL2 Linux x86-64、CPython 3.12.14 上通过全新离线安装与依赖检查。一次普通 Basic 任务中，同一 Worker 读取显式选择的 Skill、实际调用本地 stdio MCP，并产生唯一 Registry 终态和确切结果；`audit` 与 `result` 的引用一致。任务使用确定性本地测试适配器，外部模型调用为 0。最终 wheel 未验证 Hook、Schedule、Viewer 浏览器、原生 Windows/macOS、其他平台、真实外部模型或生产规模性能。

## v0.2.0.dev11+large.team.4（私有示例候选，未发布）

- **安装示例：** 新增 `large_team_grouped_bom_mini`，包含虚构物料输入、确定性本地进程适配器、双语运行/恢复说明、独立业务重算与原 Registry 读回。保留运行跨四个候选版本、三次首错后完成 20 个独立子任务；另保留四个未初始化启动，不计成功量。最终合并属于审核子任务，不代表父 PN join。最终版本全新二十任务冷启动、Browser 和五秒 HTTP 性能未验。

## v0.2.0.dev11（私有候选，未发布）

- **安装计划：** 人读提示说明，本地候选不能原地替换公开发行安装，也不能在同一安装目录跨版本更换。同版本重配置须使用兼容的现有本地候选。JSON、退出码和安装规则不变。
- **Viewer：** 从历史返回实时或跟随贡献更新时，不再把失败响应或旧数据标为实时。只有收到有效实时响应才离开固定位置；访问被拒后停止跟随并清除贡献证据。已用 Chromium、保留数据及注入故障验证，不代表真实多人在线验收。

## v0.2.0.dev10（私有候选，未发布）

- **Basic：** `/task ID audit` 查看当前会话任务的终态凭据与结果版本引用，不读取结果正文、不增加权限，也不代表业务审核。原有 `status` 与 `result` 行为不变。

## v0.2.0.dev9（私有候选，未发布）

- **修复：** 显式指定的 UTC 定时时段按自己的宽限期判断，即使相邻时段也已到期；真正过期的时段照常跳过，不会改跑另一个时段。

## v0.1.1（2026-12-06）

- **加快工作流准入：** 在同一次准入调用内复用工作流图视图和预检准备结果，减少重复工作，不改变校验和拒绝行为。
- **实测范围：** 在同一台机器上，使用公开的 [WfCommons Montage 工作流拓扑](https://github.com/wfcommons/WfInstances/tree/main/pegasus/montage) 测量一次根工作流准入。先跑基线时，候选版比对应的 v0.1.0 基线耗时少 **18.4%**；先跑候选版时，耗时少 **11.4%**。这里仅测准入，不代表完整工作流、API 或模型提速。

## v0.1.0（2026-12-01）

- **修复：** Viewer 从固定检查点或保留帧返回实时后，可以继续加载更早记录；无更早页时按钮隐藏。在 WSL2 的 Chromium 上，使用保留项目并将原分页参数限制为 3 条完成验证。这不是性能改动。
- **正式发行：** [GitHub v0.1.0](https://github.com/Deng-0119/RPNH/releases/tag/v0.1.0) 与 `rpnh-bootstrap@0.1.0`。固定 npm 版本已在 WSL2 Linux x86_64／持久 CPython 3.12.13 的 Basic 环境通过匿名首次安装、激活和初始化。验收不涵盖升级、回滚、其他平台或可选前端。

## v0.1.0rc9 预发行

- [RPNH v0.1.0rc9](https://github.com/Deng-0119/RPNH/releases/tag/v0.1.0rc9) 曾作为 GitHub 预发行发布。已发布的 npm 包是 [`rpnh-bootstrap@0.1.0-rc.9`](https://www.npmjs.com/package/rpnh-bootstrap/v/0.1.0-rc.9)；发布后 `latest` 与 `next` 均指向 RC9。在 WSL2 Linux x86_64／持久 CPython 3.12.13 的 Basic 范围内，当时不带版本的 `npm exec --package=rpnh-bootstrap -- rpnh` 解析到 RC9，并通过匿名全新安装、激活、首次配置与离线 doctor 检查。验收不涵盖升级、回滚、其他平台或可选前端。
- `rpnh` 命令在首次安装后打开原有交互式配置；只安装不进入配置时仍可使用 `rpnh-bootstrap`。

- 发行后实测：[RC9 数据合并案例](examples/project_collaboration/verification/rc9-wsl2/result.json)在 WSL2 的独立环境中使用同一公开 wheel，两端各通过 3/3 条仅调整输出路径的原断言。该证据不替代 npm 安装验收，也不代表完整上游基准通过。

## v0.1.0rc5 元数据读取容错

- 原官方元数据单次 socket 超时由 2 秒增至 15 秒，调度预算由 6 秒增至 45 秒；不新增重试，不改来源、重定向、大小及内容校验。这不是严格总墙钟期限。
- 该有限容错调整不代表已经确定此前公网安装失败的原因，也不代表公网安装已通过。可选 OAuth HOST 0.0.8 严格依赖 core 0.1.0rc5。

## v0.1.0rc4 预发布打包

- 将本地已验收的 dev1806 产品以原 published-release 契约接受的非开发预发布版本打包，不改变产品代码。可选 GitHub OAuth HOST 0.0.7 精确依赖 core 0.1.0rc4。
- 公网分发验收与 npm 账户发布仍区别于已经完成的本地候选安装。

## dev1805 默认入口的本地 dev1806 修正

- bootstrap候选实际安装在转发updater前拒绝已有根（含悬空别名）；只读规划及应用的显式更新命令保持原行为。
- 未发布的本地修复采用core0.1.0rc4.dev2026111806及配套HOST0.0.6；原dev1805产物另行保留。


[English](CHANGELOG.md) | [中文](CHANGELOG_ZH.md)

# 变更记录

## 2026-11-18 源码候选

- 仅 Basic 安装按当前 OS/架构选择唯一材料，不再以历史 kernel/Python 补丁版本一致作为准入；原 wheel 兼容、依赖闭包和目标准备保持不变，不因此授予原生测试资格。
- 保留公开Linux监督与Registry Viewer修复，增加明确GitHub OAuth账户槽及独立可选HOST。
- firing内容合同v2使用原Registry引用和暂存接受；旧v1声明需要明确迁移，不能只改标签打开旧运行。
- 核心候选 `0.1.0rc4.dev2026111804`，可选HOST `0.0.4`；不代表公网npm发行或所有真实API验收。

## 未发布

- 按产品源码、用户文档、示例和测试组织公开仓库。移除开发 agent 指令与历史工程
  检查记录，补充兼容性／发行指南及私人开发资料的打包排除规则。
- 源码加入 workspace 调用关联、DSH 桥接取消、Codex 绑定 thread 重开及 OpenCode
  消息冲突／死锁修复；这些修改不包含在 10 月 30 日 rc3 发行物中。

- 新增无需额外 UI 依赖的 Basic 轻量终端界面：欢迎面板显示模型、工作目录与会话，
  提供输入分隔线与状态、readline 编辑、本进程 Up/Down 输入历史、基本命令 Tab 补全，
  以及行末反斜杠续行。默认 `/help` 仅列出 `/help`、`/clear`、`/status`、`/history`、
  `/frontend [NAME]`、`/resume`、`/rollback` 和 `/quit`（别名 `/exit`）；原任务控制
  保留在 `/help tasks`，不参与基本补全。`/clear` 只清理显示，`/history` 读取最近
  10 条已登记消息，主会话 `/status` 只读会话／模型／焦点／回合状态；选中子任务时
  保留原状态行为。`Ctrl+D` 发出 EOF，提示符 `Ctrl+C` 仍以 130 退出。
  `--prompt`、重定向流与 dumb 终端保持纯文本，无 ANSI 提示符效果。
  同会话前端切换、精确模型选择与恢复行为保持。见
  [Basic 指南](docs/guides/frontends_ZH.md#basic-终端)。

- 新增 `rpnh --frontend dsh` 及独立的 `rpnh config frontend` 偏好设置，支持
  `--dsh-source`。显式前端参数优先于保存偏好，`auto` 保持 Codex／Basic 选择。
  Basic、Codex、OpenCode 与 DSH Web 共用直接 MainSession root、历史、owner lease
  和显式 checkpoint 控制。DSH 在启动 owner 前准备固定 `687f282` 源码及官方资源；
  显式 DSH 与 `--prompt` 组合在解析模型前拒绝。
- 以官方 DSH `index.html`、client plugins、原生 Web transport 及接入 Python MainSession
  的 typed Remote BFF 替代 `e9fa433` 组件 Web 阶段，不修改官方 UI。首次启动从 npm 下载
  精确 `0.2.1-rc.2` 的 31 个官方包到 `SOURCE/rpnh-frontend/node_modules`，完整缓存可
  离线复用；预检在取得会话 owner 前完成。
- 官方 Web 仅支持绑定 MainSession 的文本、原生模型／effort 选择及原生 slash 菜单
  RPNH 控制；不支持原生上传、任意会话、workspace 编辑或 DSH 原生本机工具执行。不加载 stock
  DSH AgentLoop、LLM、工具及 persistence，没有随包终端 TUI。`rpnh-dsh` 原 root、预算、
  frame 与恢复契约保持。支持能力见[指南](docs/guides/dsh_ZH.md)和
  [兼容性](docs/guides/compatibility_ZH.md)。

- 修复冷恢复主任务 ownership、持续状态读取下的周期结算，以及子 Registry 启动未完成时的 checkpoint 停止。

- 更新可选前端到 Codex 0.163.0、OpenCode 1.19.3 与 DSH 0.2.1-rc.2 源码宿主，
  加入当前 Codex 历史 profile、OpenCode Console 发现与 DSH 当前消息 dialect。
  执行仍由 RPNH 管理，当前版本见[兼容性](docs/guides/compatibility_ZH.md)。

- 新增显式选择的 managed 结果分页、pure／冲突域有界调度与隔离 Python 程序，复用同一 owner、权限、真实回执及运行额度。部分程序结果按实际状态回读；未知副作用保留 owner reconciliation。
- 新增只读结果／请求证据、来源描述与无 listener 预检、inert 插件检查及可移植作者自检。比较字段过滤与 split／fusion 导航保留已有 graph renderer。
- AB／Office 新增独立回读对照条件，保留既有默认条件与已归档启动身份。

- 分享包运行现在在启动 owner 前预留全新的私有输出；若运行后的结果交付失败，
  CLI 保留不含正文的 run 引用，报告独立的交付错误，不重跑业务操作。双语复用教程
  改用所选接收 Python 收集独立的依赖 wheel 闭包，继续保留严格兼容性校验。
- AutomationBench 现在在分派前保存不可变的 materialized initial-world 快照和来源记录。
  报告仅公开摘要元数据，私有导出保留对应证据。此被动捕获不固定时钟、不改变
  world／tools／prompt，不修改评分资格，也不替换历史结果。
- RRSI 现在逐阶段保存 campaign 进度，保留明确分类的不完整结果、已有 child 引用及
  失败调用观察。报告区分 input-port 调用和可见响应 usage，与未知的物理请求总数／
  成本；协作停止 callback 通过既有 owner-stop 路径传递，不改变评分、候选决策或重试策略。

- 为尚未发布的本地构建物使用独立的 `0.1.0rc2` 版本，使普通 pip 升级能够替换
  历史 `0.1.0rc1` 二进制，避免成功退出却保留旧代码。此版本变更不发布新版本，
  也不修改任何历史发行记录。
- 扩展安装后可用的示例目录和按名称导出，明确可复用、源码/研究及历史记录边界。
  导出副本归用户所有，已有目标目录仍拒绝覆盖；自定义 adapter 答案可用自己的
  `--expected` 文件校验。新增公开的确定性 v2 分享包示例，并对齐双语设置、
  前置条件及工作目录说明。分享包运行可显式使用 `--include-terminal-result`
  把当前 exact terminal 的 JSON 写入私有输出文件；默认输出仍不含正文，
  超限或非 JSON 的产物会明确报告省略状态。


- 对直接复制或保留的 native-plugin v1 operation，在 exact 声明、登记信息和完整
  原生 lowering 配方一致时，比较可验证其生成的 capability place 与 read arc。
  这仅表示作者对应关系，不证明运行态或 token 连续性；证据变化或不可用时保持 unknown。
  Viewer 工具栏现在自动换行，使普通桌面宽度下的控件保持可访问。

- 新增显式选择的 v2 分享包环境声明、精确本机准备合同和所选解释器 HOST
  入口；既有 owner 签发的独立 Registry 固定 cut 读会话与显式正文权限；
  类型化定义交换；以及定义、配置、材料、运行态四轴分离的跨网比较。
  见[分享包环境](docs/guides/package-environments_ZH.md)和
  [独立读取](docs/guides/independent-registry-reader_ZH.md)。这些接口处于实施候选阶段；
  准备完成、单元/API 测试和渲染模拟不能证明业务 terminal 或真实浏览器生命周期
  验收通过。注明日期的证据继续保留尚未解除的本机 blocker。

- 导入修订的索引查询仅读取所请求的索引及谓词字段；显式正文读取支持严格 UTF-8，
  保留按字节计算的限额和当前权限复核。跨网比较解除已被替代的分页忙状态，
  清除失权后的选择数据，并在完整双网视图后恢复已验证的推荐显示模式。

- 打开比较或离开页面取消上一个网的读取时，同步解除导航控件的忙状态，并继续保留
  保存历史 capture 的暂停读取边界。

- 新增 opt-in 离线声明包预览与 exact 本地依赖锁（`rpnh package`）、纯数据
  HOST 声明诊断，以及同一 Registry 两个 checkpoint 的只读比较。这些准备和
  观察入口不安装代码、不授予执行权，也不实现 candidate 到运行时桥接或双 owner 执行。

- 可移植包解析现在对共享依赖的每条路径校验深度限制，并为 ZIP 文件名非法 UTF-8
  返回结构化错误；checkpoint 比较在浏览器导航后恢复所选实时刷新行为，同时清空旧比较。
  缓存页面恢复现在保留 renderer 和 resize observer，仅恢复符合条件的实时轮询，
  并取消旧在途工作；普通离开页面仍释放 renderer。完整启动的模拟生命周期测试
  覆盖此修复；真实浏览器和本地 socket 多检查点验证在本次云端检查中仍为 blocked。

- 文档构建现支持并校验链接的结果页与下载文件；可选Node测试保留HTTP覆盖，wheel审计纳入source-observation viewer模块。

- 集成显式opt-in作者/Assembly/graph、typed-v9、P4/P6、有界I02、Workset与normal-child
  root能力及HTTP/Node只读观察；保持各自有限接受边界，真实browser仍因root/sandbox BLOCKED。
- Bridge在最终渲染后检查本地声明context预算，并保留有界event/item类型诊断；不放宽工具
  allowlist、不改变unknown提交语义、不保证准确token计数或强制CLI输出cap。
- 增加2026-10-06公开AutomationBench first18与repair4精简结果及双语文档；旧分数和条件保持分离。

- 增加显式启用、来源权威的 Assembly v2，组合 closed 普通 v3 graph 与 plain-v1
  成员，保留 exact source／fragment 来源、显式共享预算、final-context carrier 检查、
  完整请求恢复及只读 exact-pair 验证。legacy v1 合同保持原义；open／递归组合、
  更多 graph 版本、merge 和 runtime adoption 仍属后续工作。

- Agent runtime profile 现在可将 `max_turns_per_node` 设为 `null`，从而不设置
  人工的逐 node、工具回合和全任务累计模型调用上限。Registry 会把它记录为显式的
  无计量 authority；provider 故障重试、owner-stop、workspace 资源约束和 PetriNet
  settlement 控制仍然有效。正整数配置保持原有的有界行为。
- Agent task 与 workflow 现在可以按 node 或 stage，把显式登记的原生插件 operation
  绑定到模型可见工具名。绑定会明确准入 effect、保留逐调用回执与结构化结果；未配置
  此功能时，旧任务和普通 action 记录保持原有行为。
- native 与 managed plugin worker 现在会收到由 harness 所有的逐调用
  `PluginContext.call_id`，使外部效果桥能够区分对同一 operation 的两次合法调用与重放。
- 用户自有 provider catalog 现可为精确模型声明可选 reasoning effort。Basic、DSH、
  Codex 与 OpenCode 使用同一份固定的 model/effort selection；生成的 local/external
  adapter 会把所选值传到物理请求，同时不在 RPNH 内置供应商模型对照表。
- 新增可复现的 JB 临床 packet 与 3-DOF 动力下降案例。两者都使用用户选择的精确
  profile，由主 agent 自行设计图，提供独立业务验证和真实验收 PetriNet 图，同时不发布
  原始 Registry 或私有输入。
- 新增独立 checkpoint 恢复流程，用于从最近 owner-stopped 切面或用户选择的较早
  checkpoint 继续同一个 child Registry。
- dashboard 捕获现在验证当前 authority 引用的 terminal/final-result 对，也支持含有早期
  execution generation 的 append-only Registry。

## 0.1.0rc3 — 2026-10-30

- 发布配套 Python wheel 与面向 DSH 0.2.2-alpha.2 的 stock DSH operator 插件，
  采用手动安装，属于预发布。
- 参阅[发行物](https://github.com/Deng-0119/RPNH/releases/tag/v0.1.0rc3)和
  [兼容性](docs/guides/compatibility_ZH.md)。

## 0.1.0rc1 — 2026-09-29

统一 RPNH 仓库的首个公开预发布版本。

### 包含内容

- 由 Registry 管理的执行机制，以及类型化 PetriNet 声明、marking、checkpoint 与终态证据。
- 对话式主会话，以及相互独立的子 task/workflow Registry。
- 用户选择 checkpoint 的 reopen、owner-stop resume，以及不改写既有 Registry 证据的对话压缩。
- 版本化 workspace 发布、逐路径变更历史和下级文件执行网。
- 用户自有 provider/model catalog、共享 external/local provider adapter，以及有界同 route
  transport recovery。
- Basic、Codex、OpenCode 展示前端和可选 DSH 宿主。
- 原生插件、串行／并行／文档／长流程案例，以及支持历史 checkpoint 导航的只读 PetriNet 看板。

### 发布边界

- 支持 Linux 与 WSL2；不支持原生 Windows 和 macOS。
- 不内置 provider 或 exact-model route；真实访问取决于用户自己的配置和授权。
- Codex、OpenCode 与 DSH 集成绑定特定版本，安装前应阅读对应指南。
- 这是预发布版。公开声明契约有文档说明，但私有实现模块不是稳定 SDK。

支持版本与安装选择见[兼容性](docs/guides/compatibility_ZH.md)和[版本说明](docs/guides/releases_ZH.md)。

## 未发布 dev2026111805 候选
Linux 原 bootstrap 默认参数、Basic 保留未知仿真观察、按目标 Python 唯一消歧材料；不授予新的原生资格。
