# Blog to X Articles 参考与排障

## X Articles 编辑器 DOM 选择器

| 元素 | 选择器 | 说明 |
| --- | --- | --- |
| 新建文章入口 | `button[aria-label="create"], [data-testid="empty_state_button_text"]` | 点击后跳转到 `/compose/articles/edit/<id>` |
| 标题输入框 | `textarea[placeholder="Add a title"]` | 必填，未填时 `Publish` 按钮禁用 |
| 正文编辑区 | `div[data-testid="composer"][role="textbox"]` | Draft.js 富文本编辑器 |
| 封面上传控件 | `input[type="file"][data-testid="fileInput"]` | 上传后可能弹出裁剪框，点击 `[data-testid="applyButton"]` 或 `div[role="dialog"] button:has-text("Apply")` |
| 插入媒体菜单 | `button[aria-label="Add Media"]`（文本 `Insert`） | 菜单项含 `Media` / `GIF` / `Posts` / `Link preview` / `Divider` / `Code` / `LaTeX` / `Table` |
| 内嵌图片上传 | `[role="menuitem"]:has-text("Media")` → `[role="dialog"] input[type="file"]` | 不会触发原生 `filechooser`，而是打开弹窗内嵌 `<input type="file">` |
| 发布按钮 | `button:has-text("Publish")` | 首次点击打开 `Publish Article` 确认弹窗，再点弹窗内最终 `Publish` |
| 推广弹窗关闭 | `button:has-text("Maybe Later")` | 发布成功后弹出 `Try Boosting this post!`，批量发布需关闭 |
| 标签页 | `a[role="tab"]:has-text("Drafts")` / `Published` | 用于核验已发布列表与残留草稿 |

## 格式转换与媒体约束

1. **单张图片上限 5 MB**：`fetch_and_prepare.py` 会在体积 `>= 4.5 MB` 时自动用 `sips`（macOS）或 `ffmpeg` 转为 JPEG（quality 90→80→70）。
2. **JWT 附件链接兜底**：旧博客 Markdown 中若含 `/api/v1/attachments/<jwt>/blob`，脚本会解码 JWT `sub` 中的 `Attachment:<uuid>` 并重写为稳定的 `/api/v1/attachments/by-id/<uuid>/blob`。
3. **不支持原生表格**：X Articles 编辑器对粘贴的 HTML `<table>` 兼容性差，脚本会将 Markdown 表格转为 `<ul><li><strong>首列</strong> — 列名: 值 ｜ ...</li></ul>`，完整保留所有数据。
4. **音频与视频**：X Articles 不支持 `<audio>`，脚本在含音频的博客顶部与对应段落附上原博客链接提示交互试听；`![video:...](...)` 同样保留原博客在线播放链接，并将博客封面图设为 Article 封面。
5. **内嵌图片上传等待**：选定内嵌图片后，编辑器顶部会出现 `Cancel upload` 进度条并用 `[data-testid="mask"]` 锁定编辑区，必须轮询等待 `Cancel upload`、`[data-testid="mask"]` 与 `[role="dialog"]` 全部消失后再移动光标继续粘贴下段正文。

## 常见故障排查

### 1. 在 `ubuntu.local` 上直接运行 Chromium 报 `net::ERR_NETWORK_CHANGED`
- **根因**：`ubuntu.local` 宿主机上的 Docker 网桥持续创建/销毁 `veth` 虚拟网卡，触发 Linux Chromium 网络栈重置，导致 X 的 GraphQL 请求中断。
- **解法**：不要在 `ubuntu.local` 本机跑 Chromium；由 Mac 本机运行 Playwright + Chrome，通过 `ssh ubuntu.local` 只读提取数据库中的 `storage_state` 经 `stdin` 管道传入内存执行。

### 2. 账号无 X Articles 权限
- `probe` 模式若未检测到 `Write` 入口或跳转到 `/i/premium_sign_up`，说明该 X 账号未开通 X Basic / Premium。
- 此时应停止并向用户确认，改走短推（≤280 加权字符，可调用 `creatorhub-draft` skill 落库或经 CreatorHub 发布）或将长文拆分为推文串（Thread）。

### 3. 草稿半途失败需要重填
- 传入 `--draft-url "https://x.com/compose/articles/edit/<id>" --refill true`：脚本会自动跳过已存在的顶部封面图（检查非 `composer` 内的 `pbs.twimg.com/media` 图片），清空正文区后重新分段粘贴与插图。
