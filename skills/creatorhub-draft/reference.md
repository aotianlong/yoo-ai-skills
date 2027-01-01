# CreatorHub 草稿 API 与参数参考

默认服务地址：`http://localhost:8000`（前端发布页：`http://localhost:8000/#publish`）。

## 相关 HTTP 接口

| 方法与路径 | 用途 | 备注 |
| --- | --- | --- |
| `GET /api/matrix/accounts` | 获取全部矩阵账号 | 含 `id`、`platform`、`nickname`、`status`、`account_role` |
| `GET /api/publish` | 查询现有发布与草稿任务 | 用于创建后二次核验全部为 `status="draft"` |
| `POST /api/publish/upload` | 上传本地视频/图片/封面 | `multipart/form-data`，字段名 `files`，返回 `{"files": [{"path": "data/uploads/...", "name": "..."}]}` |
| `POST /api/matrix/publish-batch` | 批量创建矩阵群发记录 | 必须设置 `"save_as_draft": true` 以落库为本地草稿 |
| `POST /api/publish` | 创建单账号发布记录 | 必须设置 `"save_as_draft": true` 以落库为本地草稿 |

> 本 skill 严禁调用 `POST /api/publish/{tid}/enqueue` 或 `POST /api/publish/{tid}/run-now`。

## 支持平台标识

- 国内平台：`douyin`、`xhs`、`kuaishou`、`shipinhao`、`bilibili`
- 海外平台：`tiktok`、`instagram`、`twitter`、`youtube`、`facebook`

## `overrides.json` 结构示例

传入 `--overrides-json` 时，支持直接传入 `platform_overrides` 字典（key 为平台名）：

```json
{
  "douyin": {
    "title": "一句话让AI用代码做电影感宣传片",
    "desc": "中文简介……",
    "topics": "GitHub开源 AI工具 独立开发者"
  },
  "bilibili": {
    "title": "GitHub开源神器：一句话让 AI 用代码做电影感产品宣传片",
    "desc": "中文简介……",
    "topics": "GitHub开源 AI工具 Remotion",
    "bili_options": {}
  },
  "youtube": {
    "title": "Turn Real UI Into Cinematic Promo Videos With Code",
    "desc": "English description...",
    "topics": "opensource AI devtools",
    "visibility": "public",
    "yt_options": {}
  },
  "twitter": {
    "title": "",
    "desc": "Concise post under 280 chars with URL",
    "topics": "opensource AI"
  }
}
```

每个平台覆盖项支持的字段（对应 CreatorHub `MatrixPublishOverrideIn`）：
- `title`、`desc`、`topics`、`cover_path`、`visibility`（`public` / `friends` / `private`，YouTube 额外支持 `unlisted`）
- 平台扩展选项：`bili_options`、`ig_options`、`tw_options`、`fb_options`、`yt_options`

## 常见跳过原因

- **账号状态 `invalid`**：Cookie 已失效，需在 CreatorHub 账号管理页重新登录。
- **小红书提示「未完成创作者授权」**：仅有读取 Cookie，缺少创作服务平台 Cookie，需在 CreatorHub 补登创作者后台。
- **账号角色 `crawler`**：仅采集号禁止创建发布任务。
- **媒体校验失败**：例如 `media_type=video` 时传入非视频文件，或图片数量超过平台上限（Twitter ≤ 4、Instagram ≤ 10、Facebook ≤ 20）。
