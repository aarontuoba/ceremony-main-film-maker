# 盘点、选片与事实

## 日期来源优先级

1. EXIF `DateTimeOriginal`；
2. EXIF `DateTimeDigitized`；
3. 文件创建/修改时间，标记为 `filesystem_mtime`，只作排序参考；
4. 文件名中完整且可验证的时间戳，标记为 `filename_timestamp`；
5. 没有可信日期时写 `unknown`，列出并向用户询问，不得编造。

`capture_time` 使用 ISO 8601；`time_source` 必须保留，不得丢弃。扫描同时记录 SHA-256 和重复组；重复文件不自动删除。

## 事实记录

每个事实必须恰好包含：

- `fact_id`
- `value`
- `source_type`
- `source_ref`
- `status`
- `allowed_usage`

只有 `status=verified` 的事实可进入画面。文案中的姓名、日期、体重、身高、关系等必须引用对应 `fact_id`。用户修改文案时，先同步更新 facts 与 storyboard，再重新校验；不能只改图片图层。

## 选片

联系表必须显示媒体 ID、文件名、日期来源和时间。先让用户按 ID 选定照片和片段；不得根据文件名猜测事件、人物或关系。