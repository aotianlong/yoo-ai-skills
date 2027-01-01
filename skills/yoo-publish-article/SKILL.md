---
name: yoo-publish-article
description: >-
  在 yoo-robots 仓库用 ./yoo CLI 把 Markdown 文章发布到线上：`./yoo article create` 建文章内容包，
  `./yoo publish enqueue --source-type article --platform blog --mode auto` 入统一发布队列（blog 走 API 直连到
  www.aotianlong.com 博客），轮询 `./yoo publish show` 取 published_url，失败用 `./yoo publish retry <job_id>` 重试。
  Use when the user asks to publish an article/post 发布文章 via ./yoo CLI, enqueue an article to the yoo-robots
  publish queue, publish a Markdown draft to 我的博客 (blog platform), or debug/retry a failed ./yoo publish job.
---

# 用 ./yoo CLI 发布文章到线上

在 **yoo-robots 仓库根目录** 执行 `./yoo`（Click CLI，走远端生产 API `https://robots-api.yoo.im/api/v1`）。
核心链路：建文章内容包 → 入统一发布队列 → 轮询状态拿到博客链接；不涉及浏览器和发布账号。

## 前置检查

1. 在仓库根目录执行，确认已登录（令牌文件 `.yoo-oauth-token.json`，可用 `./yoo client login` 重新登录）。
2. 每次调用都会在 **stderr** 打印 `UserWarning: The value of SECRET_KEY is "changethis"`，忽略即可；解析 JSON 用 `2>/dev/null`。
3. 平台选择：`blog`（「我的博客」→ `https://www.aotianlong.com/blogs/<slug>`）是 **API 直连**，无需发布账号或浏览器，
   只支持 `content_type=article`。其它平台（toutiao/weibo/xiaohongshu/twitter）依赖发布账号 + 浏览器，
   生产默认没有可用账号；zhihu/wechat 尚未实现。**除非用户明确要求且有账号，默认发 `blog`。**

## 标准流程

### 1. 写 Markdown 草稿并创建文章

正文不需要写 H1 标题（发布时若首个 H1 与 title 相同会自动去掉）；`--summary` 会被截到 500 字；`--tag` 会作为 hashtag。

```bash
./yoo article create \
  --title "文章标题" \
  --summary "一句话摘要" \
  --content-file /tmp/draft.md \
  --content-type article \
  --content-format markdown \
  --tag 标签1 --tag 标签2
```

输出是一大段文章 JSON，**记下 `id`**（即 `<ARTICLE_ID>`）。编辑已有文章用 `./yoo article update ...`，
查看用 `./yoo article show <ARTICLE_ID>`，列表用 `./yoo article list`。

### 2. 入统一发布队列（API 直连自动发布）

```bash
./yoo publish enqueue \
  --source-type article \
  --source-id <ARTICLE_ID> \
  --platform blog \
  --mode auto
```

- `--mode auto` 必须显式指定（默认 `manual`，会停在 `manual_pending` 等人工 `claim/sau` 流程）。
- 生产 `PUBLISH_AUTO_DISPATCH=false`，但 `blog` 是 API 平台，强制 `channel=api`，仍会立即自动派发。
- 输出里取 `item.id`（队列条目，`<ITEM_ID>`）和 `targets[0].id`（子任务 job id，`<JOB_ID>`）。
- 只查看不入队可用 `./yoo publish-queue preview-queue-source --source-type article --source-id <ARTICLE_ID>`。

### 3. 轮询状态

`./yoo publish show <ITEM_ID>` 会返回完整内容快照（很长），用 Python 只抽关键字段：

```bash
./yoo publish show <ITEM_ID> 2>/dev/null | python3 -c "
import sys, json
d = json.load(sys.stdin)
t = d['targets'][0]
print('aggregate:', d['aggregate_state'])
print({k: t[k] for k in ['state', 'attempts', 'published_url', 'platform_post_id', 'error', 'finished_at']})
"
```

其它查询：`./yoo publish items --state failed`、`./yoo publish items --platform blog --limit 20`。
需要事件时间线时用 `./yoo publish-queue list-queue-item-logs --item-id <ITEM_ID>`。

成功标志：`aggregate_state == "done"`，`targets[0].state == "done"`，`published_url` 为
`https://www.aotianlong.com/blogs/<slug>`。**发布后用 curl 确认链接 200**：

```bash
curl -sS -o /dev/null -w 'http=%{http_code}\n' --max-time 15 '<published_url>'
```

### 4. 失败重试

队列子任务失败时**不要重新创建文章**，直接重试同一个 job（失败/待人工子任务 → 重新入队并立即派发）：

```bash
./yoo publish retry <JOB_ID>    # JOB_ID 就是 targets[0].id
# 等几秒后回到第 3 步轮询
```

每次 retry 后 `attempts` 可能仍显示 1（人工重试不算自动重试计数），以 `state`/`finished_at` 为准。

## 常见失败与判断

### `无法连接博客 API（https://blog-api.aotianlong.com/api/v1）: All connection attempts failed`

- **含义**：生产后端（Celery publish worker，部署在 `172.239.72.25`）连不上博客 API（Cloudflare 后面的
  yoo-cf-blog），属于**服务器出网问题**，不是文章、Key 或 URL 配置问题。
- **验证先后**（只读）：
  1. 本机 `curl -sS -o /dev/null -w '%{http_code}\n' https://blog-api.aotianlong.com/api/v1/blogs/`（返回 200/3xx 说明 API 正常）；
  2. `ssh ubuntu.local "curl ... "` 同样 200，说明不是全局故障；
  3. 生产 SSH `172.239.72.25:22` 可能直接关闭（源站被拒），别在服务器上乱改，等出网恢复即可。
- **处理**：隔几十秒到几分钟 `./yoo publish retry <JOB_ID>` 重试几次；恢复后同一 job 直接 `done`，
  文章和队列条目可复用。文章已建好、文章 ID 不会变，汇报时说清楚「文章已创建 + 发布重试中 + 失败原因」。

### `博客 API 拒绝发布（HTTP 4xx）`

- 401/403：服务端 `blog_api_key` 配置问题（后台设置「我的博客」或 `BLOG_API_KEY` 环境变量）。
- slug 冲突：`publish_to_blog` 会自动比对标题+正文，内容相同视为幂等直接复用已有链接；不同则自动加随机后缀重试。
- 未配置 API Key / API 地址时报 `PublishPreconditionError`，属于可重试失败。

### 不要混淆两个博客

- 本 skill 的 `blog` 平台 = **我的博客**（`www.aotianlong.com`，代码在 `yoo-cf-blog`）。
- `yoo-blog`（`blog.yoo.im` / `blog-api.yoo.im`）是另一个博客，发布用 `/Users/aotianlong/.claude/skills/yoo-blog-publish`。

## 备选发布路径（不走队列）

```bash
./yoo article publish <ARTICLE_ID> --platform blog
# 返回 task_id；随后查发布记录：
./yoo articles list-article-publish-records --id <ARTICLE_ID>
```

该路径会另外生成一条 `ArticlePublishRecord`（Celery `publish_article_to_platforms_task`），与队列条目互不复用；
同一篇文章两条路径都试过会出现多条记录。**优先使用队列路径**，队列路径便于看状态、日志和重试。

## 注意

- 发布即对外可见（博客 `status=published`），发布前向用户确认标题/正文/摘要/标签。
- 文章标题里的数字/英文会生成 slug；中文标题会变成拼音 slug。封面可选，缺封面也能发布。
- 所有统计数字、链接等事实以命令输出为准，不要编造；输出里包含完整的正文快照，注意别把大段 JSON 当回复贴给用户。
