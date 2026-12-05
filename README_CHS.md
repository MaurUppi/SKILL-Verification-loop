# Verification loop

[English](./README.md) | 简体中文

一套面向 Rust 的闭环、默认只读的参考模型验证技能包，兼容 [vercel-labs/skills](https://github.com/vercel-labs/skills)（`npx skills`）。

全部四个技能均支持**模型自动调用**（渐进式懒加载）以及用户显式调用。

## 目标

### 能做什么
- **默认只读的 Rust 公开 API 验证**：在不修改目标仓库的前提下，通过可运行探针（`src/bin/probe_*.rs`）、独立 `proptest` 参考模型，以及基于临时副本的严格 `VER-006` 语义变异缺口检查，验证 Rust crate 的公开接口契约。
- **基于权威依据的缺陷与提案分离**：将每条发现与一手权威依据（rustdoc、README、RFC/协议规范、既有测试与形式化模型）逐一核对，严格区分违反既有契约的缺陷（`Table A`）与契约强化提案及清理提示（`Table B`）。
- **闭环盲审与缺陷族无损处置**：支持独立盲审（`VER-001`..`VER-016` 与按需选用的 Instrument Cards）及受审方无损台账处置，提供端到端跨阶段编号追踪（`V*/P*/C*` ↔ `R<N>-F*` / `R<N>-N*`）与对称的三阶段报告命名（`explore-report-<slug>.md` → `review-report-<slug>-r<N>.md` → `resolve-report-<slug>-r<N>.md`）。

### 不能做什么
- **不替代形式化证明与并发模型检查**：不能替代 TLA+/TLC（异步与并发交错状态机）、Lean 4（任意输入规模的数学证明）或 Kani（有界符号 `unsafe`/UB 检查）；本技能包在 Rust 公开 API、序列化线格式与边界契约层与上述工具互补。
- **不自动修改生产代码**：默认保持目标仓库严格只读；将已验证的补丁或测试合入生产仓库必须经过开发者明确授权。
- **不直接验证实机硬件或实时网络对端**：无法直接证明真实硬件时序、实时网络对端行为或弱内存序 CPU 竞态（受控前提须按 `VER-014` 记录在 `Limits` 中）。
- **限定 Rust / Cargo 范围**：内置的 `proptest` 模式与 `VER-006` 变异运行脚本面向 Rust（`Cargo`）项目，不直接支持非 Rust 运行时。

## 包含的技能

| 技能 | 角色 | 默认输出 |
| --- | --- | --- |
| `verification-loop` | 三阶段总路由与共享契约规则 | 路由至单个或全部三个阶段 |
| `verification-explore` | 只读侦察、可运行 Rust 探针、独立 `proptest` 参考模型与严格 `VER-006` 变异缺口检查 | `<scratch>/explore-report-<slug>.md` |
| `verification-review` | 基于 `VER-001`..`VER-016` 与按需选卡的独立盲审对抗审查 | 同目录 `review-report-<slug>-r<N>.md`（可追加评审索引行） |
| `verification-resolve` | 受审方无损处置台账（直接沿用 `R<N>-F*`/`R<N>-N*` 并携带 `Explore Ref`）、缺陷族闭合、RED/GREEN/变异实证与失落审计 | 同目录 `resolve-report-<slug>-r<N>.md` |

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

## 仓库结构与单一事实来源

```text
SKILL-Verification-loop/
├── README.md
├── README_CHS.md
├── LICENSE
├── shared/                      # 单一事实来源（共享文档、脚本与模板仅在此编辑）
│   ├── docs/                    # checklist.md (VER-001..VER-016), glossary.md, instruments/*.md
│   ├── scripts/                 # run_rust_gap_check.py, validate_skill_pack.py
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

# 2. 校验 shared/ 与 skills/* 的 SHA-256 一致性
python3 scripts/sync_shared.py --check

# 3. 校验 frontmatter、相对链接、零越界符号链接及禁用词/硬编码路径
python3 shared/scripts/validate_skill_pack.py .
```

</details>

## 致谢

感谢上游开源项目 [TanStack/oracles](https://github.com/TanStack/oracles) 提供的核心验证闭环思路、Instrument Cards 框架与模板，启发了本项目的 Rust 适配实现。

## 许可证

本项目基于 [MIT License](./LICENSE) 开源。
