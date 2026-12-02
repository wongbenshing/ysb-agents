# hindsight-digest

CEO 个人记忆库（Hindsight bank=huangbincheng）每日定时归纳 + GitHub YSB_Agents 归档。

## 目录结构

```
hindsight-digest/
├── daily_digest.py      # 每日归纳脚本（拉取当日 memories → 写回 mental model → 生成 Markdown）
├── archive_push.ps1     # Windows 计划任务入口（调用 daily_digest.py + git push）
├── digests/             # 每日归纳 Markdown 产物（YYYY-MM-DD.md）
└── README.md
```

## 工作流

每日 19:30–20:00 由 Windows 计划任务触发（见 `配置记录.md`），脚本执行：

1. `GET /v1/default/banks/huangbincheng/memories/list` 拉取当日 memories
2. 组装 source_query，`PATCH` 更新 mental model `ceo-daily-digest`
3. `POST /mental-models/ceo-daily-digest/refresh`（full）触发 LLM 归纳，写回 Hindsight
4. 拉取归纳结果 `content`，落盘 `digests/YYYY-MM-DD.md`
5. `git add/commit/push` 到 `wongbenshing/ysb-agents` 的 `YSB_Agents` 分支

## 环境变量

| 变量 | 说明 |
|------|------|
| `HINDSIGHT_API_KEY` | Hindsight 服务密钥（必填） |
| `HINDSIGHT_BASE` | 服务地址，默认 `https://hindsight.ysbang.top` |
| `GIT_WORKTREE` | git 仓库根目录，默认脚本所在目录 |

## 手动执行

```powershell
$env:HINDSIGHT_API_KEY = "<key>"
python daily_digest.py                      # 归纳今天
python daily_digest.py --date 2026-12-01    # 归纳指定日期
python daily_digest.py --no-git             # 只写回 Hindsight，不 push
```
