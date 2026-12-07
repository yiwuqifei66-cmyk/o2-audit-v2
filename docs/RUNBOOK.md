# O2「AI 商品审核官」评委验收手册

本项目使用官方执行协议 1.3.1。以下命令在解压目录根部的 **Windows PowerShell 5.1** 执行；路径含中文或空格时保留引号。官方资料包与模型由运行者另行准备，不包含在提交 ZIP 中。

## 1. 环境与安装

需要 Python 3.12、uv、Windows CPU 运行环境。首次安装依赖需要网络；离线验收请提前准备 uv 缓存、Python 和模型。GPU 不是必需条件。

```powershell
$env:PYTHONUTF8 = "1"
$env:O2_PACKAGE_ROOT = "d:\codex项目集\shein-o2-audit\runtime\O2_AI商品审核官_资料包"
$env:O2_MODELS_DIR = "d:\codex项目集\shein-o2-audit\runtime\models"
uv sync --python 3.12 --locked
uv run --no-sync python -m o2audit_v2 --help
```

将上面两个路径替换为本机路径。`uv.lock` 锁定依赖；后续命令统一使用 `uv run --no-sync`，避免验收时更改依赖。

`O2_MODELS_DIR` 可选。离线复现实测结果时，应提供 `PP-OCRv6_det_small.onnx` 和 `PP-OCRv6_rec_small.onnx`；本次实际文件大小与 SHA-256 记录在 `submission/resources.json`。未配置时会尝试项目/相邻项目模型目录及 RapidOCR 默认模型解析，首次使用可能下载模型。缺少模型不能保证复现公开集成绩。

可选 LLM 只用于语义辅助和反馈迭代；公开集交付生成不调用 LLM。需要时在当前终端设置以下变量，密钥通过交互输入，不写入命令历史：

```powershell
$credential = Get-Credential -UserName "api-key" -Message "密码栏输入 LLM API Key"
$env:O2_LLM_API_KEY = $credential.GetNetworkCredential().Password
$env:O2_LLM_BASE_URL = "https://你的兼容网关/v1"
$env:O2_LLM_MODEL = "你的模型名称"
```

程序从进程环境读取变量；本手册不依赖自动加载 `.env`。没有密钥时仍可完成确定性构建、公开集审核、标注与插件评估。

## 2. 最短验收路径

```powershell
uv run --no-sync pytest tests/facts tests/platform -q
powershell -ExecutionPolicy Bypass -File scripts/Pack-Submission.ps1
```

第二条命令真实执行 build → infer → annotate → 四类插件评估 → 台账/资源报告 → ZIP 自检。结果为 `runtime/submission/o2-audit-v2-submission.zip`，终端打印文件数、字节数、SHA-256 以及 safety/completeness/crc 的 PASS。交付目录使用时间戳命名；失败不会发布新的 ZIP，旧 ZIP 不代表本次成功。

ZIP 内 `submission/reports/conclusion.json` 查看 `accuracy`、`quality`、`error`、`invalid`、`missing`；`submission/annotation-report.json` 查看 `score7`。上一阶段公开集基准为 64/64、3/3；应以本次报告为验收依据，这不代表隐藏集成绩。

直接生成交付目录或复用已有目录：

```powershell
uv run --no-sync python -m o2audit_v2 deliver --out runtime/manual-delivery
# 输出目录必须尚不存在；重复运行请换目录名。
powershell -ExecutionPolicy Bypass -File scripts/Pack-Submission.ps1 -SkipDeliver -DeliveryDir runtime/manual-delivery
```

也可通过 `deliver --package-root "资料包路径"` 或打包脚本 `-PackageRoot "资料包路径"` 覆盖环境变量。`-SkipDeliver` 仍校验目录安全、必需文件、台账、冻结哈希与报告，不能用于打包任意缓存目录。

## 3. 全部 CLI 的独立实操

先定义路径，以下命令按顺序执行：

