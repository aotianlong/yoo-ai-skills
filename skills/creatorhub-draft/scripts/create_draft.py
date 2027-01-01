#!/usr/bin/env python3
"""CreatorHub 本地草稿创建 CLI（仅保存为 status="draft"，绝不入队或发布）。

纯 Python 3 标准库实现，无任何第三方依赖。
"""

from __future__ import annotations

import argparse
import http.client
import json
import mimetypes
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

DEFAULT_BASE_URL = os.environ.get("CREATORHUB_BASE_URL", "http://localhost:8000").rstrip("/")


def _http_json(
    method: str,
    base_url: str,
    path: str,
    payload: dict[str, Any] | None = None,
    timeout: int = 60,
) -> Any:
    url = f"{base_url.rstrip('/')}{path}"
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise SystemExit(f"[HTTP {exc.code}] {method} {url}\n{body}") from exc
    except urllib.error.URLError as exc:
        raise SystemExit(f"[连接失败] 无法访问 {url}：{exc.reason}（请确认 CreatorHub 已启动）") from exc


def _upload_files(base_url: str, file_paths: list[Path], timeout: int = 300) -> list[str]:
    """流式 multipart/form-data 上传到 POST /api/publish/upload，返回 CreatorHub 内部路径列表。"""
    parsed = urllib.parse.urlsplit(base_url)
    host = parsed.hostname or "localhost"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection

    boundary = f"----CreatorHubDraft{uuid.uuid4().hex}"
    parts_meta: list[tuple[bytes, Path, bytes]] = []
    total_len = 0
    for fp in file_paths:
        if not fp.is_file():
            raise SystemExit(f"[错误] 文件不存在: {fp}")
        ctype = mimetypes.guess_type(fp.name)[0] or "application/octet-stream"
        safe_name = fp.name.replace('"', "_")
        head = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="files"; filename="{safe_name}"\r\n'
            f"Content-Type: {ctype}\r\n\r\n"
        ).encode("utf-8")
        tail = b"\r\n"
        total_len += len(head) + fp.stat().st_size + len(tail)
        parts_meta.append((head, fp, tail))

    closing = f"--{boundary}--\r\n".encode("utf-8")
    total_len += len(closing)

    conn = conn_cls(host, port, timeout=timeout)
    try:
        conn.putrequest("POST", "/api/publish/upload")
        conn.putheader("Content-Type", f"multipart/form-data; boundary={boundary}")
        conn.putheader("Content-Length", str(total_len))
        conn.putheader("Accept", "application/json")
        conn.endheaders()

        for head, fp, tail in parts_meta:
            conn.send(head)
            with fp.open("rb") as fh:
                while chunk := fh.read(1 << 20):
                    conn.send(chunk)
            conn.send(tail)
        conn.send(closing)

        resp = conn.getresponse()
        body = resp.read().decode("utf-8", errors="replace")
        if resp.status >= 400:
            raise SystemExit(f"[HTTP {resp.status}] POST {base_url}/api/publish/upload\n{body}")
        data = json.loads(body)
        uploaded = [item["path"] for item in (data.get("files") or []) if item.get("path")]
        if len(uploaded) != len(file_paths):
            raise SystemExit(f"[错误] 上传返回路径数量不匹配: {data}")
        return uploaded
    finally:
        conn.close()


def _fetch_accounts(base_url: str) -> list[dict[str, Any]]:
    data = _http_json("GET", base_url, "/api/matrix/accounts")
    if isinstance(data, list):
        return data
    return list(data.get("accounts") or data.get("items") or [])


def _fetch_tasks(base_url: str) -> list[dict[str, Any]]:
    data = _http_json("GET", base_url, "/api/publish")
    if isinstance(data, list):
        return data
    return list(data.get("items") or data.get("tasks") or [])


