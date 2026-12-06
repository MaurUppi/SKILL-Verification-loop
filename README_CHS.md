# Verification loop

[English](./README.md) | 简体中文

一套面向 Rust 的闭环、默认只读的参考模型验证技能包，兼容 [vercel-labs/skills](https://github.com/vercel-labs/skills)（`npx skills`）。

全部四个技能均支持**模型自动调用**（渐进式懒加载）以及用户显式调用。

## 目标

### 能做什么
- **默认只读的 Rust 公开 API 验证**：在不修改目标仓库的前提下，通过可运行探针（`src/bin/probe_*.rs`）、独立 `proptest` 参考模型，以及基于临时副本的严格 `VER-006` 语义变异缺口检查（支持单 crate 与多 crate Cargo workspace `workspace_root`、每测试 `UNCOVERED` 覆盖门禁及进程组超时清理），验证 Rust crate 的公开接口契约。
- **基于权威依据的缺陷与提案分离**：将每条发现与一手权威依据（rustdoc、README、RFC/协议规范、既有测试与形式化模型）逐一核对——在存在 TLA+、Lean 4 或 Kani 模型时自动执行零外部依赖的 `git` 新鲜度核查（`check_formal_freshness.py`），避免过期模型引发误报——并严格区分违反既有契约的缺陷（`Table A`）与契约强化提案及清理提示（`Table B`）。
- **闭环盲审、防弱化基线与缺陷族无损处置**：支持主控编排与盲审隔离（含单线程与无交互 headless 降级）、基于 `VER-001`..`VER-016` 与按需选卡的独立盲审（可输出可直接机验的结构化变异 JSON）、基于 `verifier_baseline.py` 的防静默弱化基线比对、受审方无损台账处置（端到端跨阶段编号追踪 `V*/P*/C*` ↔ `R<N>-F*` / `R<N>-N*` 与对称报告命名 `explore-report-<slug>.md` → `review-report-<slug>-r<N>.md` → `resolve-report-<slug>-r<N>.md`），以及可选的仅追加实施记录与形式化验证交接节（第 8–9 节，不使用时零影响）。

### 不能做什么
- **不替代形式化证明与并发模型检查**：不能替代 TLA+/TLC（异步与并发交错状态机）、Lean 4（任意输入规模的数学证明）或 Kani（有界符号 `unsafe`/UB 检查）；本技能包在 Rust 公开 API、序列化线格式与边界契约层与上述工具互补。
- **不自动修改生产代码**：默认保持目标仓库严格只读；将已验证的补丁或测试合入生产仓库必须经过开发者明确授权。
- **不直接验证实机硬件或实时网络对端**：无法直接证明真实硬件时序、实时网络对端行为或弱内存序 CPU 竞态（受控前提须按 `VER-014` 记录在 `Limits` 中）。
- **限定 Rust / Cargo 范围**：内置的 `proptest` 模式与 `VER-006` 变异运行脚本面向 Rust（`Cargo`）项目，不直接支持非 Rust 运行时。

## 包含的技能

| 技能 | 角色 | 默认输出 |
| --- | --- | --- |
| `verification-loop` | 三阶段总路由、主控编排与盲审隔离协议、单线程/headless 降级与共享契约规则 | 路由或编排单个及全部三个阶段 |
| `verification-explore` | 只读侦察、可运行 Rust 探针、独立 `proptest` 参考模型与严格 `VER-006` 变异缺口检查（含 `workspace_root` 与 `UNCOVERED` 门禁） | `<scratch>/explore-report-<slug>.md` |
| `verification-review` | 基于 `VER-001`..`VER-016` 与按需选卡的独立盲审对抗审查（支持输出可执行变异 JSON） | 同目录 `review-report-<slug>-r<N>.md`（可追加评审索引行） |
| `verification-resolve` | 受审方无损处置台账（直接沿用 `R<N>-F*`/`R<N>-N*` 并携带 `Explore Ref`）、`verifier_baseline.py` 防弱化门禁、缺陷族闭合、RED/GREEN/变异实证与失落审计 | 同目录 `resolve-report-<slug>-r<N>.md` |

## 安装方式（`npx skills`）

使用 `npx skills` 默认多代理配置全局安装（将规范副本写入 `~/.agents/skills/`，并自动符号链接到本机检测到的代理目录，如 Antigravity `~/.gemini/config/skills/`、Claude Code、Codex、Cursor 等）：

```bash
# 从 GitHub 安装（交互式选择或按默认检测代理安装）
npx skills add MaurUppi/SKILL-Verification-loop -g

# 非交互式安装全部技能（使用 npx skills 默认配置）
npx skills add MaurUppi/SKILL-Verification-loop -g -s '*' -y

# 或从本地克隆目录安装
npx skills add /path/to/SKILL-Verification-loop -g -s '*' -y

# 仅列出可发现技能而不安装
npx skills add MaurUppi/SKILL-Verification-loop --list
```

## 使用示例（端到端闭环）

既可以用自然语言描述需求让模型自动激活对应技能，也可以显式调用斜杠命令。`<scratch>` 是目标仓库之外的任意可写目录，可以在提示词中直接显式指定为 `path/to/folder`（例如“输出到 `path/to/folder`”），或通过环境变量 `$VERIFICATION_SCRATCH_DIR` 配置。

以下以 Rust crate 中一个验证目标（`<slug> = my-api`）为例，展示从只读探索到合入生产代码的完整闭环：

### 1. 探索与建模（`verification-explore`）

```text
/verification-explore 分析当前代码库并验证公开 API 契约，输出到 path/to/folder
```

- 在保持目标仓库只读的前提下，编写探针、构建独立 `proptest` 参考模型、在临时副本上验证最小修复，并执行严格 `VER-006` 变异缺口检查。
- **产出**（位于 `<scratch>/verify-my-api/`）：
  - `explore-report-my-api.md` — 主台账（记录 `V1`、`P1`、`P2` 与定律 `L1`–`L4`）
  - `tests/my_api_verifier.rs` — `proptest` 参考模型验证器
  - `gap_check_my_api.json` — 持久化的变异检查与最小补丁配置

### 2. 第一轮独立盲审（`verification-review`）

```text
/verification-review 审查并更新 <scratch>/verify-my-api/explore-report-my-api.md
```

- 按 `VER-001`..`VER-016` 与按需选用的 Instrument Cards 只读审查验证器和报告。
- **产出**：
  - `review-report-my-api-r1.md`（`Status: FAIL`、`Blocking: N`，发现项编号 `R1-F1`–`R1-Fk`，每条均标注 `Explore Ref`，如 `P1 / L2`；可选附带可直接合入 `gap_check_my_api.json` 的结构化 `Proposed Executable Mutants (JSON)`）
  - 仅在 `explore-report-my-api.md` 末尾的 **Review History Index** 追加一行索引（不改动第 1–6 节原文）。

### 3. 受审方无损处置（`verification-resolve`）

```text
/verification-resolve 解决 <scratch>/verify-my-api/explore-report-my-api.md
```

- 自动定位关联的最新评审报告（`review-report-my-api-r1.md`）；编辑验证器前先由 `verifier_baseline.py record` 记录基线，在临时验证区修复全部执行缺口与整类缺陷，完成 RED → GREEN → 100% 变异全杀闭环（`gaps = 0`、`non_kills = 0`、`uncovered = 0`），并在结束后执行 `verifier_baseline.py compare` 拦截未授权的定律删减、用例预算降级或静默弱化。
- **产出**：
  - `resolve-report-my-api-r1.md` — 直接沿用 `R1-F1`–`R1-Fk` 为台账主键并保留 `Explore Ref`，记录派生清理项（`C1`），完成 1:1 Step 7 失落审计。

### 4. 第二轮独立复审（`verification-review`）

```text
/verification-review 审查并更新 <scratch>/verify-my-api/explore-report-my-api.md
```

- 独立盲审复核全部 `R1-F1`–`R1-Fk` 修复，并排查残留逃逸变异。
- **产出**：
  - `review-report-my-api-r2.md`（`Status: PASS`、`Blocking: 0`，附非阻塞注记 `R2-N1`–`R2-Nm`）
  - 在 `explore-report-my-api.md` 末尾追加 R2 `PASS` 索引行。

### 5. 合入生产代码与测试时分别看哪份文件

当你明确批准把已验证修复与测试合入目标仓库时，各产物分工如下：

| 产物文件 | 合入生产阶段的用途 |
| --- | --- |
| `explore-report-my-api.md` | **主规格与待合入清单（主入口）** — 写 TDD Ticket 和 PR 说明的依据，列出全部待合入改动（`V1`、`P1`、`P2`、可选 `C1`）、权威依据与最小 RED 反例；合入提交后由实施代理回填第 8 节（若后续衔接形式化验证则同步更新第 9 节就绪状态）。 |
| `review-report-my-api-r2.md` | **终审放行门禁与合入注意事项** — 证明已 `Status: PASS, Blocking: 0`，并提示合入时需保留的 `R2-N*` 细节。 |
| `gap_check_my_api.json` + `tests/my_api_verifier.rs` | **补丁与测试代码蓝本** — 分别提供已验证的最小生产补丁参考和可迁入 `tests/` 的 `proptest` 契约测试。 |
| `review-report-*-r1.md` 与 `resolve-report-*-r1.md` | **历史过程审计记录** — 合入阶段无需按其派活，仅在回查某项取舍原因时查阅。 |

## 仓库结构与单一事实来源

```text
SKILL-Verification-loop/
├── .github/workflows/ci.yml     # 三平台 CI（Ubuntu、macOS、Windows），自动运行包校验与回归测试
├── README.md
├── README_CHS.md
├── CHANGELOG.md
├── LICENSE
├── evals/                       # 固定双 crate Rust 种子工作区与确定性回归测试套件
│   ├── frame-buffer-ws/         # ~220 行零依赖双 crate workspace（含边界缺陷与历史 fix）
│   ├── build_seed_repo.py       # 生成 3-commit 确定性 git 种子仓库
│   └── run_deterministic_tests.py
├── shared/                      # 单一事实来源（共享文档、脚本与模板仅在此编辑）
│   ├── docs/                    # checklist.md (VER-001..VER-016), glossary.md, instruments/*.md
│   ├── scripts/                 # run_rust_gap_check.py, verifier_baseline.py, check_formal_freshness.py, prepare_formal_handoff.py, validate_skill_pack.py
│   └── templates/               # explore/review/resolve 三套报告模板
├── scripts/
│   └── sync_shared.py           # 将 shared/ 物化为各 skills/<name>/ 内的实体文件
└── skills/
    ├── verification-loop/
    ├── verification-explore/
    ├── verification-review/
    └── verification-resolve/
```

`vercel-labs/skills` 在本地目录安装时会拒绝指向技能目录之外的符号链接（`linkRoot` 安全边界）。因此，共享文件统一保存在 `shared/` 中，并通过 `scripts/sync_shared.py` 物化为各 `skills/<name>/` 内的实体文件。

<details>
<summary>维护与校验（Maintenance &amp; Verification）</summary>

修改 `shared/` 或 `skills/` 下的内容后执行：

```bash
# 1. 将 shared/ 同步物化到各个自包含技能目录
python3 scripts/sync_shared.py

# 2. 校验 frontmatter、字节/行预算（适配 Claude Code 与 Antigravity）、链接、反引号路径、同步一致性及禁用词
python3 shared/scripts/validate_skill_pack.py .

# 3. 运行双 crate 种子仓库的确定性回归测试（覆盖预算、workspace_root、UNCOVERED、超时清理与防弱化基线）
python3 evals/run_deterministic_tests.py --scratch /path/to/scratch
```

</details>

## 致谢

感谢上游开源项目 [TanStack/oracles](https://github.com/TanStack/oracles) 提供的核心验证闭环思路、Instrument Cards 框架与模板，启发了本项目的 Rust 适配实现。

## 许可证

本项目基于 [MIT License](./LICENSE) 开源。
