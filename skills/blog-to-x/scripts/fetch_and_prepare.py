#!/usr/bin/env python3
"""Fetch yoo-blog posts (or local Markdown) and prepare X Articles payloads + compressed media."""
from __future__ import annotations

import argparse
import base64
import html
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_API_BASE = os.environ.get("YOO_BLOG_API_BASE", "https://blog-api.yoo.im").rstrip("/")
DEFAULT_WEB_BASE = os.environ.get("YOO_BLOG_WEB_BASE", "https://blog.yoo.im").rstrip("/")
MAX_IMAGE_BYTES = 4_500_000  # Keep safely under X's 5 MB per-image limit


def fetch_json(url: str, timeout: int = 20) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": "blog-to-x/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def normalize_attachment_url(raw_url: str, api_base: str) -> str:
    s = raw_url.strip()
    if s.startswith("attachment:"):
        uid = s.split("attachment:", 1)[1].strip()
        return f"{api_base}/api/v1/attachments/by-id/{uid}/blob"
    m = re.search(r"/api/v1/attachments/(eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)/blob", s)
    if m:
        try:
            payload_b64 = m.group(1).split(".")[1]
            payload_b64 += "=" * (-len(payload_b64) % 4)
            payload = json.loads(base64.urlsafe_b64decode(payload_b64).decode("utf-8"))
            sub = str(payload.get("sub") or "")
            if sub.startswith("Attachment:"):
                uid = sub.split("Attachment:", 1)[1].strip()
                return f"{api_base}/api/v1/attachments/by-id/{uid}/blob"
        except Exception:
            pass
    return s


def guess_ext(content_type: str, url: str, data_head: bytes) -> str:
    ct = (content_type or "").lower().split(";")[0].strip()
    ct_map = {
        "image/jpeg": ".jpg",
        "image/jpg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "image/gif": ".gif",
    }
    if ct in ct_map:
        return ct_map[ct]
    if data_head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data_head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data_head.startswith(b"GIF8"):
        return ".gif"
    if data_head[:4] == b"RIFF" and data_head[8:12] == b"WEBP":
        return ".webp"
    ext = Path(url.split("?")[0]).suffix.lower()
    return ext if ext in {".jpg", ".jpeg", ".png", ".webp", ".gif"} else ".png"


