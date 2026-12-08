# GitHub 发布

本仓库发布默认且必须是 **Private**。静态隐私扫描是发布门禁，不是隐私保证；扫描通过后仍须人工检查提交文件和历史。

## 1. 本地预检

1. 确认 Git 分支使用 `codex/` 前缀，工作区改动已经审阅。
2. 运行 `git diff --check`，确认无尾随空白或冲突标记。
3. 运行全量测试。
4. 运行隐私扫描。
5. 检查即将提交的文件和媒体清单。
6. 向用户汇报，并等待用户明确回复“可以发布”。

```powershell
python -m unittest discover -s tests -v
python scripts/privacy_scan.py --root .
git diff --check
git status --short
git ls-files
```

如使用本地拒绝词表，文件必须位于仓库外：

```powershell
python scripts/privacy_scan.py --root . --denylist "$env:USERPROFILE\.codex\privacy-denylist.txt"
```

仓库内出现 denylist 文件时，扫描器必须失败。不要靠 `.gitignore` 或暂不暂存来绕过该门禁。

## 2. 禁止进入仓库的内容

- 真实姓名、乳名、生日、体重、身高、家庭关系；
- 住址、医院、学校、工作单位或其他可识别信息；
- 家庭照片、视频、音频、封面、成片和商业字体；
- 机器相关的真实目录路径、账号名和会话信息；
- GitHub 或个人访问凭据、私钥、环境凭据文件；
- 来源不明音乐、未经授权的字体或模板；
- 仓库内 denylist 文件与本地测试密钥。

示例和测试只能使用“示例家庭”“示例宝宝”、合成图片和明确的占位目录，例如 `E:/example/source`。

## 3. 创建 Private 仓库

仅在用户明确授权后执行。若 GitHub CLI 已安装并登录：

```powershell
gh auth status
gh repo create ceremony-main-film-maker --private --source . --remote origin --push
gh repo view --json nameWithOwner,visibility,url
```

若使用 GitHub 网页，创建页必须设置为：

```text
Repository name: ceremony-main-film-maker
Visibility: Private
Initialize with README: No
Add .gitignore: No
License: No
```

然后添加远端并推送当前分支：

```powershell
git remote add origin REPOSITORY_URL
git push -u origin HEAD
```

## 4. 发布后复核

```powershell
gh repo view --json nameWithOwner,visibility,url
git remote -v
git ls-files
git status --short
```

必须确认：

- 远端 visibility 为 `PRIVATE`；
- 远端文件与本地审阅清单一致；
- 无媒体、真实路径、凭据或仓库内 denylist；
- 安装副本与仓库内容一致；
- 若仓库需要转为公开，必须停止并另取用户明确授权。
