#!/usr/bin/env python3
"""抓取 ai-trainer.nccloudservice.com 各章节题目内容，转为 markdown 存储。

页面结构（VitePress 站点）:
  /{chapter}/{qid}/question.html      试题单
  /{chapter}/{qid}/rubric.html        评分细则
  /{chapter}/{qid}/code.html          参考代码（代码题）
  /{chapter}/{qid}/step-by-step.html  逐步解析（代码题/部分文本题）
  /{chapter}/{qid}/answer-sheet.html  参考答卷（文本题）

输出: data/site/{qid}/{page}.md 和 data/site/index.json
"""
import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

BASE = "https://ai-trainer.nccloudservice.com"
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "site"

CHAPTERS = [
    "1.1", "1.2", "2.1", "2.2", "3.1", "3.2", "4.1", "4.2",
]
PAGES = ["question", "rubric", "step-by-step", "code", "answer-sheet"]

CHAPTER_NAMES = {
    "1.1": "业务数据处理",
    "1.2": "业务数据采集与处理设计（文本题）",
    "2.1": "数据统计与可视化分析",
    "2.2": "数据分析报告",
    "3.1": "训练数据准备（文本题）",
    "3.2": "模型应用与优化",
    "4.1": "模型部署与监控（文本题）",
    "4.2": "培训与指导（文本题）",
}

# URL 中的章节路径（4.x 章在站点上挂在 /4/ 下）
URL_CHAPTER = {"4.1": "4", "4.2": "4"}


def fetch(url: str) -> str | None:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            if resp.status != 200:
                return None
            return resp.read().decode("utf-8", errors="replace")
    except Exception:
        return None


def extract_main(html: str) -> str | None:
    """提取 VitePress 正文 <main> 部分。"""
    m = re.search(r"<main[^>]*>(.*?)</main>", html, re.S)
    if not m:
        return None
    content = m.group(1)
    # 去掉右侧目录等噪音块
    content = re.sub(r'<div class="vp-[^"]* TOC[^"]*".*?</div>', "", content, flags=re.S)
    return content


def html_to_md(html: str) -> str:
    p = subprocess.run(
        ["pandoc", "-f", "html", "-t", "gfm-raw_html", "--wrap=none"],
        input=html.encode("utf-8"),
        capture_output=True,
    )
    return p.stdout.decode("utf-8")


def main() -> None:
    index = []
    for ch in CHAPTERS:
        for n in range(1, 6):
            qid = f"{ch}.{n}"
            qdir = OUT / qid
            qdir.mkdir(parents=True, exist_ok=True)
            entry = {"qid": qid, "chapter": ch, "chapter_name": CHAPTER_NAMES[ch], "pages": {}}
            url_ch = URL_CHAPTER.get(ch, ch)
            for page in PAGES:
                url = f"{BASE}/{url_ch}/{qid}/{page}.html"
                html = fetch(url)
                if html is None:
                    continue
                main_html = extract_main(html)
                if not main_html:
                    continue
                md = html_to_md(main_html).strip()
                if not md or len(md) < 20:
                    continue
                (qdir / f"{page}.md").write_text(md, encoding="utf-8")
                entry["pages"][page] = True
                print(f"  {qid}/{page} ok ({len(md)} chars)")
            # 标题取 question.md 第一个标题
            qfile = qdir / "question.md"
            if qfile.exists():
                for line in qfile.read_text(encoding="utf-8").splitlines():
                    line = line.strip().lstrip("#").strip()
                    if line:
                        entry["title"] = line
                        break
            entry["type"] = "code" if (qdir / "code.md").exists() else "text"
            index.append(entry)
            print(f"{qid}: type={entry['type']} pages={sorted(entry['pages'])} title={entry.get('title', '?')}")
    (OUT / "index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\n共 {len(index)} 题，索引写入 {OUT / 'index.json'}")


if __name__ == "__main__":
    sys.exit(main())
