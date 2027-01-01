---
name: blog-to-x
description: >-
  Fetch yoo-blog posts (or local Markdown files), convert them to X Articles
  rich-text payloads with compressed cover and inline images, and publish
  full-length articles to X (x.com/compose/articles) using a Playwright browser
  session piped in-memory from CreatorHub on ubuntu.local. Use when the user asks
  to publish blog posts to X, cross-post yoo-blog articles as X Articles long-form
  posts, or convert Markdown blogs into X Articles.
---

# Blog to X Articles

将 `yoo-blog`（`https://blog.yoo.im`）或本地 Markdown 文章转换为结构化富文本（保留标题、列表、代码块、引用、原文链接与表格数据），自动下载并压缩图片至 `< 5 MB`，通过本机 Chrome Playwright 复用 `ubuntu.local` CreatorHub 中已登录的 X 会话发布为 **X Articles 完整长文章**。

## 前置依赖

- 本机：Python 3、`node`（全局 `playwright`，如 `NODE_PATH=/opt/homebrew/lib/node_modules`）、Google Chrome、`sips`（macOS 自带，Linux 需 `ffmpeg`）。
- 远端：SSH 可直连 `ubuntu.local`，且远端 CreatorHub 数据库（`/mnt/2T/apps/creatorhub/data/creatorhub.db`）已有 `status='active'` 的 `twitter` 账号（具备 X Basic / Premium 的 Articles 写入权限）。

## 安全守则

1. **发前必确认**：先列出博客列表，向用户确认待发布的篇目（slug/篇数）及目标 X 账号 handle，未经确认不批量外发。
2. **先探测权限**：首次或换号时必须先运行 `--mode probe`，确认账号具备 `Write` 入口；若账号无 X Articles 权限，停下并与用户确认改发 Thread 推文串。
3. **首篇先预览再发布**：批量发布前必须先对第 1 篇执行 `--mode preview` 并查看生成的截图，确认排版、标题、正文无截断后再执行 `publish`。
4. **Cookie 只驻留内存**：通过 `ssh ubuntu.local` 只读查询 `storage_state` 并经 `stdin` 管道传入 Node 进程，**严禁**在本机落盘保存 Cookie 文件。
5. **不绕过风控与验证码**：遇到 `/account/access`、登录跳转或验证码拦截时立即中止，交由用户在 CreatorHub 重新登录后重试。

## 标准工作流

以下脚本路径均相对于本技能目录（已同步时为 `~/.agents/skills/blog-to-x/scripts/`）：

### 1. 列出博客并准备富文本与媒体

```bash
# 查看 yoo-blog 已发布博客列表
python3 scripts/fetch_and_prepare.py list

# 按 slug（或 --latest N / --all）拉取并生成 /tmp/blog-to-x/articles.json
python3 scripts/fetch_and_prepare.py prepare --all --out-dir /tmp/blog-to-x

# 或从本地 Markdown 准备
python3 scripts/fetch_and_prepare.py prepare \
  --markdown-file /path/to/post.md \
  --title "文章标题" \
  --url "https://blog.yoo.im/blogs/example" \
  --cover /path/to/cover.png \
  --out-dir /tmp/blog-to-x
```

### 2. 探测远端 X 账号与 Articles 权限（只读）

```bash
ssh ubuntu.local '/mnt/2T/apps/creatorhub/.venv/bin/python -c "
import sqlite3, json
conn = sqlite3.connect(\"file:/mnt/2T/apps/creatorhub/data/creatorhub.db?mode=ro\", uri=True)
row = conn.execute(\"SELECT id, sec_uid, storage_state, creator_storage_state, ua FROM douyinaccount WHERE platform=\\\"twitter\\\" AND status=\\\"active\\\" ORDER BY id DESC LIMIT 1\").fetchone()
conn.close()
assert row, \"No active twitter account found\"
print(json.dumps({\"id\": row[0], \"handle\": row[1], \"state\": json.loads(row[3] or row[2]), \"ua\": row[4]}))
"' | NODE_PATH=/opt/homebrew/lib/node_modules node scripts/publish_x_articles.cjs \
  --mode probe --out-dir /tmp/blog-to-x
```

若有多条活跃 Twitter 账号，在 SQL `WHERE` 中显式指定 `id=<N>` 或 `sec_uid='...'`。

### 3. 试填第 1 篇草稿并截图预览

```bash
<上述 ssh 只读导出命令> | NODE_PATH=/opt/homebrew/lib/node_modules node scripts/publish_x_articles.cjs \
  --mode preview --index 1 --out-dir /tmp/blog-to-x
```

查看输出中的 `DRAFT_URL` 与 `/tmp/blog-to-x/article1_preview.png`，确认标题、正文长度与排版无误。

### 4. 发布第 1 篇，再错峰批量发布其余篇目

```bash
# 复用第 3 步生成的草稿 URL 发布第 1 篇
<上述 ssh 只读导出命令> | NODE_PATH=/opt/homebrew/lib/node_modules node scripts/publish_x_articles.cjs \
  --mode publish --index 1 --draft-url "<DRAFT_URL>" --out-dir /tmp/blog-to-x

# 第 1 篇成功后，依次发布第 2..N 篇（默认间隔 30 秒）
<上述 ssh 只读导出命令> | NODE_PATH=/opt/homebrew/lib/node_modules node scripts/publish_x_articles.cjs \
  --mode publish-batch --indices 2,3,4,5 --delay 30 --out-dir /tmp/blog-to-x
```

### 5. 核验已发布列表并清理临时目录

```bash
<上述 ssh 只读导出命令> | NODE_PATH=/opt/homebrew/lib/node_modules node scripts/publish_x_articles.cjs \
  --mode list-published --out-dir /tmp/blog-to-x

rm -rf /tmp/blog-to-x
```

## 参考资料

- X Articles 编辑器 DOM 选择器、Draft.js 粘贴与内嵌图片上传时序、以及 `ubuntu.local` 网卡抖动与短推回退说明见 [reference.md](reference.md)。
