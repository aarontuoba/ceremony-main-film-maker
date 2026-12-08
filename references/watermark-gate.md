# 水印门禁

## 状态

- `unknown`：尚未人工确认；
- `clean`：用户明确确认无水印，可用于蒙太奇；
- `flagged`：确认有水印或疑似遮挡，需替换；仍图可经用户明确接受后保留原水印；
- `replacement_needed`：必须换素材。

自动检查只能写 `auto_result=manual_sample_required|filename_keyword` 和 `suspected_regions`。任何自动扫描都不能授予 `clean`，也不能把“未检测到水印”当作无水印证明。

## 生成确认表

`scripts/review_watermarks.py create` 读取 `source-index.json`，生成：

- `watermark-review.csv`；
- `watermark-contact-sheet.jpg`；
- `samples/` 中的图片缩略图或视频抽帧。

每个 CSV 条目至少包含：

`media_id,path,kind,usage,auto_result,suspected_regions,sample_paths,human_decision,approval_type,confirmed_by,confirmed_at,notes,preserve_original_watermark`

初始值固定为：

- `usage=unassigned`；
- `human_decision=unknown`；
- `approval_type=confirmed_by=confirmed_at=notes` 均为空；
- `preserve_original_watermark=no`。

文件名含“预览、样片、试用、水印、平台、抖音、快手、小红书、剪映、视频号、preview、sample、trial、watermark”等关键词时，写入 `auto_result=filename_keyword`、`suspected_regions=filename`，但 `human_decision` 仍必须是 `unknown`。

视频抽样点为 0%、25%、50%、75%、95%；时长不足 1 秒时至少抽取首帧和末帧。无法读取、时长未知或抽帧失败的素材必须列为人工重点检查项，不得静默跳过。

## 人工确认

- 单文件确认：`approval_type=single`；
- 整张联系表批量确认：`approval_type=batch`；
- 必须记录 `confirmed_by`、`confirmed_at`、`notes`；
- 命令行写入必须提供 `--user-approved`，否则退出 2；
- `clean` 必须同时提供 `approval_type=single|batch`；
- 多 ID 更新必须全有或全无；任一 ID 不存在时不得部分写入。

示例：

```text
python scripts/review_watermarks.py set --csv watermark-review.csv --media-id m001 m002 --decision clean --approval-type batch --confirmed-by 用户 --note "已检查联系表，无水印" --user-approved
python scripts/review_watermarks.py accept-still-watermark --csv watermark-review.csv --media-id m003 --confirmed-by 用户 --note "保留原始水印作为纪实细节" --user-approved
```

## 使用规则

- 蒙太奇片段只接受 `human_decision=clean`；
- `unknown/flagged/replacement_needed` 在 preview 和 final 都阻止进入蒙太奇；
- `accept-still-watermark` 只允许 `kind=image`，设置 `human_decision=flagged`、`preserve_original_watermark=yes`；
- 该命令不得把素材设置为 `clean`，不得改变 `usage=montage`；
- 带原水印的仍图必须保持原样，不得裁边、模糊、遮罩、贴贴纸或用文字盖住；
- 正式渲染前必须重新校验 manifest 中的水印状态，发现未获批准素材立即失败。