def compress_to_jpeg(src: Path, dst: Path, quality: int = 90) -> Path:
    if sys.platform == "darwin" and shutil.which("sips"):
        subprocess.run(
            ["sips", "-s", "format", "jpeg", "-s", "formatOptions", str(quality), str(src), "--out", str(dst)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return dst
    if shutil.which("ffmpeg"):
        qscale = max(2, min(10, round((100 - quality) / 5) + 2))
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(src), "-q:v", str(qscale), str(dst)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return dst
    raise RuntimeError(f"Image {src} exceeds {MAX_IMAGE_BYTES} bytes and neither 'sips' nor 'ffmpeg' is available")


def download_and_prepare_image(url_or_path: str, media_dir: Path, stem: str, api_base: str, cache: dict[str, Path]) -> Path:
    norm = normalize_attachment_url(url_or_path, api_base)
    if norm in cache and cache[norm].is_file():
        return cache[norm]

    media_dir.mkdir(parents=True, exist_ok=True)
    local_candidate = Path(url_or_path).expanduser()
    if local_candidate.is_file():
        raw_bytes = local_candidate.read_bytes()
        ext = local_candidate.suffix.lower() or guess_ext("", str(local_candidate), raw_bytes[:16])
    else:
        req = urllib.request.Request(norm, headers={"User-Agent": "blog-to-x/1.0"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw_bytes = resp.read()
            ct = resp.headers.get("Content-Type", "")
        ext = guess_ext(ct, norm, raw_bytes[:16])

    raw_path = media_dir / f"{stem}{ext}"
    raw_path.write_bytes(raw_bytes)

    final_path = raw_path
    if raw_path.stat().st_size >= MAX_IMAGE_BYTES or ext not in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
        jpg_path = media_dir / f"{stem}.jpg"
        for q in (90, 80, 70):
            compress_to_jpeg(raw_path, jpg_path, quality=q)
            if jpg_path.stat().st_size < MAX_IMAGE_BYTES:
                break
        if jpg_path.stat().st_size >= MAX_IMAGE_BYTES:
            raise RuntimeError(f"Compressed image still >= {MAX_IMAGE_BYTES} bytes: {jpg_path}")
        if raw_path != jpg_path and raw_path.exists():
            raw_path.unlink()
        final_path = jpg_path

    cache[norm] = final_path
    return final_path


def inline_md_to_html(s: str) -> str:
    code_spans: list[str] = []

    def _save_code(m: re.Match[str]) -> str:
        code_spans.append(f"<code>{html.escape(m.group(1))}</code>")
        return f"\x00CODE{len(code_spans) - 1}\x00"

    s = re.sub(r"`([^`]+)`", _save_code, s)

    links: list[str] = []

    def _save_link(m: re.Match[str]) -> str:
        text, url = m.group(1), m.group(2)
        links.append(f'<a href="{html.escape(url, quote=True)}">{html.escape(text)}</a>')
        return f"\x00LINK{len(links) - 1}\x00"

    def _save_autolink(m: re.Match[str]) -> str:
        url = m.group(1)
        links.append(f'<a href="{html.escape(url, quote=True)}">{html.escape(url)}</a>')
        return f"\x00LINK{len(links) - 1}\x00"

    s = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", _save_link, s)
    s = re.sub(r"<(https?://[^>]+)>", _save_autolink, s)

    s = html.escape(s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)

    for i, c in enumerate(code_spans):
        s = s.replace(f"\x00CODE{i}\x00", c)
    for i, l in enumerate(links):
        s = s.replace(f"\x00LINK{i}\x00", l)
    return s


def inline_md_to_plain(s: str) -> str:
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1 (\2)", s)
    s = re.sub(r"<(https?://[^>]+)>", r"\1", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    return s


def parse_table(lines: list[str]) -> tuple[list[str], list[str]]:
    rows = [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in lines]
    if len(rows) < 2:
        return [f"<p>{inline_md_to_html(l)}</p>" for l in lines], [inline_md_to_plain(l) for l in lines]
    headers = [re.sub(r"\*\*([^*]+)\*\*", r"\1", h) for h in rows[0]]
    is_sep = all(re.match(r"^:?-{2,}:?$", c.replace(" ", "")) for c in rows[1] if c)
    data_rows = rows[2:] if is_sep else rows[1:]
    html_items: list[str] = []
    plain_items: list[str] = []
    for r in data_rows:
        padded = r + [""] * max(0, len(headers) - len(r))
        head_val = padded[0]
        rest_h: list[str] = []
        rest_p: list[str] = []
        for h, v in zip(headers[1:], padded[1:]):
            if v:
                rest_h.append(f"{html.escape(h)}: {inline_md_to_html(v)}")
                rest_p.append(f"{h}: {inline_md_to_plain(v)}")
        if rest_h:
            html_items.append(f"<li><strong>{inline_md_to_html(head_val)}</strong> — {' ｜ '.join(rest_h)}</li>")
            plain_items.append(f"• {inline_md_to_plain(head_val)} — {' ｜ '.join(rest_p)}")
        else:
            html_items.append(f"<li><strong>{inline_md_to_html(head_val)}</strong></li>")
            plain_items.append(f"• {inline_md_to_plain(head_val)}")
    return ["<ul>" + "".join(html_items) + "</ul>"], plain_items


def convert_markdown(
    md: str,
    *,
    title: str,
    blog_url: str,
    slug: str,
    media_dir: Path,
    api_base: str,
    img_cache: dict[str, Path],
) -> tuple[str, str, dict[str, str]]:
    lines = md.replace("\r\n", "\n").split("\n")
    if lines and lines[0].strip() in (f"# {title}", title):
        lines = lines[1:]
        while lines and not lines[0].strip():
            lines.pop(0)

    has_audio = "<audio " in md
    html_parts: list[str] = []
    plain_parts: list[str] = []
    inline_images: dict[str, str] = {}
    img_counter = 0

    if has_audio and blog_url:
        html_parts.append(
            f'<p><em>注：本文完整音频试听播放器请访问原博客：</em><a href="{html.escape(blog_url, quote=True)}">{html.escape(blog_url)}</a></p>'
        )
        plain_parts.append(f"注：本文完整音频试听播放器请访问原博客：{blog_url}")

    i = 0
    n = len(lines)
    while i < n:
        stripped = lines[i].strip()
        if not stripped:
            i += 1
            continue
        if stripped == "---":
            html_parts.append("<hr/>")
            plain_parts.append("---")
            i += 1
            continue

        if stripped.startswith("```"):
            code_lines: list[str] = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            i += 1
            code_text = "\n".join(code_lines)
            html_parts.append(f"<pre><code>{html.escape(code_text)}</code></pre>")
            plain_parts.append(code_text)
            continue

        if stripped.startswith("<audio "):
            if blog_url:
                html_parts.append(
                    f'<p><em>（🔊 试听音频见原博客交互播放器：<a href="{html.escape(blog_url, quote=True)}">{html.escape(blog_url)}</a>）</em></p>'
                )
                plain_parts.append(f"（🔊 试听音频见原博客：{blog_url}）")
            else:
                html_parts.append("<p><em>（🔊 音频试听详见原博客）</em></p>")
                plain_parts.append("（🔊 音频试听详见原博客）")
            i += 1
            continue

        img_m = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", stripped)
        if img_m:
            alt, src = img_m.group(1), img_m.group(2)
            if alt.startswith("video:"):
                if blog_url:
                    html_parts.append(
                        f'<p><strong>🎬 视频在线播放：</strong><a href="{html.escape(blog_url, quote=True)}">{html.escape(blog_url)}</a></p>'
                    )
                    plain_parts.append(f"🎬 视频在线播放：{blog_url}")
            else:
                img_counter += 1
                stem = f"{slug}-img-{img_counter}"
                try:
                    local_img = download_and_prepare_image(src, media_dir, stem, api_base, img_cache)
                    marker = f"[[IMAGE:{local_img.name}]]"
                    inline_images[marker] = str(local_img)
                    html_parts.append(f"<p>{marker}</p>")
                    plain_parts.append(marker)
                except Exception as exc:
                    print(f"[warn] skip inline image {src}: {exc}", file=sys.stderr)
                    html_parts.append(f"<p>[图片：{html.escape(alt or src)}]</p>")
                    plain_parts.append(f"[图片：{alt or src}]")
            i += 1
            continue

        hm = re.match(r"^(#{2,4})\s+(.*)$", stripped)
        if hm:
            lvl = min(3, len(hm.group(1)))
            tag = "h2" if lvl == 2 else "h3"
            htxt = hm.group(2).strip()
            html_parts.append(f"<{tag}>{inline_md_to_html(htxt)}</{tag}>")
            plain_parts.append(f"\n{inline_md_to_plain(htxt)}")
            i += 1
            continue

        if stripped.startswith("|") and i + 1 < n and lines[i + 1].strip().startswith("|"):
            tlines: list[str] = []
            while i < n and lines[i].strip().startswith("|"):
                tlines.append(lines[i])
                i += 1
            th, tp = parse_table(tlines)
            html_parts.extend(th)
            plain_parts.extend(tp)
            continue

        if stripped.startswith(">"):
            qlines: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                qlines.append(lines[i].strip().lstrip(">").strip())
                i += 1
            html_parts.append(
                f"<blockquote><p>{'<br/>'.join(inline_md_to_html(q) for q in qlines)}</p></blockquote>"
            )
            plain_parts.append("\n".join(inline_md_to_plain(q) for q in qlines))
            continue

        if re.match(r"^[-*]\s+", stripped):
            items_h: list[str] = []
            items_p: list[str] = []
            while i < n and re.match(r"^[-*]\s+", lines[i].strip()):
                item_txt = re.sub(r"^[-*]\s+", "", lines[i].strip())
                items_h.append(f"<li>{inline_md_to_html(item_txt)}</li>")
                items_p.append(f"• {inline_md_to_plain(item_txt)}")
                i += 1
            html_parts.append("<ul>" + "".join(items_h) + "</ul>")
            plain_parts.extend(items_p)
            continue

        if re.match(r"^\d+\.\s+", stripped):
            items_h = []
            items_p = []
            while i < n and re.match(r"^\d+\.\s+", lines[i].strip()):
                m_ol = re.match(r"^(\d+\.)\s+(.*)$", lines[i].strip())
                assert m_ol is not None
                num, item_txt = m_ol.group(1), m_ol.group(2)
                items_h.append(f"<li>{inline_md_to_html(item_txt)}</li>")
                items_p.append(f"{num} {inline_md_to_plain(item_txt)}")
                i += 1
            html_parts.append("<ol>" + "".join(items_h) + "</ol>")
            plain_parts.extend(items_p)
            continue

        plines: list[str] = []
        while i < n:
            cur = lines[i].strip()
            if (
                not cur
                or cur == "---"
                or cur.startswith("```")
                or cur.startswith("<audio ")
                or cur.startswith("![")
                or re.match(r"^#{2,4}\s+", cur)
                or cur.startswith("|")
                or cur.startswith(">")
                or re.match(r"^[-*]\s+", cur)
                or re.match(r"^\d+\.\s+", cur)
            ):
                break
            plines.append(cur)
            i += 1
        html_parts.append("<p>" + "<br/>".join(inline_md_to_html(p) for p in plines) + "</p>")
        plain_parts.append("\n".join(inline_md_to_plain(p) for p in plines))

    if blog_url:
        html_parts.append(
            f'<hr/><p><strong>原文链接：</strong><a href="{html.escape(blog_url, quote=True)}">{html.escape(blog_url)}</a></p>'
        )
        plain_parts.append(f"\n---\n原文链接：{blog_url}")

    return "\n".join(html_parts), "\n\n".join(plain_parts), inline_images


def cmd_list(args: argparse.Namespace) -> None:
    data = fetch_json(f"{args.api_base}/api/v1/blogs/?size={args.size}")
    items = data.get("items", [])
    print(f"Total published blogs: {data.get('total', len(items))}")
    for idx, b in enumerate(items, 1):
        md = b.get("content") or ""
        imgs = len(re.findall(r"!\[(?!video:)[^\]]*\]\([^)]+\)", md))
        vids = len(re.findall(r"!\[video:[^\]]*\]\([^)]+\)", md))
        auds = len(re.findall(r"<audio\s", md))
        print(
            f"{idx}. [{b.get('published_at', '')[:10]}] {b['title']}\n"
            f"   slug={b['slug']} | words={b.get('word_count')} | cover={bool(b.get('cover_image_id'))} "
            f"| imgs={imgs} | vids={vids} | audios={auds}"
        )


def cmd_prepare(args: argparse.Namespace) -> None:
    out_dir = Path(args.out_dir).expanduser().resolve()
    media_dir = out_dir / "media"
    out_dir.mkdir(parents=True, exist_ok=True)
    img_cache: dict[str, Path] = {}
    articles: list[dict[str, Any]] = []

    if args.markdown_file:
        md_path = Path(args.markdown_file).expanduser().resolve()
        md_text = md_path.read_text(encoding="utf-8")
        slug = args.slug or md_path.stem
        title = args.title
        if not title:
            m = re.match(r"^#\s+(.+)$", md_text.lstrip(), re.MULTILINE)
            title = m.group(1).strip() if m else slug
        cover_path = None
        if args.cover:
            cover_path = str(download_and_prepare_image(args.cover, media_dir, f"{slug}-cover", args.api_base, img_cache))
        html_body, plain_body, inline_imgs = convert_markdown(
            md_text,
            title=title,
            blog_url=args.url or "",
            slug=slug,
            media_dir=media_dir,
            api_base=args.api_base,
            img_cache=img_cache,
        )
        articles.append({
            "index": 1,
            "slug": slug,
            "title": title,
            "blog_url": args.url or "",
            "cover_image": cover_path,
            "inline_images": inline_imgs,
            "html": html_body,
            "plain_text": plain_body,
        })
    else:
        data = fetch_json(f"{args.api_base}/api/v1/blogs/?size=50")
        all_items = data.get("items", [])
        if args.slugs:
            wanted = [s.strip() for s in args.slugs.split(",") if s.strip()]
            by_slug = {b["slug"]: b for b in all_items}
            selected = []
            for s in wanted:
                if s not in by_slug:
                    raise SystemExit(f"Slug not found: {s}")
                selected.append(by_slug[s])
        elif args.latest:
            selected = all_items[: args.latest]
        elif args.all:
            selected = all_items
        else:
            raise SystemExit("Specify --slugs, --latest N, --all, or --markdown-file")

        for idx, b in enumerate(selected, 1):
            slug = b["slug"]
            title = b["title"]
            blog_url = f"{args.web_base}/blogs/{slug}"
            cover_path = None
            if b.get("cover_image_id"):
                cover_url = f"{args.api_base}/api/v1/attachments/by-id/{b['cover_image_id']}/blob"
                cover_path = str(
                    download_and_prepare_image(cover_url, media_dir, f"{slug}-cover", args.api_base, img_cache)
                )
            html_body, plain_body, inline_imgs = convert_markdown(
                b["content"],
                title=title,
                blog_url=blog_url,
                slug=slug,
                media_dir=media_dir,
                api_base=args.api_base,
                img_cache=img_cache,
            )
            articles.append({
                "index": idx,
                "slug": slug,
                "title": title,
                "blog_url": blog_url,
                "cover_image": cover_path,
                "inline_images": inline_imgs,
                "html": html_body,
                "plain_text": plain_body,
            })

    out_json = out_dir / "articles.json"
    out_json.write_text(json.dumps(articles, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Prepared {len(articles)} article(s) -> {out_json}")
    for a in articles:
        print(
            f"  [{a['index']}] {a['slug']} | title={len(a['title'])} chars | plain={len(a['plain_text'])} chars "
            f"| cover={bool(a['cover_image'])} | inline_imgs={len(a['inline_images'])}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare yoo-blog or Markdown posts for X Articles")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list", help="List published yoo-blog articles")
    p_list.add_argument("--api-base", default=DEFAULT_API_BASE)
    p_list.add_argument("--size", type=int, default=50)

    p_prep = sub.add_parser("prepare", help="Prepare articles.json and compressed media")
    p_prep.add_argument("--api-base", default=DEFAULT_API_BASE)
    p_prep.add_argument("--web-base", default=DEFAULT_WEB_BASE)
    p_prep.add_argument("--slugs", help="Comma-separated blog slugs")
    p_prep.add_argument("--latest", type=int, help="Select latest N blogs")
    p_prep.add_argument("--all", action="store_true", help="Select all published blogs")
    p_prep.add_argument("--markdown-file", help="Prepare from a local Markdown file")
    p_prep.add_argument("--title", help="Override title for --markdown-file")
    p_prep.add_argument("--slug", help="Override slug for --markdown-file")
    p_prep.add_argument("--url", help="Canonical blog URL for --markdown-file")
    p_prep.add_argument("--cover", help="Cover image path or URL for --markdown-file")
    p_prep.add_argument("--out-dir", default="/tmp/blog-to-x")

    args = parser.parse_args()
    if args.cmd == "list":
        cmd_list(args)
    else:
        cmd_prepare(args)


if __name__ == "__main__":
    main()
