# GoalPilot · 长期目标规划与分层记忆

**面试时间已经锁定，这周又少了两小时，四周计划该怎么改？** GoalPilot 将目标、周任务与时间块关联起来，展示调整前后的差异、用到的偏好和无法安排的工作量。用户确认后才改写计划。

[观看 36 秒演示](https://github.com/anything051/GoalPilot-Showcase/raw/refs/heads/main/docs/demo.mp4) · [本地部署](#本地部署) · [阅读协商代码](src/goalpilot/negotiation/runner.py#L1243) · [查看对照实验](docs/evaluation.md#单轮协商对照实验)

![从四周目标、有效记忆到三角色协商、规则校验和用户确认的流程](docs/architecture.svg)

## 三个角色如何做一次取舍

Python 编排器固定计划和记忆版本，向三个角色分别传递结构化消息。常规重排直接走规则路径。需要取舍时，规划者提出 A，协商者看到 A 与程序校验结果后可以接受、提出 B 或请求人工。校验者只能选已有方案或请求人工。程序再核对选中的时间块，模型不能借裁决改写方案。

| 可以追问的问题 | 对应实现 |
| --- | --- |
| 为什么四周总时间够用，第一周却排不下？ | [逐周排程与分钟核算](src/goalpilot/local_app/unified_plan.py) · [容量反例](docs/evaluation.md#排程反例) |
| 撤回某条偏好后，重启还会读到它吗？ | [L0 会话、L1 选择、L2 偏好与来源撤回](src/goalpilot/memory_layers/store.py) · [隔离和重载测试](test_demo.py) |
| 协商者收到什么，调用额度不够怎么办？ | [角色交接与预算测试](test_negotiation.py) · [确定性约束校验](src/goalpilot/validate.py) |
| 拒绝或确认提案会改变什么？ | [草案与提案生命周期](src/goalpilot/local_app/server.py) |

**公开版可离线运行。** [脚本适配器](src/goalpilot/local_app/unified_negotiation.py) 提供可重复的角色响应，实际执行编排、校验和记忆逻辑。公开版只实现单轮协商。下一步的[有界反馈方案](docs/bounded-negotiation.md)尚未纳入演示或实验结果。

## 三角色值得多花两次调用吗？

在一组固定的 24 个合成场景中，开启记忆后，单角色有 **16/24** 个场景达到预设取舍目标，三角色有 **21/24** 个。对应的总用量从 24,269 增至 85,613 tokens。关闭记忆后，两组只相差一个场景。四组均通过合规检查，合规和目标达成是两个不同指标。

这些数字来自独立开发环境的真实模型调用。样本小，每种条件只跑一次，不能归因为角色分工本身。见[四组结果、计量口径与局限](docs/evaluation.md)。

## 四周计划演示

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

## 运行离线测试

```bash
PYTHONPATH=src python3 -B -m unittest discover -v
```

仓库不包含联网模型客户端、原始实验包、真实日历或个人历史。录像来自公开版的本地浏览器操作。
