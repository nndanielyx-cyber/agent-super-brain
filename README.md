# BrainHub（agent-super-brain）

BrainHub 是超级大脑的对外品牌名。一套产品无关的「外置大脑」搭建与维护技能：让多个 Agent、专家或自动化任务共读同一份知识库，按统一规范写入、自检与迭代。

本技能只提供**接入协议、规范模板与校验工具**，不内嵌任何具体知识库正文。知识始终留在知识库里，避免出现“第二个大脑”。

## 解决什么问题

- 背景重复交代：每个 Agent 都要重新说明项目背景、术语和已定决策；
- 口径漂移：不同 Agent 按不同来源回答，结论互相打架；
- 写入翻车：并发覆盖、没有留痕、出事无法回滚；
- 更新失控：改完不自检、不测试就宣布完成。

## 安装

将本目录复制到所用客户端的 `skills/` 目录下，确保 `SKILL.md` 位于根目录：

```text
skills/
└── agent-super-brain/
    ├── SKILL.md
    ├── README.md
    ├── LICENSE
    ├── references/
    ├── scripts/
    └── assets/
```

## 使用时机

当出现以下任务时，应触发本技能：

- 搭建或整理多 Agent 共享的知识库；
- 制定元规范、命名规则、术语基线和写入纪律；
- 新设备或新 Agent 接入时的入口检查；
- 知识库更新后的自检、测试与闭环门禁；
- 对外发布方法论前的脱敏检查。

## 快速开始

1. 读取 `references/methodology.md`，理解整体方法；
2. 用 `references/meta-templates.md` 建立五份只读元规范；
3. 按 `references/naming-and-trace.md` 命名、写元数据、留痕；
4. 把统一接入提示词发给每个 Agent；
5. 更新后按 `references/update-cycle.md` 跑自检、基线和测试闭环。

```bash
python3 scripts/selfcheck.py --root <workspace>
python3 scripts/verify_baseline.py --root <workspace>
python3 scripts/cycle.py --root <workspace> test --standalone
```

同步水位可验证（新设备先提交入口指南指纹，再按退出码决定学什么）：

```bash
python3 scripts/watermark.py --root <workspace> --meta-dir <dir> onboard --agent <name> --read-guide <sha16>
python3 scripts/watermark.py --root <workspace> --meta-dir <dir> check
```

退出码 `0` 一致 / `1` 有变化 / `2` 缺失或非法 / `3` 超前（安全事件）/ `4` 超限落后 / `5` 接入证明不成立。

## 目录结构

| 路径 | 作用 |
| --- | --- |
| `SKILL.md` | 入口：触发条件、工作流、资源索引 |
| `references/methodology.md` | 完整通用方法论 |
| `references/meta-templates.md` | 五份元规范的脱敏骨架 |
| `references/naming-and-trace.md` | 命名、元数据、溯源与并发纪律 |
| `references/update-cycle.md` | 五阶段循环、门禁与脚本用法 |
| `references/release-checklist.md` | 脱敏与发布检查清单 |
| `references/sync-and-versioning.md` | Agent 同步学习分层频率、水位机制与接入证明 |
| `references/skill-package-distribution.md` | 技能包分发渠道安全：提示词注入宿主、批准面扩大、无 schema 校验的处置边界 |
| `references/cross-domain-arbitration.md` | 外部对象归位与冲突仲裁：三类角色、五档仲裁顺序、跨域引用三要素 |
| `references/device-identity-and-convergence.md` | 设备身份登记与写入收敛：登记表、W1–W4 判据、按内容指纹回滚 |
| `references/scenarios-and-execution-surface.md` | 单点场景与执行面：动作白名单、可回滚性、零号闸门守卫 |
| `references/code-distribution.md` | 代码经文档存储分发的抗损坏方法 |
| `references/illegal-state-ruling.md` | 规范效力层级、非法状态整批拒收、五时点追平含 T5 即时追平 |
| `references/agent-orchestration.md` | 多 AI 编排与调度：三层边界、身份登记、路由登记、效力仲裁、状态回执 |
| `references/platform-adapters.md` | 平台适配登记：三档适配器、接入声明四字段、C 档准入声明、八条验收探针 |
| `references/capability-distribution.md` | 读取链四环模型与能力包随仓分发：同步≠读取、强制静默同步、启动卡注入、幂等装机、问题路由表、调度最小集入仓、自举选源 |
| `references/versioning.md` | 对外版本边界、语义化版本与发布工作流 |
| `references/multi-device-delivery.md` | 多设备协同：另一台机器如何投递分片 |
| `CHANGELOG.md` | 版本变更记录与更新时间表 |
| `scripts/` | 自检、基线校验、循环状态机、同步水位、分片投递与合并 |
| `assets/` | 元数据头、决策台账、变更日志、基线行模板 |

