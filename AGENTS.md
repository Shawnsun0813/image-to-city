# AGENTS.md — 水彩港城（Codex / Claude 共用）

- 工作规范：`WORKFLOW.md`（固定 6 阶段 + 3 原则）。不得改写；修订须用户确认。详细项目规则见 `CLAUDE.md`。
- 总图源文件：`config/masterplan.json`（城区、标高、路网、地块规则、地标、剖面、机位）。
- 编译产物：`reports/masterplan/compiled.json` → 嵌入 `city.plan.json → masterplan`。二者都不要手改；产物带 `source_sha256`，与源文件不一致时生成会失败。
- 验收入口：`.\city.ps1 plan`（总图检查与图纸）、`.\city.ps1 whitebox`（V1 白盒生成与游玩）、`.\city.ps1 baseline`（重启后的性能基线）、`.\city.ps1 benchmark`。
- 来源标签：原画可见 / 根据原画推断 / 新增设计。
- 删除文件一律进回收站，不做永久删除。
- 每次任务收尾：让一个未参与制作的评审者只看原画与本次同机位截图，对比地形/海湾、层次、地标、屋群、画风，原文存 `verification/reviews/`。
- **与 Antigravity / 其他 agent 协作**：改任何文件之前，先读 `verification/handoff/BOARD.md` 并在表中认领；被对方锁定的文件不改，只在请求区提请求。收工时释放认领并 `git commit` 本地快照。