```powershell
$sample = Join-Path $env:O2_PACKAGE_ROOT "04_最小对接样例"
$dev = Join-Path $env:O2_PACKAGE_ROOT "03_公开开发集"
$run = "runtime/acceptance-" + (Get-Date -Format "yyyyMMdd-HHmmss")
New-Item -ItemType Directory -Path $run | Out-Null
uv run --no-sync python -m o2audit_v2 build --rules "$sample/rules.jsonl" --config "$sample/config.json" --out "$run/artifacts"
uv run --no-sync python -m o2audit_v2 infer --input "$dev/inputs/audit_inputs.jsonl" --artifacts "$run/artifacts" --out "$run/predictions.jsonl"
uv run --no-sync python -m o2audit_v2 annotate --input "$dev/标注样例/inputs/tasks.jsonl" --targets "$dev/标注样例/inputs/targets.jsonl" --artifacts "$run/artifacts" --out "$run/annotations.jsonl"
uv run --no-sync python -m o2audit_v2 plugins
uv run --no-sync python -m o2audit_v2 evaluate --plugin conclusion --inputs "$dev/inputs/audit_inputs.jsonl" --outputs "$run/predictions.jsonl" --references "$dev/references/audit_gold.jsonl" --out "$run/conclusion.json"
uv run --no-sync python -m o2audit_v2 evaluate --plugin evidence --inputs "$dev/inputs/audit_inputs.jsonl" --outputs "$run/predictions.jsonl" --references "$dev/references/audit_gold.jsonl" --out "$run/evidence.json"
```

`plugins` 列出 conclusion/evidence/compare/gate 及版本。`evaluate` 是官方五类命令之一；compare/gate 还需要基线、候选和保护集上下文，请通过 `deliver` 生成四份报告，或使用工作台“版本比较”。交付的 compare 使用同一冻结版本自比较；gate 使用 B001 为修复集、R001–R060 为保护集进行同版本检查，仅证明接口可运行，没有声称修复收益。插件在独立子进程接收只读数据副本；禁用、超时与异常有独立状态。

`iterate` 必须绑定基线真实目录哈希。下例将官方演示反馈的全零哈希替换为实测值，生成新反馈文件（不改官方文件）：

```powershell
$env:O2_ACCEPTANCE_RUN = $run
@'
import json, os
from pathlib import Path
from o2audit_v2.official.artifact_hash import tree_digest
p = Path(os.environ["O2_PACKAGE_ROOT"])
r = Path(os.environ["O2_ACCEPTANCE_RUN"])
feedback = json.loads((p / "04_最小对接样例/feedback.example.json").read_text(encoding="utf-8-sig"))
feedback["base_artifact_sha256"] = tree_digest(r / "artifacts")
(r / "feedback.json").write_text(json.dumps(feedback, ensure_ascii=False), encoding="utf-8")
'@ | uv run --no-sync python -
uv run --no-sync python -m o2audit_v2 iterate --base "$run/artifacts" --feedback "$run/feedback.json" --input "$dev/inputs/audit_inputs.jsonl" --out "$run/candidate"
```

检查候选目录内 `iteration_report.json` 的决策。演示建议可能被拒绝或要求澄清，这属于反馈守门行为；生成候选不等于自动激活。基线始终只读，候选目录不能与基线重叠。

## 4. 一键启动 Web 工作台

```powershell
powershell -ExecutionPolicy Bypass -File scripts/Start-Workbench.ps1
# 等价 CLI；二选一运行，避免端口冲突
# uv run --no-sync python -m o2audit_v2 serve --port 8876 --runtime runtime
```

在浏览器打开 <http://127.0.0.1:8876>，终端保持运行。按 Ctrl+C 停止，重启时沿用同一 `-RuntimeDir`（CLI 对应 `--runtime`）。界面使用本机 SQLite 持久化，不对公网开放。

首次进入“审核证据”，点击“运行一笔官方示例”，自动导入、构建并运行 B001 3.1。批量审核选择公开开发集；支持上传数据集 ZIP，材料相对路径必须以任务 JSONL 所在目录为基准。