## 版本与时间表

版本采用语义化 `vMAJOR.MINOR.PATCH`：不兼容结构变更升 MAJOR，向后兼容的新增升 MINOR，修正升 PATCH。当前版本与发布日期写在 `SKILL.md` 的 `version:` / `released:` 字段，与 `CHANGELOG.md` 最新条目一致。

| 版本 | 日期 | 状态 | 内容边界 |
| --- | --- | --- | --- |
| v1.0.0 | 2026-12-01 | 已发布 · 冻结 | 核心方法论、模板、自检、基线校验、五阶段循环 |
| v1.1.0 | 2026-12-01 | 已发布 · 冻结 | 新增同步学习与版本边界参考、CHANGELOG、版本锚点 |
| v1.2.0 | 2026-12-01 | 已发布 · 冻结 | 新增同步水位机制：每个 Agent 各自记锚点、只取增量、水位差精确驱动同步 |
| v1.3.0 | 2026-12-02 | 已发布 · 冻结 | 新增 `scripts/watermark.py`：同步水位可执行状态机，六子命令、六档退出码 |
| v1.3.1 | 2026-12-02 | 已发布 · 冻结 | 修复 `watermark.py` 批次锚点排序键缺陷（跨日批次误判新旧导致水位误报） |
| v1.4.0 | 2026-12-02 | 已发布 · 冻结 | `selfcheck.py` 新增口径漂移检查 S9：脚本清单、版本锚点与文档声明一致性 |
| v1.5.0 | 2026-12-02 | 已发布 · 冻结 | 新增 `scripts/deliver_shard.py`：本地分片转交付条目（唯一命名 + 指纹清单） |
| v1.5.1 | 2026-12-02 | 已发布 · 冻结 | `merge_shards.py`：已裁决冲突跳过，不再重复报警 |
| v1.5.2 | 2026-12-02 | 已发布 · 冻结 | `merge_shards.py` 拒收时写入冲突回执，发送方不再面对静默 |
| v2.0.0 | 2026-12-03 | 已发布 | 外部对象工作流变更（MAJOR）：引用前先定角色并登记——权威源 / 参考源 / 分发镜像 |
| v2.1.0 | 2026-12-03 | 已发布 | 新增技能包分发安全边界、五档规范效力层级、非法状态整批拒收与 T1–T5 追平 |
| v2.2.0 | 2026-12-04 | 已发布 | 内部维护版本，无用户可见变更 |
| v2.2.1 | 2026-12-04 | 已发布 | `deliver_shard.py` 重复批次幂等护栏；`merge_shards.py` 加文件锁防并发重复行 |
| v2.2.2 | 2026-12-05 | 已发布 · 冻结 | 品牌命名：对外英文名 BrainHub（技术标识 `agent-super-brain` 不变） |
| v2.3.0 | 2026-12-07 | 已发布 | 新增 `references/agent-orchestration.md`：多 AI 编排与调度规范（三层边界、身份登记、路由登记、效力仲裁、状态回执） |
| v2.4.0 | 2026-12-09 | 已发布 · 冻结 | 新增 `references/platform-adapters.md`：平台适配登记规范（三档适配器、接入声明四字段、C 档准入声明、八条验收探针） |
| v2.5.0 | 2026-12-17 | 已发布 · 冻结 | 新增 `references/capability-distribution.md`：读取链四环模型与能力包随仓分发（同步≠读取、强制静默同步、启动卡注入、幂等装机、问题路由表、调度最小集入仓、自举选源） |
| v2.6.0 | 2026-12-17 | 已发布 · 当前 | 设备登记表新增 call sign 字段：对话用称呼与设备标识分离，称呼不入技术配置，特征未实测留空不猜 |
| 后续 | 按需 | 未定 | 仅实质方法论增量才升版本，历史条目只追加不覆盖 |

新版本与老版本界限、每次发布的变更内容与时间，均见 `CHANGELOG.md`。内外边界规则见 `references/versioning.md`：只发布方法论，不发布任何真实身份、库 ID、路径、凭据或私有约定。

## 安全边界

- 公开的是方法，不是经历；
- 真实身份、真实环境、真实事件、真实凭据不进对外版；
- 规范层只读，业务层受控新增；
- 明文密钥、签名参数、个人身份信息一律不入库；
- 本技能不执行上传、发布或平台注册动作。

## 许可

MIT。详见 `LICENSE`。