def cmd_accounts(args: argparse.Namespace) -> int:
    accounts = _fetch_accounts(args.base_url)
    if args.json:
        print(json.dumps(accounts, ensure_ascii=False, indent=2))
        return 0
    if not accounts:
        print("未找到任何矩阵账号。")
        return 0
    print(f"{'ID':>4}  {'平台':<12}  {'状态':<8}  {'角色':<8}  昵称")
    print("-" * 60)
    for acc in accounts:
        aid = acc.get("id", "")
        plat = str(acc.get("platform") or "")
        st = str(acc.get("status") or "")
        role = str(acc.get("account_role") or "hybrid")
        nick = str(acc.get("nickname") or acc.get("name") or acc.get("username") or "")
        print(f"{aid:>4}  {plat:<12}  {st:<8}  {role:<8}  {nick}")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    tasks = _fetch_tasks(args.base_url)
    if args.json:
        print(json.dumps(tasks, ensure_ascii=False, indent=2))
        return 0
    if not tasks:
        print("当前没有任何发布或草稿记录。")
        return 0
    print(f"{'ID':>4}  {'状态':<10}  {'平台':<10}  {'账号ID':>6}  {'类型':<6}  标题")
    print("-" * 76)
    for t in tasks:
        print(
            f"{t.get('id', ''):>4}  {str(t.get('status') or ''):<10}  "
            f"{str(t.get('platform') or ''):<10}  {str(t.get('account_id') or ''):>6}  "
            f"{str(t.get('media_type') or ''):<6}  {str(t.get('title') or '')[:36]}"
        )
    return 0


def _resolve_target_accounts(args: argparse.Namespace, accounts: list[dict[str, Any]]) -> tuple[bool, list[int]]:
    """返回 (is_single_mode, ordered_account_ids)。"""
    if args.account_id is not None:
        return True, [int(args.account_id)]

    if args.account_ids:
        ids = [int(x.strip()) for x in args.account_ids.split(",") if x.strip()]
        return False, list(dict.fromkeys(ids))

    if args.platforms:
        wanted = {p.strip().lower() for p in args.platforms.split(",") if p.strip()}
        ids = [
            int(a["id"])
            for a in accounts
            if str(a.get("platform") or "").lower() in wanted
            and str(a.get("status") or "").lower() != "invalid"
            and str(a.get("account_role") or "hybrid").lower() != "crawler"
        ]
        return False, ids

    if args.all_active:
        ids = [
            int(a["id"])
            for a in accounts
            if str(a.get("status") or "").lower() == "active"
            and str(a.get("account_role") or "hybrid").lower() != "crawler"
        ]
        return False, ids

    raise SystemExit("[参数错误] 请指定 --all-active、--platforms、--account-ids 或 --account-id 之一。")


