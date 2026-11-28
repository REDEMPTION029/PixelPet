# PixelPet v0.9.0 手动发布清单

2026-11-01 已只读核对现有仓库：[REDEMPTION029/PixelPet](https://github.com/REDEMPTION029/PixelPet)。仓库已存在，默认分支为 `main`；当前 latest 仍是 `v0.7.0`。本次只准备本地文件，由你手动发布，不需要重建仓库。

## 第一步：把源码更新到 main

推荐使用 `release/github-update-v0.9.0/`：里面只放相对于本次已核对远端 main 新增或变化的文件，已排除运行缓存、用户配置和旧构建。该文件夹内容是经过 Git blob SHA 比较得到的，清单见 `release/UPLOAD_MANIFEST-v0.9.0.md`。

1. 打开仓库首页 → Add file → Upload files。
2. 上传更新文件夹**里面的文件和目录**，保持相对路径。仓库根目录应直接看到 `README.md`、`pet.py`、`src/` 等，不要多套一层 `github-update-v0.9.0`。
3. 确认同名文件是替换原路径。例如新调度器应位于 `src/action_scheduler.py`，不能上传成根目录的 `action_scheduler.py`。
4. 提交说明可用：`Prepare PixelPet v0.9.0: settings preview, interaction recovery and scheduler`。
5. 如果页面要求新建分支，就提交到新分支并合并进 `main`，再创建 Release。

如果不使用增量目录，也可以上传 `release/github-upload-v0.9.0/` 中全部内容。这是完整的干净源码根目录，需要按清单分批；只上传一个源码 ZIP 不会让仓库出现可浏览的源码文件。

网页上传每批最多 100 个文件、单文件最多 25 MiB；大的源码 ZIP 应作为 Release 附件上传。分批时保留根目录结构，上传完成前不要创建版本标签。参见 [GitHub 官方上传说明](https://docs.github.com/en/repositories/working-with-files/managing-files/adding-a-file-to-a-repository)。

增量目录基于远端 `main` 的 `ae661068b8f634ee4544178ff4517e154fb2f035`。如果你在本次核对后又修改了远端文件，先查看差异，避免覆盖自己的新改动。可能需要移除的旧文件也会单独列在清单中，不要凭文件夹名称删除历史内容。

## 第二步：创建 v0.9.0 Release

源码提交完成后，打开 [新建 Release](https://github.com/REDEMPTION029/PixelPet/releases/new)，填写：

| 字段 | 内容 |
|---|---|
| Tag | `v0.9.0`，创建新的标签 |
| Target | 包含本轮全部源码提交的 `main`，不要指向旧版提交 |
| Release title | `PixelPet v0.9.0 — 设置预览、穿透找回与安静陪伴` |
| Description | 完整粘贴本地 `release/RELEASE_NOTES.md`；相同正文也在 `docs/更新记录-v0.9.0.md` |
| Pre-release | 本轮按正常更新发布时不勾选；如果你决定作为测试版，可勾选，并按测试版对外说明 |
| Latest | 正常发布时设为 latest，让下载入口更新到 v0.9.0；不要同时把它当作正式最新版和预发布版 |

将以下文件全部加到附件区，等上传完成后再点击 Publish release：

| 本地文件（都位于 release/） | 用途 |
|---|---|
| `PixelPet-v0.9.0-windows-x64.zip` | 推荐给使用者的运行包：EXE、说明、Python/PyInstaller 许可文本 |
| `PixelPet-v0.9.0.exe` | 单文件直接下载，方便已有用户升级 |
| `PixelPet-v0.9.0-source.zip` | 此次发布的完整源码/素材快照 |
| `SHA256SUMS.txt` | 核对上述三个文件 |

更新记录正文粘贴到描述框即可，不必额外当附件上传。`PixelPet-v0.9.0.sha256` 只校验 EXE，已有三文件版 `SHA256SUMS.txt` 时不必重复上传。旧 v0.7.0 Release 和旧标签保留，不要用 v0.9.0 文件替换旧附件。

GitHub 自动生成的 `Source code (zip/tar.gz)` 取决于标签指向的源码提交，所以必须先更新源码，再创建标签。发布界面和附件步骤见 [GitHub 官方 Release 说明](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository)。

## 第三步：更新仓库展示信息

本次核对时 About 的 description、website 和 topics 均为空，license 也未设置。建议填写：

| 信息 | 建议内容 / 操作 |
|---|---|
| Description / 简介 | `Windows 桌面伙伴：GPT 重绘动画、专注计时、穿透与找回，基于 Python + Win32，无需 Qt。` |
| Website | `https://github.com/REDEMPTION029/PixelPet/releases` |
| Topics | `desktop-pet`、`desktop-companion`、`windows`、`python`、`win32`、`pomodoro` |
| README | 上传本地最新版：版本 0.9.0、下载页、操作入口、更新记录和限制已同步 |
| 更新记录 | 新增根目录 `CHANGELOG.md` 和 `docs/更新记录-v0.9.0.md` |
| 开发计划 | 上传已勾选 P0 的 `PixelPet_候选开发计划(1).md` 与最新交付记录；P1/P2 保持待办 |
| Release | 标签、标题、附件和 latest 状态统一为这次的 v0.9.0 |
| License | 留待你选择；本次没有自动增加项目许可。运行包的 Python/PyInstaller 许可文本不代表你已为项目和人物素材选择了许可 |

仓库名称、默认分支和已有历史不需要为了本次更新而修改。Topics 和 Website 属于展示信息，不影响程序运行。

## 不要上传工作目录中的这些内容

- `runtime/`、`backups/`、`build/`、`__pycache__/`、`.pyc`。
- 用户的 `config.json`、`session.json`、日志、EXE 解包临时目录。
- 整个 `release/` 目录及其旧版本 EXE/ZIP、干净源码目录外层。
- `docs/cleanup_record.json` 和本机缓存位置记录。

源码用已经筛选过的 `github-update-v0.9.0` 或 `github-upload-v0.9.0` 内容；四个运行/源码附件只放到 Release。

## 发布后核对

- [ ] 仓库 main 的 README 显示 v0.9.0，新增调度器、P0 测试和更新记录可浏览。
- [ ] `v0.9.0` 标签指向刚更新的源码；不是旧 v0.7.0 提交。
- [ ] Release 有上述四个附件，正文没有把 P1/P2 计划描述为已完成。
- [ ] latest 下载入口指向本次正常发布的 v0.9.0。
- [ ] 下载运行包，校验 SHA256；先退出旧版，再运行新版。
- [ ] README 中的更新记录和源码链接可正常打开。

上传工作尚未由本工具执行；此清单与本地产物不代表 GitHub 已更新成功。
