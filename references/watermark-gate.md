# 水印门禁

## 状态

- `unknown`：尚未人工确认；
- `clean`：用户明确确认可使用；
- `flagged`：确认有水印或疑似遮挡，需替换；仍图可经用户明确接受后保留原水印；
- `replacement_needed`：必须换素材。

自动检查只能把状态描述为 `manual_sample_required` 或 `filename_keyword`，并写入 `auto_result/suspected_regions`。任何自动扫描都不能授予 `clean`。

## 人工确认

- 单文件确认：`approval_type=single`；
- 整张联系表批量确认：`approval_type=batch`；
- 必须记录 `confirmed_by`、`confirmed_at`、`notes`；
- 命令行写入必须提供 `--user-approved`，否则退出 2。

## 使用规则

- 蒙太奇片段只接受 `human_decision=clean`；
- `unknown/flagged/replacement_needed` 在 preview 和 final 都阻止；
- 带原水印的仍图只有用户明确 `accept-still-watermark` 后才能使用；
- 带原水印的仍图必须保持原样，不得裁边、模糊、遮罩、贴贴纸或用文字盖住；
- 视频联系表抽样点：0%、25%、50%、75%、95%；短视频至少首帧和末帧。