# 渲染与质检

## 输出

- 预览：`outputs/<version>/preview_<version>_960x540.mp4`
- 正式：`outputs/<version>/final_<version>_1080p.mp4`
- 版本目录存在即失败，不复用或覆盖。

## 渲染顺序

1. 调用 `validate_project.py` 同一门禁；
2. 检查目标与版本目录不存在；
3. 静态页渲染成 PNG，再生成固定时长无声 MP4；
4. 蒙太奇只使用已确认 `clean` 的片段，统一尺寸和帧率；
5. concat 所有段；
6. 加入一条连续音乐床，剪切到全片总时长，淡入 0.5 秒、淡出 1 秒；
7. 预览半分辨率；正式使用 manifest 分辨率；
8. 视频片段默认 `-an`，不支持保留原声时明确报错，不能静默改变。

预览无音乐时只有 `--allow-no-audio` 可生成无音轨文件，并在报告写“本预览无声”。正式片只有 `audio.status=cleared` 或 `user_accepted_silence` 才可通过。

## QC

必须检查分辨率、帧率、时长、视频/音频 codec、音频采样率和声道、全片解码、黑帧警告、章节/蒙太奇/片尾抽帧和关键帧联系表。报告写 `manual_review_required=true`，人工检查文字裁切、人物关键部位、原水印和抖动。联系表生成不等于人工审美检查已完成。