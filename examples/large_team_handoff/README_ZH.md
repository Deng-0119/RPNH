# 分组物料清单：真实任务与跨班接续

[English](README.md)

本例使用虚构库存，逐项计算正的「计划量减实盘量」。B-100 的盈余不能抵消
B-200 的缺额。固定 A/B 输入结果为 A-100 缺 2、B-200 缺 1、合计 3。
`expected.json` 只展示答案；验收器直接从原输入重新计算，不读取该答案文件。

从已安装的候选导出后进入导出根目录：

```bash
rpnh examples export --example large_team_grouped_bom_mini --output "$PWD/bom-example"
cd bom-example
SAMPLE="$PWD/examples/large_team_handoff"
python -B "$SAMPLE/verify_result.py" --input "$SAMPLE/input.json" --compute
python -B "$SAMPLE/verify_qa.py"
```

第一条只计算参考数据。QA 离线 fixture 保留 A-v1、不完整的 B-v1 和修正的
B-v2；退回 B-v1，接受 B-v2 后仍拒绝旧 B-v1 合并。这些是离线标签，不是
Registry 版本，也不是实际复核人决策或真实任务的修订回执。

## 启动两个独立任务

使用已安装 `rpnh-harness` 的同一 Python 3.11+ 环境。运行需 Linux/POSIX
进程及 Unix socket 支持。随附确定性本地适配器会启动真正 Worker 进程及
Registry 任务，不调用外部模型/provider，不需要账户或凭据。以下命令会创建本地
业务状态。为 Unix socket 选择一个较短、未存在的绝对 `WORK` 路径。

```bash
WORK="/absolute/short/bom-run"
python -B "$SAMPLE/run.py" prepare --root "$WORK"
python -B "$SAMPLE/run.py" run --root "$WORK" --size 2
cp "$WORK/native_receipts.json" "$WORK/two-task-receipts.json"
python -B "$SAMPLE/verify_result.py" --input "$WORK/input.json" \
  --receipts "$WORK/two-task-receipts.json" --two-task
python -B "$SAMPLE/verify_native.py" --root "$WORK" --expect-count 2
```

准备阶段生成八组 A–H 的固定输入以便同一运行继续扩大；第一阶段只在同一
MainSession 下启动 A、B 两个整理任务。`jobs.json` 保存原生任务 ID 和运行
目录；`receipts-2.json` 保留原始状态及结果观察。复制的
`two-task-receipts.json` 保留两任务观察，后续扩大运行会更新
`native_receipts.json`，仍可用前者复查两组业务。把下列运行目录替换为
`jobs.json` 中的实际值，可逐项用普通安装入口查看：

```bash
rpnh net --run /absolute/child/run --format json --result-evidence
```

主会话登记的是原生 child Registry link，不代表原生 PN 的 `parent_child`
因果边，也不代表父 PN 汇合结算。验收时对原库的只读引用核验与本例业务
数据校验是两个范围。

## 从同一运行继续到二十项任务

```bash
python -B "$SAMPLE/run.py" resume --root "$WORK" --size 20
python -B "$SAMPLE/verify_result.py" --input "$WORK/input.json" \
  --result "$WORK/merged.json" --receipts "$WORK/native_receipts.json"
python -B "$SAMPLE/verify_native.py" --root "$WORK" --expect-count 20
```

续接复用 A/B 已完成结果，另加六个整理、八个独立核对和四个审核任务，共
二十个独立可寻址任务。一项整理先产生草稿检查点，被停止后由同一任务从
原检查点恢复，模拟下一班接手。最后一个审核任务采用八组核对结果的精确
版本生成合并结果。合并属于审核子任务结果，不宣称 MainSession 自身 PN
已执行业务 join。所有角色均由本地 owner 运行，不等于二十名真人或隔离
组织权限。八组生成输入的总缺额为 15。

`receipts-20.json` 保留原生状态/结果；`native_receipts.json` 是供业务校验器
使用的标准化观察。校验器独立重算每个被采用整理、核对及合并结果，并比较
精确结果/终态凭据版本。缺项、错量、错组、重复采用、旧版本均失败；空白、
权限 Unknown 或拒绝不算完成。自行编写一个回执文件不能证明运行，仍需用
原 Registry API 核实原始引用。

中断后保留整个 `WORK`，执行同一条 `resume`。不要重新 prepare、删状态或
重复已完成任务来改结果；各次日志保留 stop/resume 及运行观察。已结算任务
不可改写；实际修订须用合法后继。离线 B-v1/B-v2 场景不证明真实任务执行
过 QA 退回修订。

### 恢复尚未初始化的启动

有检查点的停止任务沿用原任务 ID 续接。进程已退出、且原库中缺少运行权威记录（run execution authority）、
检查点、firing、provider attempt 或结算的启动，不能走该续接路径。只读核对
原库后，可明确为该工作分配启动后继：

```bash
python -B "$SAMPLE/run.py" resume --root "$WORK" --size 20 \
  --replace-incomplete prepare-C --replace-incomplete prepare-D \
  --replace-incomplete prepare-E --replace-incomplete prepare-F
```

这四个名称只对应保留的本地验收首次失败，不是正常新运行的步骤。原任务规格、
登记与 Registry 均保留；后继的原生规格记录被替代任务。只要已有执行证据，
替代入口就拒绝。该特定保留运行的原库校验需用 `--expect-count 20
--uninitialized-count 4`；正常新运行仍用 `--expect-count 20`，默认未初始化数
为零。登记总数和成功业务任务数必须分别报告，四个空登记不算完成工作。

自定义合成输入可用 `generate_input.py --groups 8 --output new.json`，在新根
目录执行 `prepare --input new.json`。二十任务入口要求八组。任意工作协议
改动需相应修改本地适配器，本例不是通用模型或生产工作负载。真实浏览器、
五秒 HTTP 性能及父 PN 结算属于独立验收范围，不由这些命令证明。

[本地候选结果与实测边界](RESULTS_ZH.md)
