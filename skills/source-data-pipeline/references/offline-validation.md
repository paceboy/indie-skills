# 离线 JSONL 质量检查

`scripts/validate_dataset.py` 是一个 Python 3.8+ 标准库工具，用于对已保存的 UTF-8 JSONL 文件执行轻量、确定性的结构和质量检查。它不联网、不导入或执行数据中的代码，不采集、入库、修复或发布数据，也不实现完整 JSON Schema。输入保持只读。

## 运行

```text
python scripts/validate_dataset.py --data records.jsonl --contract contract.json --report report.json
python scripts/validate_dataset.py --data records.jsonl --contract contract.json --report report.json --baseline previous-report.json
python scripts/validate_dataset.py --data records.jsonl --contract contract.json --report report.json --allow-example
```

`--baseline` 可选；报告路径必须与数据、契约或基线不是同一文件，也不能是它们的硬链接。报告在目标目录内临时写入并原子替换。目标目录必须已存在。

退出码：`0` 表示通过；`1` 表示数据被隔离（存在坏记录、质量阈值失败，或已配置的基线检查无法评估）；`2` 表示阻断（契约/基线无效、I/O 错误、空文件或示例契约未获显式允许）。阻断时会尽可能写出 `status: blocked` 报告；若输出本身不可安全写入，则只输出清楚的 stderr 错误。

## 契约约定

契约顶层只接受 `contract_version`、`source_id`、`example_only`、`record_rules` 和 `quality_rules`。当前只支持 `contract_version: "1.0"`。生产契约必须明确写 `example_only: false`；值为 `true` 时默认阻断，只有添加 `--allow-example` 才能运行。未知键、类型错误、非法组合和缺少必要阈值均阻断，不会静默套用生产默认值。

`record_rules.id_path` 和字段名使用简单的点分对象路径（如 `address.city`），不支持数组下标或转义点号。`id_path` 对每条记录都必须解析为非空字符串；ID 比较保留原字符串，不修剪或折叠字符。`fields` 至少包含一个字段。每条字段规则必须写 `type`，可选键为 `required`、`nullable`、`nonempty`、`minimum`、`maximum`、`enum`。类型为 `string`、`integer`、`number`、`boolean`、`object` 或 `array`。未写 `required` 时按必需处理；未写 `nullable` 和 `nonempty` 时分别按不允许 null 和不限制空值处理。`nonempty` 只用于 string/object/array；上下界只用于 integer/number。布尔值不算 integer 或 number。

质量规则要求显式给出非负整数 `min_records`、`max_invalid_rate` 和 `max_duplicate_rate`（比例范围 0 到 1）。`min_records` 检查去除坏记录和重复 ID 后的 `accepted_records`；无效率分母是物理 JSONL 行数，包含坏 JSON 和空白行；重复率分母也是物理行数，重复超额计数是同一 ID 首条之后的行数。可选 `max_missing_rates`、`max_null_rates`、`max_empty_string_rates` 分别检查缺列、null 和空白字符串（包含纯空格）；各自是“字段路径 → 最大比例”的映射，分母是成功解析为 JSON 对象的行数。缺失仅指路径不存在或父节点不是对象；null、空字符串和数值 `0` 分别统计，零是存在的有效值。

生产契约将必须守住的字段列在 `critical_fields` 中，并为每个关键字段分别配置上述三类最大比例；缺少其中任何一项时契约阻断，防止可空字段突然变空却误过门禁。字段是合法 nullable 时，用该来源合理的 null 阈值描述允许的缺失程度，不要伪造值。

可选 `max_missing_rate_increases`、`max_null_rate_increases`、`max_empty_string_rate_increases` 分别限制字段相对同来源/契约版本 baseline 报告的缺失率、null 率或空白字符串率上升幅度。阈值也是字段路径到 0–1 比例的映射；增加量为 `max(0, current_rate - baseline_rate)`。当前批次没有 baseline 时相关检查为 `not_evaluated`，最终批次隔离；baseline 缺对应字段/率时也隔离，不把不可比较说成通过。baseline 报告未记录空白字符串指标的旧版会对该指标隔离，重跑一份兼容基线后再继续。

可选 `max_count_drop_rate` 以当前和基线报告的 `counts.records_seen` 比较，下降率为 `max(0, (baseline-current)/baseline)`。基线必须是本工具的报告，且 `source_id` 与契约版本相同；基线计数为零或未提供基线时显示 `not_evaluated`。配置了下降阈值却未评估会使最终状态为 `quarantined`，避免把未完成的质量检查称作通过。

`assets/source-contract.example.json` 中的阈值仅展示格式，不是生产建议。不要复制演示阈值作为通用标准；每个真实来源应根据业务要求、历史批次和人工审计明确设定阈值。字段映射与检查通过也不证明来源真实性、许可、事实准确性、全量性或内容当前。

## 报告与处理边界

报告包含物理行、对象、有效记录、接受记录、无效行、重复超额及各自实际分母；字段缺失、null 和空白字符串分开；未配置检查记为 `not_configured`，缺少基线记为 `not_evaluated`。基线还必须带有本工具支持的 `report_version`。逐行错误只记录行号和规则代码，不复制原始记录、字段值或稳定 ID。状态为 `passed`、`quarantined` 或 `blocked`；任何记录级问题都不会得到 `passed`。

本工具只给离线质检报告，不修复坏行、不推断来源事实、不覆盖输入，也不代表数据已导入或公开。使用方仍需核对来源证据、授权、字段语义和业务完整性。

## 跨平台注意事项

- 使用相对路径（例如 `records.jsonl`、`reports/report.json`）或环境变量，不写死盘符、用户目录和 `/tmp`。
- Windows 可用 `py -3`，macOS/Linux 可用 `python3`；也可以使用项目虚拟环境中的 `python`。
- 工具使用 Python 标准库、`pathlib` 和 `tempfile`，不依赖特定 shell、路径分隔符或系统命令。
- 输入和报告均按 UTF-8 处理；在目标系统重新运行单测和示例 CLI，确认权限、换行和文件系统行为符合项目约定。
