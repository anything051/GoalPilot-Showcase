# GoalPilot · 从四周目标到每日排程

给定一个截止日期、分周任务和不能移动的面试，如何修改计划，同时让用户看清哪些时间块发生了变化？GoalPilot 把目标、任务和日历块关联到同一组 ID，保留提案、拒绝和确认之间的边界。

[观看 36 秒操作录像](https://github.com/anything051/GoalPilot-Showcase/raw/refs/heads/main/docs/demo.mp4) · [评测结果](docs/evaluation.md) · [本地部署](#本地部署) · [核心源码](src/goalpilot)

![四周目标、里程碑和日周排程对照](docs/preview.png)

## 本地部署

使用带有 IANA 时区数据的 macOS 或 Linux，推荐 Python 3.14。只用标准库，无需账号和模型密钥。

```bash
git clone https://github.com/anything051/GoalPilot-Showcase.git
cd GoalPilot-Showcase
PYTHONPATH=src python3 -B -m goalpilot.local_app --port 8791
```

打开 [本地工作区](http://127.0.0.1:8791)，进入 **统一四周页**，连续点击四次 **下一步**。请只使用合成示例。按 Ctrl+C 停止。默认状态写入用户目录下的 `.goalpilot-showcase`，也可通过 `--state-dir` 指定仓库外的空目录。服务仅监听回环地址，无多用户认证，不应暴露到公网。

| 步骤 | 观察点 |
| --- | --- |
| 1 · 锁定 | 四周、四个里程碑、十二个任务。第二周面试保持固定。 |
| 2 · 取舍 | 将一项任务的预计时长从 180 改为 60 分钟，需求从 1260 降到 1140 分钟。看排程差异和偏好来源。 |
| 3 · 拒绝 | 原计划保持不变，按演示操作重新生成提案。 |
| 4 · 确认 | 检查只读依据，区分已确认计划和有执行证据的完成。 |

**重置演示** 可重新开始。还可加载缺口反例，观察为什么四周总容量足够，单周仍会排不下。

## 架构

```mermaid
flowchart LR
  U[本地浏览器] --> H[回环 HTTP 接口]
  H --> D[四周草案与锁定块]
  D --> S[约束排程]
  S --> R{是否需要取舍}
  R -->|常规| V[确定性校验]
  R -->|取舍| N[规划 → 协商 → 校验]
  M[分层记忆与版本] --> N
  N --> V
  V -->|通过| P[待确认提案]
  V -->|不可行| X[缺口或人工处理]
  P -->|拒绝| D
  P -->|确认| C[保存计划]
  H -->|撤回来源| M
```

- [排程与追溯](src/goalpilot/local_app/unified_plan.py) 将目标拆成周任务并生成时间块，用任务 ID 核对分钟数。
- [分层记忆](src/goalpilot/memory_layers/store.py) 区分会话事实、确认选择和跨会话偏好，保留来源与撤回记录。
- [协商](src/goalpilot/negotiation/runner.py) 处理版本、预算和结构化交接。[离线适配器](src/goalpilot/local_app/unified_negotiation.py) 用确定性脚本提供角色响应。
- [本地接口](src/goalpilot/local_app/server.py) 管理草案和提案的生命周期。合成用户标识只用于演示数据分区。

本版本独立维护，不含联网模型调用、原始实验包、真实日历或个人历史。录像来自公开版的本地浏览器操作。
