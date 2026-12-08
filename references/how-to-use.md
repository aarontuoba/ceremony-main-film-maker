# 使用说明

## 首次调用

只输入 `@ceremony-main-film-maker` 时展示用法卡，不扫描磁盘。用户提供“素材目录 + 用途”后，才进入只读盘点。

## 新建项目

1. 复制 `assets/project.example.json`、`facts.example.json`、`storyboard.example.json` 到项目目录并改为真实项目数据。
2. 设置 `source_dirs`、`work_dir`、`output_dir`；这三个目录必须不同且不得指向旧版本目录。
3. 运行扫描器生成 `source-index.json`。扫描器记录 EXIF `DateTimeOriginal`、可信回退来源、哈希和重复组；不会猜测日期，也不会修改文件。
4. 生成联系表，让用户根据媒体 ID 选片并人工确认水印。
5. 将用户确认的事实写入 `facts.json`，再创作分章节故事板。
6. 先验证 `inventory`，再验证 `preview`；通过后渲染完整低清预览。
7. 用户确认预览后，更新 manifest 的音乐状态并验证 `final`，再渲染正式片和 QC。

## 修改旧版

先复制已确认的项目文件到新版本名，修改故事板、事实或音乐状态；不覆盖 `outputs/<version>/`。旧项目的导入必须先评估字段兼容性，不保证静默迁移。

## 命令行帮助

各脚本支持 `--help`，退出码约定：0 成功，1 校验或技术检查失败，2 参数/权限错误。