| 官方任务 | 操作步骤与核对点 |
| --- | --- |
| P-TASK-01 导入全部规则 | “规则管理”→“导入官方规则”。核对 R001–R060 各一个活动版本；另有 B001 的 3.0/3.1，总计 62 个版本。只检查进阶 60 条时，上传官方 `01_规则包/进阶规则60条.jsonl`，使用新的 RuntimeDir。 |
| P-TASK-02 重复导入 | 再导入同一文件；查看“重复跳过”，唯一规则/版本数量不增长。 |
| P-TASK-03 异常导入定位 | 上传评委提供的含坏行规则 JSONL；查看最近导入的行号与原因，合法记录仍可见。 |
| P-TASK-04 单条真实构建 | 在规则行点击“构建此规则”，到“构建状态”选对应任务 ID，核对真实产物和完成状态。 |
| P-TASK-05 批量状态 | 点击“构建全部”，核对待办/完成/失败统计；只导入进阶规则时总数为 60，导入完整规则时为 62。 |
| P-TASK-06 失败过滤 | 在“构建状态”选择失败状态，核对评委坏记录数量、错误码和原因；导入错误与构建错误分开查看。 |
| P-TASK-07 证据定位 | “审核证据”选择任务与结果，点击证据项，核对材料 ID、源页和原图定位框。 |
| P-TASK-08 原文追溯 | 在同一结果查看规则 ID/版本、原文、结论与理由、材料与框、执行产物版本/哈希；可打开“查看审核轨迹”。 |
| P-TASK-09 结果对比 | “版本比较”→“构建候选取证策略 (retry_ocr)”；选基线、候选、数据集后“运行对照”，核对新增错误/修复/未变化计数。 |
| P-TASK-10 重试幂等 | 选择失败构建任务，“仅重试失败项”重复触发；核对仅一个有效重试任务、旧记录保留。 |
| P-TASK-11 中断恢复 | 在批量任务未完成时停止服务，再使用同一 RuntimeDir 启动；查看恢复次数和状态，已完成项保留。短任务可能来不及中断，可用评委批量输入。 |
| P-TASK-12 结果导出 | “审核证据”→“导出 JSONL”“导出统计”，核对行数、审核 ID、版本和指标。 |
| P-TASK-13 候选激活 | 对照完成且门禁通过后点击“激活候选”；再次推理，核对输出绑定候选产物版本。未通过时按钮不可用。 |
| P-TASK-14 版本回滚 | 在版本列表选择可回滚基线，“回滚到此版本”；核对顶部活动哈希和新推理版本。 |
| P-TASK-15 插件配置 | “插件配置”取消一个插件，选择已完成审核任务后“运行已启用插件”；禁用项无调用，其余保留报告；恢复勾选可再次运行。 |
| P-TASK-16 重启持久化 | 记录规则、构建任务、审核结果、版本/插件配置的 ID 与状态；重启同一 RuntimeDir 后核对对象恢复且 ID 不变。 |

坏规则、构建失败和插件失败应展示失败对象、原因及后续可操作入口；不要将报错提示误当成审核结论。

## 5. 交付目录与安全边界

```text
提交 ZIP 根目录/
  o2audit_v2/                  源码、规则 spec、插件、工作台静态文件
  contracts/                  数据契约
  scripts/                    启动、验证、纯净打包
  tests/                      测试
  docs/RUNBOOK.md              本手册
  pyproject.toml / uv.lock     依赖定义与锁定
  submission/
    artifacts/                冻结规则、manifest、B001 两版本 SOP/policy
    artifacts.build-metrics.json  本次构建耗时与人工干预计数
    advanced-build-ledger.csv  R001–R060 官方 11 列台账
    resources.json            依赖、模型哈希、环境变量名称、资源声明
    delivery-manifest.json    全部交付文件的完整清单与 SHA-256
    predictions.jsonl         公开开发集真实推理输出
    predictions.jsonl.trace.jsonl  逐审核轨迹、事实与产物哈希
    annotations.jsonl         公开标注任务输出
    annotations.jsonl.trace.jsonl / annotations.jsonl.errors.json
    annotation-report.json    标注分数与逐项检查
    reports/                  conclusion/evidence/compare/gate.json
```

台账列顺序与官方 `02_协议与评分/60条建设台账模板.csv` 完全一致：`rule_id,rule_version,build_status,artifact_version,artifact_sha256,trace_path,shared_capabilities,build_seconds,manual_edit_count,accuracy,machine_review_rate`。文件哈希绑定 manifest；目录哈希按官方算法计算。准确率与机审率仅取该规则本次公开单元；人工编辑计数 0 仅表示本次自动构建无人工介入，不表示项目开发没有手写代码。轨迹路径相对 `submission/`，通过预测中的 `trace_id` 回查。

**不包含官方 `references/`、参考答案文件、`.env`（含 `.env.example`）、模型权重、完整官方资料包、`.venv/`、`.git/`、缓存、数据库和 runtime 临时文件。** 参考答案只在推理、标注完成后用于只读评分，输出报告不复制答案原文。源码中协议字段或文档命令出现 `references` 字样不代表携带参考答案文件。

打包只选择指定源码目录与根部依赖文件；指定交付目录放入 ZIP 的 `submission/`。复用目录发现敏感路径或符号链接/目录联接会拒绝打包。自动校验 ZIP 路径、CRC、必需文件与冻结哈希，并检查当前 LLM 密钥值和私钥标记；未知密钥不可能靠文件名检查完整识别，因此不要将凭证写进源码或报告。`resources.json` 只记录环境变量名称，不读取或输出密钥/网关实际值。

官方资料包与模型仍在本机外部目录。解压后重新配置环境变量即可运行；若只查看已生成报告，无需重跑 OCR。所有运行产物留在被 Git 忽略的 `runtime/`，不修改 `docs/sop/`。
