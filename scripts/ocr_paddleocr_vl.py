#!/usr/bin/env python3
"""PaddleOCR-VL-1.8-0.9B 本地 OCR 客户端（对接 llama.cpp llama-server）。

扫描件 / 图片 / PDF → 每页 Markdown + 合并稿 + 统计 JSON。
全程本地，不联网（除首次下模型）。

前置：
  1) 启动本地服务（见 scripts/start_paddleocr_vl_server.cmd 或同目录同名 .sh）
  2) 服务默认 http://127.0.0.1:8118/v1，可用环境变量覆盖：
       PADDLEOCR_VL_URL    例: http://127.0.0.1:8118/v1/chat/completions
       PADDLEOCR_VL_MODEL  例: PaddleOCR-VL-1.8-0.9B

用法：
  python ocr_paddleocr_vl.py 扫描件.pdf -o out/
  python ocr_paddleocr_vl.py 图1.png 图2.jpg -o out/
  python ocr_paddleocr_vl.py 扫描件.pdf --dpi 200 --prompt "Table Recognition:"

输出：
  out/<文件名>_p001.md …（逐页）
  out/<文件名>.md           （合并稿，带 <!-- page N --> 注释）
  out/ocr_stats.json        （每页耗时、图像/输出 token 数、结束原因）
"""
import argparse
import base64
import json
import os
import re
import sys
import time
import urllib.request

DEFAULT_URL = os.environ.get(
    "PADDLEOCR_VL_URL", "http://127.0.0.1:8118/v1/chat/completions")
DEFAULT_MODEL = os.environ.get("PADDLEOCR_VL_MODEL", "PaddleOCR-VL-1.8-0.9B")

# 该模型内容写完后会持续吐换行；正文不会出现 4 连换行，用它兜底停止
STOP = ["\n\n\n\n"]


def _clean(text):
    text = text.replace("</s>", "").replace("<|end_of_sentence|>", "")
    text = re.sub(r"<\|LOC_\d+\|>", "", text)   # 文字定位标记，纯 OCR 时是噪声
    return text.strip()


def ocr_image(path, prompt="OCR:", url=DEFAULT_URL, model=DEFAULT_MODEL,
              max_tokens=8192, timeout=600):
    with open(path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url",
             "image_url": {"url": "data:image/png;base64," + b64}},
        ]}],
        "temperature": 0,
        "max_tokens": max_tokens,
        "stop": STOP,
    }
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.load(r)
    ch = d["choices"][0]
    return (_clean(ch["message"]["content"]), time.time() - t0,
            d.get("usage", {}), ch.get("finish_reason"))


def table_markup_to_md(text):
    """PaddleOCR-VL 用 <fcel>(单元格) / <nl>(换行) 表示表格，转成 Markdown 表格。"""
    if "<fcel>" not in text:
        return text
    out = []
    for block in text.split("\n\n"):
        if "<fcel>" not in block:
            out.append(block)
            continue
        idx = block.find("<fcel>")
        cut = block.rfind("\n", 0, idx)
        prefix, table_part = block[:cut + 1], block[cut + 1:]
        rows_raw = table_part.split("<nl>")
        suffix = ""
        if "\n" in rows_raw[-1]:
            last, suffix = rows_raw[-1].split("\n", 1)
            rows_raw[-1] = last
            suffix = "\n" + suffix
        parsed = []
        for r in rows_raw:
            cells = [c.strip() for c in r.split("<fcel>")]
            while cells and not cells[0]:
                cells.pop(0)
            while cells and not cells[-1]:
                cells.pop()
            if cells:
                parsed.append(cells)
        if len(parsed) >= 3 and len(parsed[-1]) == 1 and max(len(r) for r in parsed[:-1]) > 1:
            suffix = "\n" + parsed.pop()[0] + suffix   # 粘到表格尾部的正文
        if len(parsed) < 2:
            out.append(block)
            continue
        width = max(len(r) for r in parsed)
        parsed = [r + [""] * (width - len(r)) for r in parsed]
        md = ["| " + " | ".join(parsed[0]) + " |", "|" + "---|" * width]
        md += ["| " + " | ".join(r) + " |" for r in parsed[1:]]
        out.append(prefix + "\n".join(md) + suffix)
    return "\n\n".join(out)


