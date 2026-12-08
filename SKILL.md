---
name: ceremony-main-film-maker
description: 通用仪式主片制作 Codex Skill。用于周岁宴、生日宴、百日、成年礼和家庭纪念仪式主片；支持只读素材盘点、事实与文案核验、人工水印门禁、完整低清预览、混合照片/视频渲染、QC 和版本化交付。用户只输入 @ceremony-main-film-maker 时先展示用法卡，不扫描磁盘或开始制作。
version: 1.0.0
---

# ceremony-main-film-maker

## 首次仅调用 Skill 时

当用户只输入 `@ceremony-main-film-maker` 或没有提供素材目录和用途时，原样展示下面的用法卡，然后停止。**不要自动扫描用户磁盘，不要创建项目，不要渲染。**

```text
仪式主片制作器，可以帮你做：

1. 新主片：盘点素材、策划章节与配文，再做低清预览和正式片。
2. 修改版本：换图、改字、调节奏，保留旧版。
3. 素材门禁：检查日期、重复文件、水印和不可用片段。
4. 成片检查：核对时长、画面、文案、音轨和水印。

把“素材目录 + 用途”发给我即可。例如：
@ceremony-main-film-maker 用 E:\...\01_素材
做宝宝周岁宴仪式主片，横屏，先盘点并给方案。
```

## 适用与不适用

适用：周岁宴、生日宴、百日、成年礼、家庭纪念仪式主片的盘点、策划、预览、正式渲染和 QC。

不适用：宾客入场暖场循环、普通短视频批量剪辑、自动发布到社交媒体、替用户猜测家庭事实。

## 核心流程

1. **只读盘点**：根据用户给出的目录读取素材元数据，不移动、不重命名、不覆盖原素材。
2. **方案确认**：先输出素材清单、日期来源、重复项、缺失项、叙事章节、视觉方向和配文草案。未经确认不进入完整预览。
3. **事实核验**：所有姓名、日期、体重、身高、关系等内容进入 `facts.json`，必须带来源与 `verified` 状态；`unverified` 不得进入画面。
4. **水印门禁**：所有媒体初始为 `unknown`。自动检查只能提示疑似水印，不能授予 `clean`。蒙太奇只接受用户明确确认的 `clean` 原始素材。
5. **低清预览**：文案和事实确认后生成 960×540、30fps、覆盖完整时长的预览；预览阶段按用户要求收取反馈。
6. **正式渲染**：预览确认后生成独立版本的 1920×1080、30fps、H.264 MP4、AAC；正式片必须有已确认音乐，或用户明确接受无声版。
7. **技术 QC**：用 `ffprobe`、全片解码、关键帧联系表检查规格；仍须提示用户人工检查文字裁切、人物关键部位、水印与抖动。

## 硬规则

- 原素材和旧版只读；任何输出先检查目标不存在，旧版永不覆盖。
- 静态手账页保持静止，只允许整页淡入、交叉淡化或非常克制的推移；禁止随机抖动、`zoompan` 漂移和逐张随机缩放。
- 默认不写日期标签。只有用户明确要求时才添加，并避开照片原有水印。
- 视频片段原声默认静音。保留现场原声必须逐片段确认。
- 水印状态为 `unknown/flagged/replacement_needed` 的素材不得进入蒙太奇。
- 不得用裁边、模糊、遮罩、贴纸或文字掩盖水印；带原水印的仍图只有在用户明确接受时保留，并如实显示。
- `final` 不能通过 `--allow-no-audio` 绕过音乐门禁；只有 manifest 中 `audio.status=user_accepted_silence` 才可正式无声。
- Skill、模板、仓库和提交历史不得含真实家庭信息、私人路径、照片/视频/音频、账号或 token。

## 项目文件

建议把己方项目放在素材目录之外，至少包含：

```text
project.json
facts.json
storyboard.json
watermark-review.csv
source-index.json
outputs/
```

字段和最小示例见 `assets/`；操作流程见 `references/`。

## 工具入口

```text
python scripts/scan_sources.py --source DIR --index source-index.json
python scripts/make_contact_sheet.py --index source-index.json --output-dir review/contact-sheets
python scripts/review_watermarks.py create --index source-index.json --work-dir review/watermarks
python scripts/review_watermarks.py set --csv watermark-review.csv --media-id ID --decision clean --approval-type single --confirmed-by 用户 --note "已人工核对" --user-approved
python scripts/validate_project.py --project project.json --mode preview
python scripts/render_story.py --project project.json --version v1 --mode preview --allow-no-audio
python scripts/qc_video.py --project project.json --video outputs/v1/preview_v1_960x540.mp4 --mode preview --allow-no-audio
python scripts/privacy_scan.py --root .
```

FFmpeg/ffprobe 按以下顺序定位：显式参数、`CEREMONY_MAIN_FILM_FFMPEG`/`CEREMONY_MAIN_FILM_FFPROBE`、`HYPERFRAMES_FFMPEG_PATH`/`HYPERFRAMES_FFPROBE_PATH`、系统 PATH。找不到工具时明确报告，不伪装成功。

## 交付

完成后必须重新扫描输出目录，核对图片/片段是否一一进入清单、版本号、重复项、水印门禁、音频门禁、时长和技术规格。最终回复附绝对 `file:///` Markdown 链接，并在 Windows 上同时打开资源管理器定位成品或项目文件夹。