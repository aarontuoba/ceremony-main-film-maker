# ceremony-main-film-maker

一个自包含的 Codex Skill，用于把仪式主片的照片、视频、事实、文案、音乐和水印确认状态整理成可验证的项目，再生成完整低清预览与正式成片。适用于周岁宴、生日宴、百日、成年礼和家庭纪念仪式主片；不用于宾客入场暖场循环。

## Windows 安装

1. 将整个 `ceremony-main-film-maker` 文件夹复制到 `%USERPROFILE%\.codex\skills\`
2. 新开 Codex 对话
3. 输入 `@ceremony-main-film-maker`

安装前先在仓库根目录运行全量测试和发布隐私扫描。不要覆盖已存在的同名 Skill；先人工核对差异。安装完成后再从安装副本运行一次测试，确认仓库与安装目录一致。

## 依赖

- Python 3.10+
- Pillow 10+
- FFmpeg 与 ffprobe

安装 Python 依赖：

```powershell
python -m pip install -r requirements.txt
```

不依赖任何其他 Skill，也不需要安装第三方 Skill。扫描原素材时只读，不移动、重命名或覆盖文件。

### Python 与 FFmpeg 查找顺序

所有脚本使用调用它们的 Python 解释器，不依赖另一个 Skill。FFmpeg/ffprobe 按以下顺序定位：

1. 脚本显式参数；
2. `CEREMONY_MAIN_FILM_FFMPEG` / `CEREMONY_MAIN_FILM_FFPROBE`；
3. `HYPERFRAMES_FFMPEG_PATH` / `HYPERFRAMES_FFPROBE_PATH`；
4. 系统 `PATH`。

找不到工具时脚本必须明确失败，不得把替代文件或失败占位当作成功。

## 从素材索引开始

先指定用户提供的素材目录，再把只读清单写到项目目录之外或项目工作目录：

```powershell
python scripts/scan_sources.py --source "E:\example\source" --index source-index.json
```

建议项目至少包含 `project.json`、`facts.json`、`storyboard.json`、`watermark-review.csv`、`source-index.json` 和 `outputs/`。可复制 `assets/` 中的示例后替换为脱敏占位数据。

常用入口：

```text
python scripts/scan_sources.py --source DIR --index source-index.json
python scripts/make_contact_sheet.py --index source-index.json --output-dir review/contact-sheets
python scripts/review_watermarks.py create --index source-index.json --work-dir review/watermarks
python scripts/review_watermarks.py set --csv watermark-review.csv --media-id ID --decision clean --approval-type single --confirmed-by USER --note "checked" --user-approved
python scripts/validate_project.py --project project.json --mode preview
python scripts/render_story.py --project project.json --version v1 --mode preview --allow-no-audio
python scripts/qc_video.py --project project.json --video outputs/v1/preview_v1_960x540.mp4 --mode preview --allow-no-audio
python scripts/privacy_scan.py --root .
```

每个脚本都应支持 `--help`；参数错误使用非零退出码，不得静默继续。

## 发布隐私扫描

发布前运行：

```powershell
python scripts/privacy_scan.py --root .
python scripts/privacy_scan.py --root . --denylist "$env:USERPROFILE\.codex\privacy-denylist.txt"
python -m unittest discover -s tests -v
```

扫描器会拦截：

- 图片、视频和音频等媒体文件；
- 真实用户目录、当前工作区路径等机器相关路径；
- GitHub/provider token、私钥头、bearer token 和疑似凭据赋值；
- 调用方提供的拒绝词；
- 仓库内 denylist 文件及常见凭据文件。

拒绝词文件应放在仓库外；即使被 Git 忽略，扫描器也不允许仓库内出现 denylist 文件。输出中的命中值会被隐藏，但静态扫描不能证明不存在未知个人信息，所以发布前仍须人工复核。

## 安全边界

- 不移动、重命名或覆盖原素材；
- 不自动授予水印 `clean` 状态；
- 不把未核实事实写入画面；
- 不覆盖旧版本；
- 不把真实家庭信息、媒体、个人路径或凭据提交到仓库；
- 正式片必须有已确认音乐，或记录用户明确接受无声版。

## 测试与验收

```powershell
python -m unittest discover -s tests -v
python -m unittest tests.test_skill_contract -v
```

人工行为验收场景见 `tests/behavior-prompts.md`。首次只输入 `@ceremony-main-film-maker` 时，只显示用法卡，不扫描磁盘、不创建项目、不调用 FFmpeg。

## Private GitHub 发布

默认创建 Private 仓库。发布前核对 `git status`、`git ls-files`、媒体文件清单、全量测试和隐私扫描结果，并向用户汇报仓库名称、Private 可见性和待发布文件。必须再次得到用户明确回复“可以发布”后，才能创建远端或推送；公开化需要另取明确授权。

完整步骤见 `references/github-publishing.md`，适用流程见 `SKILL.md` 和 `references/how-to-use.md`。

## 许可证

MIT，见 `LICENSE`。
