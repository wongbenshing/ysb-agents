#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Daily Hindsight memory digest + GitHub archive for the huangbincheng bank.

Pipeline (idempotent, runs once per day):
  1. Pull the target day's memories from /memories/list (time_field=created_at).
  2. Compose a digest source_query with the day's date + memory list.
  3. Write-back to Hindsight: update mental model `ceo-daily-digest` and refresh
     it (full) so the digest is stored and queryable in the bank.
  4. Fetch the generated digest content.
  5. Save it as digests/YYYY-MM-DD.md and push to the ysb-agents YSB_Agents branch.

Env:
  HINDSIGHT_API_KEY  (required)
  HINDSIGHT_BASE     (optional, default https://hindsight.ysbang.top)
  GIT_WORKTREE       (optional, default = directory of this script)

Usage:
  python daily_digest.py                # today (Beijing time)
  python daily_digest.py --date 2026-12-01
  python daily_digest.py --date 2026-12-01 --no-git
"""
import os
import sys
import json
import time
import argparse
import subprocess
import urllib.request
import urllib.parse
import urllib.error
from datetime import datetime, timedelta, timezone

BASE = os.environ.get("HINDSIGHT_BASE", "https://hindsight.ysbang.top")
BANK = "huangbincheng"
MODEL_ID = "ceo-daily-digest"
CST = timezone(timedelta(hours=8))

DIGEST_PROMPT = (
    "帮 CEO 黄炳成（bank=huangbincheng）做每日记忆归纳，归纳 {date} 当天从 Hindsight "
    "拉取的记忆清单，严格只根据这份清单撰写 Markdown 归纳日报，不得超出清单之外的任何事实。\n"
    "\n"
    "具体要求：\n"
    "1. 第一行标题为：`# {date} 记忆归纳日报`\n"
    "2. 依次包含以下小节（没数据就写「无」）：\n"
    "## 今日概况\n"
    "## 关键项目进展\n"
    "## 决策与行动\n"
    "## 问题与风险\n"
    "## 待办事项\n"
    "## 值得长期记住的知识/经验\n"
    "3. 合并重复和近义条目，按项目/主题归类；保留关键数据与专有名词。\n"
    "4. 只输出 Markdown 正文，不要添加任何解释、前言或结尾。\n"
    "\n"
    "===== {date} 记忆清单（去重后 {dedup} 条，原始 {raw} 条）=====\n"
    "{memory_list}\n"
)


def api_key():
    k = os.environ.get("HINDSIGHT_API_KEY")
    if not k:
        env_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
        if os.path.exists(env_file):
            for line in open(env_file, encoding="utf-8"):
                line = line.strip()
                if line.startswith("HINDSIGHT_API_KEY="):
                    k = line.split("=", 1)[1].strip().strip('"').strip("'")
    if not k:
        sys.exit("ERROR: HINDSIGHT_API_KEY is not set (env or .env file)")
    return k


def request(method, path, body=None):
    url = BASE + path
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Authorization": "Bearer " + api_key()}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            raw = r.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raise RuntimeError(
            "%s %s -> HTTP %s: %s" % (method, path, e.code, e.read().decode("utf-8")[:500])
        )


def list_memories(day):
    start = datetime(day.year, day.month, day.day, tzinfo=CST)
    end = start + timedelta(days=1)
    qs = urllib.parse.urlencode({
        "time_field": "created_at",
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "limit": 200,
    })
    path = "/v1/default/banks/%s/memories/list?%s" % (BANK, qs)
    d = request("GET", path)
    items = list(d.get("items", []))
    total = d.get("total", len(items))
    offset = len(items)
    while offset < total:
        batch = request("GET", path + "&offset=%d" % offset).get("items", [])
        if not batch:
            break
        items.extend(batch)
        offset += len(batch)
    return items, total


def dedup_memories(items):
    seen = {}
    for it in items:
        text = (it.get("text") or "").strip()
        if text:
            seen.setdefault(text, it)
    return list(seen.values())


def format_memory_list(items):
    lines = []
    for it in items:
        ftype = it.get("fact_type") or "memory"
        text = (it.get("text") or "").strip()
        ctx = (it.get("context") or "").strip()
        suffix = " | context: %s" % ctx if ctx else ""
        lines.append("- [%s] %s%s" % (ftype, text, suffix))
    return "\n".join(lines)


def patch_source_query(source_query):
    return request(
        "PATCH",
        "/v1/default/banks/%s/mental-models/%s" % (BANK, MODEL_ID),
        {"source_query": source_query, "max_tokens": 4096},
    )


def refresh_and_wait():
    submit = request(
        "POST",
        "/v1/default/banks/%s/mental-models/%s/refresh" % (BANK, MODEL_ID),
        {"mode": "full"},
    )
    op_id = submit.get("operation_id")
    if not op_id:
        raise RuntimeError("refresh returned no operation_id: %r" % submit)
    deadline = time.time() + 600
    while time.time() < deadline:
        st = request("GET", "/v1/default/banks/%s/operations/%s" % (BANK, op_id))
        status = st.get("status")
        if status == "completed":
            return st
        if status == "failed":
            raise RuntimeError("refresh failed: %s" % st.get("error_message"))
        time.sleep(5)
    raise RuntimeError("refresh timed out waiting for operation %s" % op_id)


def get_digest_content():
    d = request(
        "GET",
        "/v1/default/banks/%s/mental-models/%s?detail=full" % (BANK, MODEL_ID),
    )
    return d.get("content") or ""


def run_git(worktree, args):
    return subprocess.run(
        ["git", "-C", worktree] + args,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def git_push(worktree, date_str, md_path):
    cfg = run_git(worktree, ["config", "user.name"])
    if not cfg.stdout.strip():
        run_git(worktree, ["config", "user.name", "wongbenshing"])
    cfe = run_git(worktree, ["config", "user.email"])
    if not cfe.stdout.strip():
        run_git(worktree, ["config", "user.email", "wongbenshing@users.noreply.github.com"])
    rel = os.path.relpath(md_path, worktree)
    run_git(worktree, ["add", rel])
    commit = run_git(worktree, ["commit", "-m", "Daily digest %s" % date_str])
    if "nothing to commit" in (commit.stdout + commit.stderr):
        return "noop"
    push = run_git(worktree, ["push", "origin", "YSB_Agents"])
    if push.returncode != 0:
        print("      WARN: git push failed (Hindsight write-back already done): %s%s"
              % (push.stdout, push.stderr))
        return "push-failed"
    return "pushed"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="YYYY-MM-DD (default: today, Beijing)")
    ap.add_argument("--no-git", action="store_true", help="skip git commit/push")
    args = ap.parse_args()

    if args.date:
        day = datetime.strptime(args.date, "%Y-%m-%d")
    else:
        day = datetime.now(CST)
    date_str = day.strftime("%Y-%m-%d")

    here = os.path.dirname(os.path.abspath(__file__))
    worktree = os.environ.get("GIT_WORKTREE", here)
    digests_dir = os.path.join(worktree, "digests")
    os.makedirs(digests_dir, exist_ok=True)

    print("[1/5] pull memories for", date_str)
    items, raw = list_memories(day)
    deduped = dedup_memories(items)
    print("      raw=%d dedup=%d" % (raw, len(deduped)))

    memory_list = format_memory_list(deduped) or "- （无）"
    source_query = DIGEST_PROMPT.format(
        date=date_str, dedup=len(deduped), raw=raw, memory_list=memory_list
    )

    print("[2/5] write-back: update mental model", MODEL_ID)
    patch_source_query(source_query)

    print("[3/5] refresh mental model (full)")
    refresh_and_wait()

    print("[4/5] fetch digest content")
    content = get_digest_content()
    if not content.strip():
        raise RuntimeError("digest content is empty after refresh")

    md_path = os.path.join(digests_dir, date_str + ".md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(content)
    print("      saved", md_path, "(%d bytes)" % len(content))

    if args.no_git:
        print("[5/5] git skipped (--no-git)")
        return

    print("[5/5] git commit + push to YSB_Agents")
    result = git_push(worktree, date_str, md_path)
    print("      git result:", result)


if __name__ == "__main__":
    main()
