---
name: creatorhub-draft
description: >-
  在本地 CreatorHub（http://localhost:8000/#publish）上传视频或图文素材，创建单账号或跨平台矩阵群发的本地草稿记录（强制 save_as_draft=true，绝不入队或发布）。
  Use when the user asks to create publish drafts in CreatorHub, save a video or image set as a matrix batch draft, or add draft records to localhost:8000/#publish.
---

# CreatorHub 草稿创建（仅本地草稿，不发布）

将本地视频/图片和封面上传到本机 **CreatorHub**（默认 `http://localhost:8000`），创建单账号或跨平台矩阵群发记录，并**强制保存为本地草稿（`status="draft"`）**，绝不自动入队或对外发布。

## 安全红线

1. **只存草稿，绝不发布**：所有创建请求必须固定携带 `"save_as_draft": true`；禁止调用 `/api/publish/{tid}/enqueue` 或 `/api/publish/{tid}/run-now`。
2. **创建后必须二次核验**：脚本会自动查询 `GET /api/publish`，断言本次新建的全部任务 `status == "draft"`。
3. **不修改账号状态**：若某账号因登录失效（`invalid`）、未完成创作者授权（如小红书）或角色为 `crawler` 被跳过，直接向用户如实汇报，不擅自触发登录或切换状态。

## 执行脚本（纯 Python 3 标准库，无第三方依赖）

脚本位于本 skill 的 `scripts/create_draft.py`，支持环境变量 `CREATORHUB_BASE_URL`（默认 `http://localhost:8000`）。

### 1. 查看账号与当前草稿列表

```bash
# 查看矩阵账号列表（标注 active / invalid / crawler）
python3 scripts/create_draft.py accounts

# 查看当前 #publish 中的任务与草稿
python3 scripts/create_draft.py list
```

### 2. 创建跨平台矩阵群发草稿（最常用）

```bash
# 方式 A：自动选取全部 active 且非 crawler 账号
python3 scripts/create_draft.py create \
  --all-active \
  --media-type video \
  --media /abs/path/to/video.mp4 \
  --cover /abs/path/to/cover.png \
  --title "一句话标题" \
  --desc-file /abs/path/to/desc.txt \
  --topics "标签1 标签2 标签3" \
  --stagger-minutes 15

# 方式 B：按平台或账号 ID 精选，并加载分平台中英文文案覆盖
python3 scripts/create_draft.py create \
  --platforms douyin,kuaishou,bilibili,youtube,tiktok,instagram,twitter,facebook \
  --media-type video \
  --media /abs/path/to/video.mp4 \
  --cover /abs/path/to/cover.png \
  --overrides-json /abs/path/to/overrides.json \
  --stagger-minutes 15
```

### 3. 创建单账号草稿

```bash
python3 scripts/create_draft.py create \
  --account-id 1 \
  --media-type images \
  --media /abs/path/1.png --media /abs/path/2.png \
  --title "图文标题" \
  --desc "正文内容" \
  --topics "话题1 话题2"
```

### 4. 先演练不落库

任意 `create` 命令追加 `--dry-run`，会打印解析后的目标账号与完整 JSON 请求体，不上传文件、不写入数据库。

## 标准工作流

1. **探活与查账号**：先运行 `accounts`，确认 `http://localhost:8000` 在线并识别可用账号（区分国内中文平台与海外英文平台）。
2. **分平台准备文案**：
   - 国内平台（`douyin` / `xhs` / `kuaishou` / `shipinhao` / `bilibili`）：中文标题（小红书/抖音建议 ≤ 20 字，B 站可完整标题）、中文简介与空格分隔话题。
   - 海外平台（`tiktok` / `instagram` / `youtube` / `facebook` / `twitter`）：英文或双语标题/简介；`twitter` 标题留空并将正文控制在 280 字符内。
   - 多平台差异文案写入临时 `overrides.json` 通过 `--overrides-json` 传入（格式见 [reference.md](reference.md)）。
3. **执行创建并自动核验**：运行 `create`，确认输出中所有新建任务 `status=draft`，并向用户汇总：
   - 成功创建的任务 ID、平台、账号名与状态；
   - 被跳过的账号及原因（如未授权 / `invalid`）；
   - 查看入口：`http://localhost:8000/#publish`。

## 参考资料

- 完整接口协议、字段说明与 `overrides.json` 模板见 [reference.md](reference.md)。