def pdf_pages(path, dpi=200):
    """PDF 每页渲染成 PNG（默认 200 DPI：模型图像 token 上限约 1272，再高无益）。"""
    import pymupdf  # 仅处理 PDF 时需要
    tmpdir = os.path.join(os.environ.get("TEMP", "."), "paddleocr_vl_pages")
    os.makedirs(tmpdir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(path))[0]
    out = []
    doc = pymupdf.open(path)
    for i, page in enumerate(doc, 1):
        p = os.path.join(tmpdir, f"{stem}_p{i:03d}.png")
        page.get_pixmap(dpi=dpi).save(p)
        out.append(p)
    return out


def main():
    ap = argparse.ArgumentParser(description="PaddleOCR-VL-1.8-0.9B 本地 OCR")
    ap.add_argument("files", nargs="+")
    ap.add_argument("-o", "--out-dir", default="ocr_out")
    ap.add_argument("--prompt", default="OCR:",
                    help="OCR: / Table Recognition: / Formula Recognition: "
                         "/ Chart Recognition: / Text Recognition:")
    ap.add_argument("--dpi", type=int, default=200, help="PDF 渲染 DPI（默认 200）")
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    stats, failures = [], []
    for src in args.files:
        if not os.path.exists(src):
            print(f"[跳过] 找不到 {src}", file=sys.stderr)
            failures.append({"file": src, "error": "not found"})
            continue
        imgs = pdf_pages(src, args.dpi) if src.lower().endswith(".pdf") else [src]
        stem = os.path.splitext(os.path.basename(src))[0]
        chunks = []
        for idx, img in enumerate(imgs, 1):
            try:
                text, dt, usage, finish = ocr_image(
                    img, args.prompt, args.url, args.model)
            except Exception as e:
                print(f"  [失败] {os.path.basename(img)}: {e}", file=sys.stderr)
                failures.append({"file": img, "error": str(e)})
                continue
            page_file = os.path.join(args.out_dir, f"{stem}_p{idx:03d}.md")
            with open(page_file, "w", encoding="utf-8") as f:
                f.write(table_markup_to_md(text) + "\n")
            chunks.append((idx, text))
            stats.append({
                "file": os.path.basename(img), "page": idx,
                "seconds": round(dt, 2), "finish_reason": finish,
                "prompt_tokens": usage.get("prompt_tokens"),
                "completion_tokens": usage.get("completion_tokens"),
            })
            print(f"  {os.path.basename(img)}: {dt:.2f}s, "
                  f"{usage.get('prompt_tokens', 0)} 图像 token, "
                  f"{usage.get('completion_tokens', 0)} 输出 token"
                  + ("" if finish == "stop" else f"  ⚠ 未正常结束({finish})"),
                  file=sys.stderr)
        merged = "\n\n".join(
            f"<!-- page {i} -->\n{table_markup_to_md(t)}" for i, t in chunks)
        out_md = os.path.join(args.out_dir, stem + ".md")
        with open(out_md, "w", encoding="utf-8") as f:
            f.write(merged + "\n")
        words = len(merged.split())
        print(f"[完成] {src} -> {out_md} ({len(chunks)} 页, {words} 词)",
              file=sys.stderr)

    with open(os.path.join(args.out_dir, "ocr_stats.json"), "w", encoding="utf-8") as f:
        json.dump({"prompt": args.prompt, "stats": stats, "failures": failures},
                  f, ensure_ascii=False, indent=2)
    if failures:
        print(f"[警告] {len(failures)} 页/文件失败，详见 ocr_stats.json", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
