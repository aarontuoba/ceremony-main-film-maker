# 盘点、选片与事实

## 只读素材盘点

`scripts/scan_sources.py` 只读取源文件，不移动、不重命名、不覆盖素材。索引记录至少包含：

`id,path,relative_path,kind,size,sha256,capture_time,time_source,watermark_status,width,height,duration,error,duplicate_of`

`sort_reference` 保存文件创建/修改时间，仅供排序辅助。精确重复按 SHA-256 分组并写入 `duplicate_of`；重复文件不自动删除，必须由用户决定取舍。

## 日期来源优先级

1. EXIF `DateTimeOriginal` → `exif_datetime_original`；
2. EXIF `DateTimeDigitized` → `exif_datetime_digitized`；
3. EXIF `DateTime` → `exif_datetime`；
4. 视频 ffprobe `creation_time` → `ffprobe_creation_time`；
5. 可信文件名时间戳 → `filename_timestamp`；
6. 没有可信日期时写 `capture_time=null,time_source=unknown`，列出并向用户询问，不得编造。

文件名只有完整的时间日期标记才可采信：`YYYYMMDD`、`YYYYMMDD_HHMMSS`、`YYYY-MM-DD`、`YYYY_MM_DD`，且年份必须在 1970–2100。纯 Unix 风格长数字、相邻字母数字和无效日期都不算。

文件创建/修改时间只能进入 `sort_reference`，绝不能写入 `capture_time`。`capture_time` 使用 ISO 8601；`time_source` 必须保留，不得丢弃。

## 事实记录

每个事实必须恰好包含：

- `fact_id`
- `value`
- `source_type`
- `source_ref`
- `status`
- `allowed_usage`

只有 `status=verified` 的事实可进入画面。文案中的姓名、日期、体重、身高、关系等必须引用对应 `fact_id`。用户修改文案时，先同步更新 facts 与 storyboard，再重新校验；不能只改图片图层。

## 选片联系表

`scripts/make_contact_sheet.py` 读取 `source-index.json`，每格显示媒体 ID、文件名、捕获时间或 `unknown`、以及 `time_source`。缩略图必须保持比例并居中，不得拉伸。

- 默认按时间顺序，每页最多 30 格；
- `group_by=month` 时按 `capture_time[:7]` 分组，缺失日期进入 `unknown` 页；
- 输出名为 `contact_all_001.jpg` 或 `contact_YYYY-MM_001.jpg`，超过一页继续递增；
- 生成前检查所有目标路径，存在即失败，绝不覆盖旧联系表；
- 无法打开的文件生成占位格并继续，同时在终端汇总失败文件。

先让用户按 ID 选定照片和片段；不得根据文件名猜测事件、人物或关系。