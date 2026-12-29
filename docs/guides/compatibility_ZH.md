DSH 操作指南引用的是[历史兼容性说明](https://github.com/Deng-0119/RPNH/blob/f59bdb9ac0185d9a82f41c29cc620708a65b3a4f/docs/guides/compatibility_ZH.md)。该说明记录早期版本的适用范围，未对 0.3.0 作新增平台验收。

### Owner 通道状态观察

已获权子任务遇到 socket reset 或 timeout 时，Owner 实时快照可能不可用，
即使本次状态请求刚才已成功读取 Registry。此时 `status_observation`
注明 Registry 依据为 `same_call_prior_read`（本次预读）或
`unavailable`（不可用）。预读是本次请求较早切点的持久信息，不代表当前
活跃 firing、新的授权、失败或完成。进程状态保持原独立含义。Basic CLI
状态/列表及前端状态/列表保留相同区别；不追加读取、重试、重投或恢复。
其他通道异常与成功的实时快照保持原行为。

### Basic 任务列表／状态不可用

获权的任务列表或所选任务状态观察遇到 SQLite `SQLITE_NOTADB` 时，Basic
报告未返回完整列表或任务状态，输入循环仍可继续。不返回部分列表、不改变
所选任务、不重试、不停止任务、不修复数据库或改变权限。若已知另一独立获权
任务的 ID，可用 `/switch TASK_ID` 选择，再用 `/status` 查询。此操作不证明
先前失败的任务状态，也不回滚此前合法的 Registry 协调。其他数据库错误和
其他命令维持原行为。

### 工具参数语法诊断

现有工具参数 JSON 解析器拒绝语法时，错误增加固定原因类别、解析器报告的从 1 开始的行列位置以及提供一个完整 JSON 对象的提示。位置并非自动修复，也不保证精确定位缺失分隔符。其它校验与执行错误保持原行为；原 raw、拒绝记录、结果窗口与恢复行为不变，现有极小输出窗口仍可能不能交付完整诊断。

### 选定轮调查（私有候选）
明确选定已有本地运行时使用
`rpnh net --run RUN_DIR --selected-turn-investigation SELECTION_JSON`。
或沿用已获权、已明确启用的 v3 独立 read HOST：
`rpnh net --read-host-config HOST_JSON --selected-turn-investigation SELECTION_JSON`，
也可在该独立 Viewer 点击 **Selected turn investigation**。
JSON 指定一个 `source_id`（已登记；未绑定的直接本机Run为
`local-unbound`）、`run`、`rounds`（一或两个确切 neutral/attempt，
可选 call/provider/materialization/terminal）和 `actions`（一个或多个
确切 v2/v3动作）。各ref沿用确切三元组
`entity_type, logical_id, version_id`。默认只读metadata；仅在现有来源和
精确材料权限允许时明确设置 `inspect_selected_materials: true`。
组合只捕获一个现有切面，逐目标沿用原事实和权限；不同目标不能借权、
借证。无确切相邻轮原链则比较未知。普通read的full是实际请求的片段，
不必然覆盖原件全文，不代表模型真正接收。独立Reader缺原scope时不
冒称受管输出full；正常返回的v3动作本身不记录模型已收件（model_visible_result_ref为空）。
直接本机Owner仅在原动作结算、原终态回执及后继已登记确切recipe同源同权同cut时，
使用原完整输出、有效精确page或其原locator判定已登记投影；合法EOF空页只有定位、无正文，
归为reference而不计正文纳入或复携带。缺材料、权限或唯一关联则为UNKNOWN。原单目标命令不变；不自动启动
Worker、模型、写入、恢复或远端访问。

普通 Harness：同一已提交上下文链中，已消费 length 的祖先决定普通请求恢复；必要的新 pressure 使用源 overlay 的身份。已有 dispatch 未明结果走原接件，不重复副作用。

普通 Harness：已登记在途压缩仅在原命令、不可变请求与已登记目标/压缩配置同义时复用，只有现有额度观察允许变化。

### 委派子关联（私有候选）
现有确切元数据投影保留合法有序完成批次和普通等待后继的子关联。不打开子正文，不扩大Reader权限，不从关联推示实际容量、可用性或模型采用。缺失或矛盾结算保持未知。

### 无监听器的选定 Run 能力事实

只有可直接读取该明确原 Run 的可信本地操作者，才使用
`rpnh net --run RUN_DIR --capability-facts`，输出与普通原生 Viewer
能力事实页相同的仅元数据 JSON。不开浏览器/监听/模型/写者，不读取
请求或正文，不新增授权。必须明确 Run；不是独立 read-HOST 接口，
不接受 usage、选择、输出或 Viewer 选项。源不存在、不可读或原切点改变
时返回错误，不输出残缺报告、不自动重查。未知的能力、输入归属、当前
连接状态和模型采用仍未知；原 `--execution-report` 与 Viewer 行为
保持不变。实际声明输入到读取的关联仍需要完整原生证据，不从名称或
历史读取推断。