def cmd_create(args: argparse.Namespace) -> int:
    accounts = _fetch_accounts(args.base_url)
    is_single, target_ids = _resolve_target_accounts(args, accounts)
    if not target_ids:
        raise SystemExit("[错误] 未匹配到任何可用账号，请先运行 `accounts` 检查账号状态。")

    desc = args.desc or ""
    if args.desc_file:
        desc = Path(args.desc_file).read_text(encoding="utf-8").strip()

    overrides: dict[str, Any] = {}
    if args.overrides_json:
        raw_ov = json.loads(Path(args.overrides_json).read_text(encoding="utf-8"))
        if not isinstance(raw_ov, dict):
            raise SystemExit("[错误] --overrides-json 顶层必须是 JSON 对象（以平台名为 key）。")
        overrides = raw_ov

    media_files = [Path(p).expanduser().resolve() for p in (args.media or [])]
    cover_file = Path(args.cover).expanduser().resolve() if args.cover else None

    if args.dry_run:
        acc_map = {int(a["id"]): a for a in accounts if "id" in a}
        preview = {
            "mode": "single (/api/publish)" if is_single else "matrix (/api/matrix/publish-batch)",
            "save_as_draft": True,
            "target_accounts": [
                {
                    "id": aid,
                    "platform": acc_map.get(aid, {}).get("platform"),
                    "nickname": acc_map.get(aid, {}).get("nickname"),
                    "status": acc_map.get(aid, {}).get("status"),
                }
                for aid in target_ids
            ],
            "media_type": args.media_type,
            "media_files": [str(p) for p in media_files],
            "cover_file": str(cover_file) if cover_file else "",
            "title": args.title,
            "desc": desc,
            "topics": args.topics,
            "stagger_minutes": args.stagger_minutes,
            "platform_overrides_keys": list(overrides.keys()),
        }
        print(json.dumps(preview, ensure_ascii=False, indent=2))
        return 0

    media_paths = _upload_files(args.base_url, media_files) if media_files else []
    cover_path = _upload_files(args.base_url, [cover_file])[0] if cover_file else ""

    created_ids: list[int] = []
    if is_single:
        payload: dict[str, Any] = {
            "account_id": target_ids[0],
            "media_type": args.media_type,
            "media_paths": media_paths,
            "cover_path": cover_path,
            "publish_action": "publish",
            "save_as_draft": True,  # 安全红线：强制本地草稿
            "title": args.title,
            "desc": desc,
            "topics": args.topics,
            "location": args.location,
            "visibility": args.visibility,
        }
        res = _http_json("POST", args.base_url, "/api/publish", payload)
        tid = res.get("id")
        if tid is not None:
            created_ids.append(int(tid))
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        payload = {
            "account_ids": target_ids,
            "media_type": args.media_type,
            "media_paths": media_paths,
            "cover_path": cover_path,
            "publish_action": "publish",
            "save_as_draft": True,  # 安全红线：强制本地草稿
            "title": args.title,
            "desc": desc,
            "topics": args.topics,
            "location": args.location,
            "stagger_minutes": args.stagger_minutes,
            "platform_overrides": overrides,
        }
        res = _http_json("POST", args.base_url, "/api/matrix/publish-batch", payload)
        for t in res.get("tasks") or []:
            if t.get("id") is not None:
                created_ids.append(int(t["id"]))
        print(
            f"[ok] created={res.get('created_count', 0)} skipped={res.get('skipped_count', 0)}",
            flush=True,
        )
        for t in res.get("tasks") or []:
            print(
                f"  - task #{t['id']} | {t.get('platform', ''):<10} | account={t.get('account_id')} | "
                f"status={t.get('status')} | title={str(t.get('title') or '')[:32]}"
            )
        if res.get("skipped"):
            print("[skipped]")
            for sk in res["skipped"]:
                print(
                    f"  - account={sk.get('account_id')} ({sk.get('platform')} / {sk.get('account_name')}): "
                    f"{sk.get('reason')}"
                )

    # 二次校验：确认所有新建记录状态均为 draft
    all_tasks = _fetch_tasks(args.base_url)
    by_id = {int(t["id"]): t for t in all_tasks if t.get("id") is not None}
    bad = [
        (tid, by_id.get(tid, {}).get("status"))
        for tid in created_ids
        if by_id.get(tid, {}).get("status") != "draft"
    ]
    if bad:
        raise SystemExit(f"[安全告警] 检测到非 draft 状态任务: {bad}")
    print(f"[verified] {len(created_ids)} draft(s) confirmed at {args.base_url}/#publish (all status='draft')")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="CreatorHub 本地草稿创建工具（强制 save_as_draft=true，绝不触发发布）"
    )
    p.add_argument("--base-url", default=DEFAULT_BASE_URL, help=f"CreatorHub 地址（默认 {DEFAULT_BASE_URL}）")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_acc = sub.add_parser("accounts", help="列出 CreatorHub 矩阵账号")
    p_acc.add_argument("--json", action="store_true", help="输出原始 JSON")
    p_acc.set_defaults(func=cmd_accounts)

    p_list = sub.add_parser("list", help="列出现有发布/草稿任务")
    p_list.add_argument("--json", action="store_true", help="输出原始 JSON")
    p_list.set_defaults(func=cmd_list)

    p_create = sub.add_parser("create", help="上传素材并创建本地草稿（绝不发布）")
    target = p_create.add_mutually_exclusive_group(required=True)
    target.add_argument("--all-active", action="store_true", help="全部 active 且非 crawler 账号（矩阵群发草稿）")
    target.add_argument("--platforms", help="按逗号分隔平台名筛选可用账号，如 douyin,bilibili,youtube")
    target.add_argument("--account-ids", help="按逗号分隔账号 ID（矩阵群发草稿），如 1,3,6")
    target.add_argument("--account-id", type=int, help="单个账号 ID（单条草稿）")

    p_create.add_argument("--media-type", choices=["video", "images"], default="video")
    p_create.add_argument("--media", action="append", default=[], help="媒体文件路径（图文可重复传入）")
    p_create.add_argument("--cover", default="", help="可选自定义封面图路径（JPG/PNG/WEBP）")
    p_create.add_argument("--title", default="", help="默认标题")
    p_create.add_argument("--desc", default="", help="默认正文描述")
    p_create.add_argument("--desc-file", default="", help="从文件读取默认正文描述")
    p_create.add_argument("--topics", default="", help="空格分隔话题标签")
    p_create.add_argument("--location", default="", help="可选位置 POI（如视频号）")
    p_create.add_argument("--visibility", default="public", help="可见性：public/friends/private")
    p_create.add_argument("--stagger-minutes", type=int, default=15, help="矩阵错峰分钟数（默认 15）")
    p_create.add_argument("--overrides-json", default="", help="分平台文案覆盖 JSON 文件路径")
    p_create.add_argument("--dry-run", action="store_true", help="仅打印演练计划，不上传不写库")
    p_create.set_defaults(func=cmd_create)

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
