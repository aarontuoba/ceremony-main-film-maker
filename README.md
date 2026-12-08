# ceremony-main-film-maker

一个自包含的 Codex Skill，用于把仪式主片的照片、视频、事实、文案、音乐和水印确认状态整理成可验证的项目，再生成完整低清预览与正式成片。

## 安装

把整个目录复制到 `%USERPROFILE%\.codex\skills\ceremony-main-film-maker`，重新加载 Codex 后即可使用 `@ceremony-main-film-maker`。

## 依赖

- Python 3.10+
- Pillow 10+
- FFmpeg 与 ffprobe

不依赖任何其他 Skill，也不需要安装第三方 Skill。脚本只读扫描原素材。

## 安全边界

- 不移动、重命名或覆盖原素材；
- 不自动授予水印 `clean` 状态；
- 不把未核实事实写入画面；
- 不覆盖旧版本；
- 不把真实家庭信息、媒体、个人路径或凭据提交到仓库。

完整用法见 `SKILL.md` 和 `references/how-to-use.md`。

## 测试

```powershell
python -m unittest discover -s tests -v
```

## 许可证

MIT，见 `LICENSE`。