# humanize-writing

面向中文写作的 AI 技能包：让小说、网文、剧本、诗歌、散文、议论文、学术论文、研究生学位论文与演讲稿**写得完整、写得清楚、写出声音**。

| 项目 | 说明 |
|---|---|
| 当前版本 | v0.61.3（lint 规则集 0.47） |
| 文档语言 | 简体中文 |
| 运行依赖 | Python 3.8+，仅标准库，无需安装第三方包 |
| 许可证 | [Apache-2.0](LICENSE) |
| 变更记录 | [CHANGELOG.md](CHANGELOG.md) |

**目录**

- [这是什么](#这是什么)
- [快速开始](#快速开始)
- [核心原理](#核心原理)
- [能做什么](#能做什么)
- [目录结构](#目录结构)
- [命令行工具](#命令行工具)
- [验证与边界](#验证与边界)
- [文档索引](#文档索引)
- [维护原则](#维护原则)
- [许可证](#许可证)

## 这是什么

`humanize-writing` 是一份可直接装入 AI 智能体（Claude Code、Trae 等支持 `SKILL.md` 的环境）的**写作技能包**。它不是一组提示词模板，而是一套可路由的知识体系加可执行的检查工具：

- **创作**：短篇、散文、诗歌、文章、长篇小说、网文、电影/剧集/短剧/话剧/广播剧，从立项到整部修订。
- **编辑**：改稿、去模板感、文风提升、只查不改的评阅、标题拟定。
- **管理**：长篇项目的状态、大纲、正文清单、连续性台账、跨会话交接与完结验收。
- **检查**：静态写作线索扫描、台账完整性与红线审计、改前改后对比报告、训练分布内的“AI 参与度”参考分。

**它不做什么**：不承诺降低 AI 检测率，不鉴定作者身份，不把小伎俩当成“人味”。去模板感只是编辑需求中的一种；把所有作品改到低分不是本项目的目标。

### 同一则通知，改前和改后

下面是虚构的图书馆试点通知。改稿时要让读者看清，省下的五分钟算的是哪一段时间。

**原稿**

> 值得注意的是，本次试点在提升服务效率方面取得了显著成效。上周一到周五，南门窗口试行了预约取书。和前一周相比，来取书的读者平均等候时间从十二分钟缩短到七分钟。值得注意的是，由于北门窗口还在装修，这次只统计了南门，没算从北门绕过来要走多久。试点下周结束，是否继续还要听取读者的意见。

**修订稿**

> 上周一到周五，南门窗口试行预约取书。读者在窗口平均等了七分钟，比前一周的十二分钟少了五分钟。北门窗口还在装修，这次只统计了南门窗口的等候时间，没算读者从北门绕到南门要走多久。试点下周结束。还得听听读者的意见，再决定要不要继续。

删去两处“值得注意的是”，让读者直接看到等候时间的变化。保留北门装修和绕路未计时的说明。写成“每位读者都省了五分钟”，就把窗口平均值误写成了每个人的全程用时。

## v0.61 的改稿用法

要求保留个人声口时，优先参照作者亲改的句子和同一人物在相近场合的说法。[低干预润色](references/editing-workflow.md#先按授权决定动哪里)允许原样交回。只校错时不顺手整理标点、分行或口头停顿。只准添一段时，[先读接缝两边](references/editing-workflow.md#局部增写怎样接住原来的声音)，写完抽掉新段，核对能否逐字还原原稿。

续写连续章节时，先[倒查转折依据](references/novel-workflow.md#倒查转折依据)。暂时拿掉新增细节，看原有线索能否支撑结果，再核对物件与知情顺序。仿写时保留有用的停顿，检查新增句子是否只重复动作或让读者认错说话人。

- 教程和日常回复先核对读者能否照做。论文区分观测值与推断。多稿选优先比较事实、条件和声音，见[编辑流程](references/editing-workflow.md)。
- 小说按人物眼下的目的选细节，区分事件发生、人物得知和说出口的时点，见[小说流程](references/novel-workflow.md)。
- [分句规则](references/lint-rules.md)更新到 0.47。统计模型沿用原训练口径，中文半角句点可能使模型估算的句长偏大，工具会作提示。

## 快速开始

**1. 放入技能目录**

方式一：npx（免手动复制，需要 Node.js 18+）

```bash
npx github:geyadawang-boop/humanize-writing --target ~/.claude/skills/humanize-writing
```

默认目标为 `~/.claude/skills/humanize-writing`，用 `--target` 指向 Trae 等其它 skills 目录。目标非空时，已登记的安装可直接加 `--force` 更新；旧版安装若 `SKILL.md` 与 `package.json` 能识别为本技能，也可用 `--force` 接管。更新先在同盘暂存新版本与未登记文件，写完安装标识后交换目录；复制或写入失败不改变旧安装，交换失败会回滚。未登记文件与新版路径冲突时拒绝覆盖，其他无法识别的非空目录一律拒绝；`--target` 也不能指向源目录、其父目录或子目录。安装器不改环境变量与配置。旧版无标识接管时仅把当前包同名文件视为已有技能文件，其余文件保留；无法确认同名文件归属时请先备份。更新用目标旁的 `.humanize-writing.lock` 目录排除并发安装；进程中断后先检查同旁 `.transaction-*` 目录，必要时将其中 `backup` 恢复为目标，确认恢复后再清理暂存与锁。不要在更新期间用其他程序编辑目标目录；交换需要目标父目录写权限与同盘临时空间。

如果报 `ECONNREFUSED 127.0.0.1:<端口>`，说明 npm 配置了本机代理但代理未启动（失败发生在下载阶段，与安装器无关）。删除失效配置后重试：

```bash
npm config delete proxy
npm config delete https-proxy
```

npm 代理不可用时也可用 Git 兜底：

```bash
git clone --depth 1 https://github.com/geyadawang-boop/humanize-writing.git hw-src
node hw-src/scripts/install.mjs --target ~/.claude/skills/humanize-writing
```

方式二：手动复制

把整个仓库目录复制到智能体的用户级 skills 目录，例如：

```text
Claude Code（Windows）: %USERPROFILE%\.claude\skills\humanize-writing
Claude Code（macOS/Linux）: ~/.claude/skills/humanize-writing
```

Trae 或其他支持 `SKILL.md` 的环境放入各自的 skills 目录即可。技能以自身根目录定位脚本，不依赖当前工作目录。

还可以先做本地打包再复制：`npm pack` 生成 `humanize-writing-0.61.3.tgz`，解包后顶层目录实际为 `package/`；把它重命名为 `humanize-writing` 再复制到 skills 目录，使最终路径是 `skills/humanize-writing/SKILL.md`（不是多嵌套一层 `package/`）。包内 `corpora/corpus_cred/` 仅含 `SOURCES.md`、`MANIFEST.md` 两份来源资料，不含未许可样本。

**2. 确认脚本可用**

```bash
python -B scripts/ai_smell_lint.py --help
python -B scripts/ai_rate.py explain
```

**3. 直接对话触发**

- “去 AI 味。”（把当前稿改到像人写的，保留事实与立场）
- “这段太 AI 了，说人话。”
- “把这篇三千字散文改掉模板感，保留我的观点和真实经历，告诉我改了哪里、为什么。”
- “新建一部 30 章的校园悬疑网文，先给故事 bible 和前 3 章大纲，不要一次写完。”
- “只看不改，评阅这三集竖屏短剧，按严重程度排序，标出具体位置。”
- “解释一下这份 AI 检测报告：我的分为什么变了，哪些结论能信？”

**4. 项目与检查**

```bash
# 立项：只创建待填写模板，不覆盖已有目录
python -B scripts/writing_project.py init ./我的小说 --kind novel --format web-novel --units 30 --title "作品名"
# 写完计划与第一章正文后
python -B scripts/ai_smell_lint.py --genre fiction ./我的小说/manuscript/CH001.md
python -B scripts/writing_project.py checkpoint ./我的小说 --next "核读第 1 章的对白与伏笔"
```

初始化只得到**待填写项目**：先写 bible、大纲与单元计划，再写正文并更新台账，`check` 才会逐步转为通过。

## 核心原理

### 1. 先认任务，再读知识

每次任务先分清四个维度：**操作**（新写/续写/改稿/评阅/改编）→ **作品**（文体与媒介）→ **阶段**（立项/推进/修订/完结）→ **症状**（当前具体问题）。入口只有一条：[统一路由](references/routing.md)。旧 A–I 模式仅作兼容别名。

按需加载，单次优先解决一两个主要问题，不把 84 篇文档与规则台账塞进一次创作。这是本技能与“大而全提示词”的根本区别：**知识量不等于上下文里的字数量**。

### 2. 知识、记录、程序三层分离

| 层 | 载体 | 负责 | 不负责 |
|---|---|---|---|
| 知识 | `references/` | 讲清“怎么判断、为什么这样判断” | 不知道你的项目实际写到哪 |
| 记录 | `templates/` + `project-state.json` | 保存已经发生的事实、计划与承诺 | 不会替你写正文 |
| 程序 | `scripts/` | 检查文件契约、记录自洽与静态线索 | 不判断文学质量，不后台自动运行 |

三者混用是最常见的误用：把 lint 分数当作作品判决、把空模板当已完成、把计划当已写。

### 3. 技法不是配额

句长分布、三幕结构、黄金三章、章末钩子、每卷字数、Scene/Sequel 配比、Show/Tell 百分比，都只是**可选诊断工具**。按题材、节奏与用户契约调整，不为凑数破坏作品。文档中未附稿约的“必须/禁用/固定比例”一律按经验建议理解；而已核实且适用的法律、平台发布规则会单独标注适用范围，不降级为偏好。

### 4. 只有一条判断优先级链

**用户目标与事实/原作约束 → 交付格式 → 人物、因果与连续性 → 可读性与声音 → 静态指标。**

出现冲突时按这条链裁决，只在 [文体适配](references/genre-router.md) 与 [编辑流程](references/editing-workflow.md) 集中定义，不在各分册另设相反门槛。

### 5. 检查不等于质量保证

- `ai_smell_lint.py` 输出的是**静态命中强度**（0–100 的加权计数），JSON 中明确标记 `is_ai_probability=false`，25/40 只是提示阈值。
- `ai_rate.py` 输出的是**训练分布内的参考值**（0–1 + 分数带 + 分窗 IQR），JSON 中标记 `is_authorship_judgment=false`；未声明文体（含空白）默认 abstain，仅显式声明中文问答/百科的精确别名才考虑给分；声明非适用文体（混合、否定或未知文体）时也整篇返回 `status: out_of_domain`，不给总分；已明确声明适用文体的长文逐窗检查，异常窗不计分、其余窗口照常汇总，全部分窗异常才整篇拒分。同域测试 AUC 0.924，但跨语料 C-ReD 只有 0.590，公版散文有真实误报。它不是 AI 生成概率，也不预测任何外部产品分数。
- `ledger_check.py` 只检查伏笔、战力、改纲、疑问、情绪窗口与完结处置的记录是否自洽；红灯黄灯都不等于“作品好/坏”。
- 缺失文件、错表头、空表、占位符会被记为“检查未完成”，**不允许假绿**。

### 6. 改稿以“声音契约”收口

改稿前先约定必须保留什么（事实、立场、语气、专业格式），改完对照**原稿 / 修订稿 / 保留项**三方判断收益。不承诺“AI 率必降或归零”，不为降分加错字、伪造经历、硬插口头语或改掉立场。

## 能做什么

| 场景 | 交付物 | 首读入口 |
|---|---|---|
| 改稿、去模板感、文风提升 | 修订稿 + 保留项说明 | [编辑流程](references/editing-workflow.md) |
| 只查不改、评阅已有稿 | 带位置、影响与优先级的评阅 | [编辑流程](references/editing-workflow.md) |
| 解释 AI 检测报告 / 核验评分变化 | 口径核查与证据边界说明 | [检测证据与资料要求](references/detection-principles.md) |
| 要一个本地“AI 参与度”参考值 | 0–1 参考值 + 分数带 + 分窗 IQR + 前 8 项特征贡献；分布外返回 `out_of_domain`，不给分 | [校准报告](references/calibration-report.md) |
| 起标题、改标题 | 按数量要求给候选 | [标题工艺](references/title-craft.md) |
| 新写短篇、散文、诗歌、文章 | 正文成稿 | [统一路由](references/routing.md) |
| 句子别扭、重心不清、修饰语堆叠、收尾发虚 | 句层诊断与逐类修订 | [汉语行文决断](references/han-prose-grammar.md) |
| 写议论文 / 评论 / 驳论文 | 争点分层、材料与授权、让步—反驳 | [议论文工艺](references/argumentative-craft.md) |
| 期刊 / 会议论文 | 摘要双模型、强度与证据闭合、审稿回复信 | [学术工艺](references/academic-craft.md) |
| 研究生学位论文 / 开题 / 答辩 | 先取本校现行稿约、跨章一致、引用闭合与披露 | [学位论文工艺](references/thesis-craft.md) |
| 演讲稿 / 致辞 / 口播 | 场合语域、复沓各族、听读句法 | [演讲稿工艺](references/speech-craft.md) |
| 新建或续写小说 / 网文 | 大纲、分卷、章节正文、台账 | [小说全程](references/novel-workflow.md) + [项目执行](references/project-workflow.md) |
| 电影 / 剧集 / 短剧 / 话剧 / 广播剧 | 分集、分场到完整正文 | [剧本全程](references/screenplay-workflow.md) |
| 小说改剧本、剧本转小说、多交付物 | 分媒介验收的改编稿 | [统一路由](references/routing.md) 改编分支 |
| 校园青春题材 | 主流程 + 题材工艺 | [校园与青春](references/campus-youth-craft.md) |
| 中国影视制作与公开播出审校 | 条款适用范围核对 | [内容与未成年人边界](references/china-screen-content-boundaries.md) |
| 长篇中段塌陷、人物漂移、情节重复 | 实稿诊断 + 修改依赖 + 回读 | [长篇结构修订](references/longform-revision.md) |
| 查知识覆盖与能力短板 | 知识缺口 / 需求缺口 / 验证缺口 | [知识与能力地图](references/knowledge-map.md) |

## 目录结构

```text
humanize-writing/
├── SKILL.md                 # 智能体入口：任务识别、执行边界、交付纪律
├── README.md                # 本文件：定位、原理、功能与用法
├── CHANGELOG.md             # 版本变更记录
├── package.json             # npm 包元数据（内容分发，不暴露 CLI）
├── LICENSE                  # Apache-2.0
├── NOTICE                   # 第三方语料署名与许可（HC3-Chinese: CC BY-SA 4.0）
├── references/              # 84 篇按需读取的工艺、流程与证据文档 + 4 份证据/台账 JSON
│   ├── README.md            # 分类索引（建议从这里进入）
│   ├── routing.md           # 唯一任务分派入口
│   ├── editing-workflow.md  # 改稿 / 评阅 / 停止条件
│   ├── novel-workflow.md    # 小说与网文全程
│   ├── screenplay-workflow.md   # 剧本全程
│   ├── project-workflow.md  # 项目状态、工具与检查证据
│   └── ...
├── templates/               # 13 份项目模板（见 templates/README.md）
├── corpora/                 # HC3 同题语料、来源清单及模型评估用文本
├── models/                  # 31 特征逻辑回归 + Platt 校准模型（12 KB JSON）
└── scripts/                 # 9 个仅用标准库的 Python 脚本 + 1 个 Node 安装器
    ├── writing_project.py   # 长篇项目记录器
    ├── ledger_check.py      # 6 组台账检查
    ├── ai_smell_lint.py     # 静态写作线索扫描
    ├── compare_report.py    # 改前改后对比报告
    ├── guard_text.py        # 受保护内容机械比对（代码/链接/标题/表格/ID）
    ├── features.py          # 31 个可解释写作特征
    ├── ai_rate.py           # 校准参考分：train / eval / predict / explain
    ├── corpus_build.py      # 语料下载、清洗、切分与 manifest 校验
    ├── evidence_measure.py  # 在冻结语料上测量规则与特征的区分力
    └── install.mjs          # npx 安装器（复制技能文件，不改配置）
```

## 命令行工具

九个 Python 脚本都只用标准库，不要求安装 hook 或 CI，也不会在后台自动执行。前五个面向稿件与项目，后四个面向模型、语料与证据复现。`scripts/install.mjs` 只做文件复制，不参与评分。

### writing_project.py：项目记录器

```bash
python -B scripts/writing_project.py init <项目目录> --kind novel --format web-novel --units 30 --title "作品名"
python -B scripts/writing_project.py init <项目目录> --kind screenplay --format cn-tv --unit-type episode --units 12 --title "作品名"
python -B scripts/writing_project.py status <项目目录>
python -B scripts/writing_project.py impact <项目目录> CH003
python -B scripts/writing_project.py checkpoint <项目目录> --next "接下来的具体工作"
python -B scripts/writing_project.py check <项目目录> [--final]
python -B scripts/writing_project.py complete <项目目录>
```

| 子命令 | 作用 |
|---|---|
| `init` | 仅在不存在或空目录初始化，拒绝覆盖旧稿 |
| `status` | 显示进度、待办与未决事项 |
| `impact` | 从指定单元沿已登记的正文依赖列出建议回读的单元，含间接影响。只读，不改评阅状态 |
| `check` | 检查正文覆盖、记录新鲜度与承诺处置 |
| `checkpoint` | 写入跨会话交接点 |
| `set-unit` | 登记单元状态与摘要 |
| `review` | 登记评阅来源与证据 |
| `resize` | 变更目标单元数（必须给原因） |
| `pause` / `resume` | 保存与恢复中断点 |
| `complete` / `reopen` | 完结与完结后重开修订（仅完结项目可重开） |

初始化后只是**待填写项目**，不是合格作品；须先写 bible、大纲与计划，再实际写正文并更新台账。完整字段与命令以 [项目执行](references/project-workflow.md) 及 `--help` 为准。

### ledger_check.py：台账审计

```bash
python -B scripts/ledger_check.py <项目目录> --current-chapter 12 --current-volume 1
python -B scripts/ledger_check.py <项目目录> --current-chapter 30 --current-volume 1 --final
```

六组检查：伏笔兑现与唤醒、战力更新断档、大纲调整记录、已抛出疑问负担、已完成章情绪窗口、完结处置（`--final`）。阈值可用 `--short-gap`、`--mid-gap`、`--questions-hard` 等参数调整，属项目审计策略而非文学定律，详见 [模板说明](templates/README.md)。

确实没有记录时，可在对应文件写明确声明（`foreshadowing=none` 等并附原因）；空模板不能自动当作“没有问题”。

### ai_smell_lint.py：静态写作线索

```bash
python -B scripts/ai_smell_lint.py --genre fiction --json <稿件.md>
python -B scripts/ai_smell_lint.py --language en <draft.md>
python -B scripts/ai_smell_lint.py <稿子目录>     # 递归 .md/.txt，逐文件报告 + 汇总
python -B scripts/ai_smell_lint.py -              # 从 stdin 读取
```

**分数怎么读**

| 区间 | 含义 |
|---|---|
| `<25` | 静态命中较少 |
| `25–40` | 适中，建议按文体核读 |
| `>40` | 命中较多，优先处理具体条目 |
| 无法判定 | 样本不足或语言未确认，不等于干净 |

分数只是加权计数，不是 AI 概率、作者身份或作品质量结论。

**门控与声明**

- 文体门控：`general / tech / academic / official / law / email / speech / fiction`，各文体豁免项不同。
- 语言声明：`auto / zh / en / mixed`。`auto` 不是语言识别器；中文不足 100 字时未声明文本只作有限扫描。
- 文件编码：UTF-8（含 BOM）、GBK、UTF-16/UTF-32（带 BOM）均可读取，单文件与目录批量一致。

**零权重观察（不计分，也不设配额）**

- v0.41–v0.43：句长标准差、短句占比、重复“不是……而是……”、段落长度、正则锚点密度退出计分。
- v0.44：`[路标词]` 与 `[段首序数]` 退出计分——`corpus_hc3`（12 对）与 `corpus_cred`（30 对）同题配对复测中，人类每千字 2.45 处、AI 0.06 处，罚次数与方向相反。`[AI 词]`（cred δ=-0.20）和`[段落开头]`（hc3 δ=-0.50）方向成立但样本小，保留原权重不加码。
- v0.52：默认输出 `[X 级]`——序数词小标题与“这意味着/这表明”式复述只计数、明确不改；同题配对中人类侧并不更少，列出是为了防止过度清理。
- v0.54：`[翻译腔]`（20 族词形 / 千汉字，两套配对语料方向相反）与 `[相邻同构]`（连续两/三句长度档与逗号数同款，分母是句数，比喻句不参与）。人类经典散文同样触发，标的是“整齐并列”而非来源。

**频率门与文体区分（v0.59，规则集 0.46）**

- 词表类信号（`[AI 词]`、`[英文 AI 词]`）单次命中只输出零权重定位行，不计分；同一词 ≥2 次才计分，或同一篇出现 ≥3 种不同套话且密度 ≥2 种/千字（英文为千词）时按「套话簇」计 `min(16, 4×种数)`。理由：自然写作里偶用一次“综上所述”“不是……而是”属于人的习惯，一刀切会逼出为降分而删词的改写。
- `[总结式结尾]`（全文 ≥2 处）、`[展望式收尾]`（末尾窗口 ≥2 处）、`[抽象名词化]`（≥2 处）、`[顿号连排]`（≥2 处）同样改为门槛制；单处仍会列出，只是 0 分。
- `[AI 句式]` 改按千字密度取阈：不仅…还 1.5 处/千字，随着…/在当今… 1.0 处/千字，下限 2 处；`[程度用语]` 改为同一词 ≥ max(3, 2 处/千字)。
- 文体豁免：`speech` 关闭顿号连排、总结式结尾、展望式收尾；`fiction` 关闭程度用语。词表侧按文体豁免常规用词（学术：众所周知/值得注意的是/不可或缺 等；公文：至关重要/全面提升/持续优化 等；演讲：未来可期/拭目以待；小说：恰似；英文 tech/academic/official：robust、crucial、leverage 等）。
- 标定变化：`corpus_cred` 30 对差值由 +1.00 回落到 -0.07（原先差距几乎全部来自单词单次命中），`corpus_hc3` 由 +1.58 升到 +2.83，合并后仍为正。跨版本分数不可直接比较。

**可选分析参数**

- `--fingerprint`：破折号、引号、分号、顿号、“的”的每千字密度与句长中位。这些量在不同模型上方向相反，**不能反推来源模型、不设目标值**，某项偏低不构成补写理由。
- `--candidates`：段间衔接接口、结论提示冒号、同义重命名、等长三连四类语义候选。只给位置与原文，须按判据逐条判读；候选本身不是问题，也不构成改写理由。
- `--all`：输出全部规则命中，含零权重观察项。

**规则台账**：[references/rule-ledger.json](references/rule-ledger.json) 登记全部 41 条规则的标签、类型、权重与证据。新增规则须登记，观察项保持零权重。

### compare_report.py：改前改后对比

```bash
python -B scripts/compare_report.py 原稿.md 修订稿.md --format md
python -B scripts/compare_report.py 原稿.md 甲稿.md --variant 乙稿.md --variant 丙稿.md --format html
python -B scripts/compare_report.py 原稿.md 修订稿.md --format html --semantic 人工判读.json
```

多稿对照按输入顺序列出修订稿，不自动排名。每个版本都与同一份原稿比，列出静态分、结构改变数、观察数和复核线索。不可比较的静态分标为“不比较”。逐段对照和人工判读只对应第一份修订稿；要详查另一版，请把它放在第一位，配套更换判读文件。

报告输出不能与改前、改后、任一 `--variant` 或 `--semantic` 文件相同，包括默认文件名碰撞、相对路径/大小写别名、符号链接/junction 和硬链接；拒绝时返回2，不改输入。独立的已有报告仍可覆盖；输出为符号链接时保留链接并更新其解析目标，独立报告的其他硬链接保留旧内容。目录、缺失父目录、只读或实际写权限不足均报错，不自动建目录。

写报告先在目标同目录完整暂存、flush 后替换，失败不截断旧报告。已有报告的权限在暂存正文写入前应用：Windows复制DACL并用不忽略ACL合并错误的 `ReplaceFileW` 保留权限；POSIX复制可支持的权限/扩展属性，新报告遵循umask。若Windows替换后的恢复也失败，会报告旧文件备份位置。生成期间检测到路径/文件元数据变化则停止替换；这不是跨进程锁，也不承诺抵御任意并发操作或断电。

同一规则集评改前改后两稿，输出指标对比表、分级命中清单（区分明确词项与规则家族，不以同标签冒认同一证据）、逐段标红对照，可合并人工判读 JSON。第五节另做受保护内容的机械比对。它展示“改了什么、哪些指标变了”，不证明改得更好。

- 原文：值得注意的是，系统将于周六22:00停机维护2小时，在此期间用户将无法登录。
- 改稿：系统周六22:00停机维护2小时，期间无法登录。
- 为什么：删去无信息提示语，保留时间、时长和影响；这是极短演示，不作评分或效果保证。

对比报告仅在两稿 lint 均为 `ok`、语言计量口径和实际规则范围（完整中文/有限词表）一致时给数值变化；任一稿为 `short`、`limited`、`unsupported` 或规则范围不同，MD、HTML 与终端均标明“不作数值改善比较”，不把未检出写成已解决。英文数量按 ASCII 词形近似统计，句长单位为词/句，句段按英文标点与段落计数；它不是语言识别或英语句法分析。auto 中文稿偶含 Python/USB 不会仅因出现英文词而改变可比范围。

同一标签可能包含多种词项或多条证据。对 `[AI 词]`、`[英文 AI 词]` 的明确重复词项，只说明该词项是否仍触发对应规则，不断言字面从全文消失或原位置相同；其余项只显示相同规则说明或家族线索，无法配对就明确提示。人工 JSON 的 `candidate` 优先用完整候选行；历史短名称/片段仅在一条判读唯一对应一条候选时自动挂靠。通用标签、多对多、重复项和说明行不挂靠，报告保留原判读表并说明未配对原因。

[历史长稿基准](https://github.com/geyadawang-boop/humanize-writing/tree/v0.60.15/review-evidence/v0.60.14)保留了样本、运行环境和耗时，实际速度取决于稿件及运行条件。

### guard_text.py：受保护内容比对

```bash
python -B scripts/guard_text.py 原稿.md 修订稿.md
python -B scripts/guard_text.py 原稿.md 修订稿.md --strict
python -B scripts/guard_text.py 原稿.md 修订稿.md --edit-lines 5:8 --strict
python -B scripts/guard_text.py 原稿.md 修订稿.md --json --allow 允许例外.json
```

局部改稿用 `--edit-lines 5:8` 指定原稿第 5 至 8 行（含空行）。只接受一个连续区间，内部可以增删行。工具从两端逐行核对区间外的解码文本，统一换行符后比较，保留空格和末尾换行差异。两侧分别报告首处不匹配，记为 `edit_scope`，用 `--strict` 可拦截未登记的越界变化。它不校验区间内的改动意图，也不能判定相同文字来自哪一行。

比对 frontmatter、围栏代码、行内代码、完整链接目标（含 `#fragment`、纯页内锚点、图片、引用定义与引用用途）与保留标签的目标对应关系（含引用式链接）、标题层级、表格列数与行数、有序列表条目数、显式 ID。默认报告式返回 0，`--strict` 存在未登记的 hard 项才返回 1；用户明确要求删除或改名时，用 `--allow` 登记原因。链接可整体重排或改标签；保留标签改指向、互换目标会报告 hard。标签全部改名时只能校验目标集合；机械正则并非完整 Markdown 解析器，复杂嵌套语法仍需人工复核。它只说明结构是否丢失或改变，不判断事实、语义与作者身份。

在结构保护之外，工具会从发生变化的行里查找否定、条件与范围、时间顺序、操作对象这四类提示词。每类显示首处差异及行号，作为 `soft` 观察项，不改变 `--strict` 的退出条件。例如“通过后”与“通过前”、“2 MB以下”与“2 MB以上”、“点【查询】”与“点【提交】”都值得复核。仅调整整行顺序、同词换对象、未收录的说法都可能漏检；同义改写也可能触发。行号定位用词，不能证明两句相互对应或含义已改变。

表格须有合法表头与分隔行；支持常规 GFM 无/单侧/双侧边管道、对齐与转义管道（行内代码中的字面管道也应按 GFM 转义）。普通带 `|` 的句子不算表格。比较保留单元格中的行内代码值，不用代码遮罩后的空白当内容；增行同时改旧值仍提示。先按未变表和唯一表头确定对应关系，避免插表或重排遮住旧表丢行；重复表头无法消歧且数量/行列形状一致时仅软提示，结构不同则保守提示需人工核对。HTML 原始块、代码示例与普通块边界不会冒充表格；这不是完整 Markdown/HTML 渲染器。

### ai_rate.py：校准参考分

```bash
python -B scripts/ai_rate.py predict 稿子.md   # 默认不评分，只报特征观察
python -B scripts/ai_rate.py predict 稿子.md --json --genre qa
python -B scripts/ai_rate.py predict 小说.md --genre fiction   # 分布外，不给分
python -B scripts/ai_rate.py eval --model models/zh_hc3_logreg_v1.json
python -B scripts/ai_rate.py explain
```

默认省略/留空 `--genre` 不评分；不足 100 汉字优先返回 `insufficient`，其余未声明输入保留兼容状态 `out_of_domain` 并给出 `abstention_reason=genre_unspecified`，含义是缺少声明、无法确认适用范围，不是判定文本属于域外。显式声明不适用文体为 `genre_out_of_domain`，全部有效候选窗被特征门控排除为 `features_out_of_domain`。三者都省略 `score`、`score_iqr`、`band`；只返回原因与特征观察，CLI 仍返回 0（操作成功，不代表可评分）。`qa`、`Q&A`、`中文问答`、`encyclopedia` 等声明仅说明调用者确认了适用文体，不保证分布内，更不能为获得分数把散文改报为问答。

用 31 个可解释特征（句长分布、型例比、套话密度、段首重复等）做逻辑回归，再用 Platt 校准映射到 0–1。分布内输出分数带（偏低 / 不确定 / 偏高）、分窗 IQR 与前 8 项特征贡献；汉字不足 100 个时拒绝评分。显式适用文体超过 1400 汉字时按句末/分号/省略号或段落边界切成约 320 字的原文连续窗口（最多 8 窗，等距保留首尾），保留标点、引号、换行及起始汉字偏移，不把原句统一改成句号；每窗先做分布检查；异常窗不计分、其余窗口照常汇总，全部分窗异常才整篇拒分。部分窗口被剔除时 `coverage_status=partial`，首行写“有效窗口参考值（x/y 窗）”，汇总不代表全文；`full` 也不等于已确认属于训练分布。有效分数排序后用离散含端点分位法：`Q(p) = sorted[floor(p*(n-1)+0.5)]`（从 0 编号，半数向上，不插值）；IQR 为 Q(0.25)–Q(0.75)，单窗两端等于该窗，两窗为较低至较高分。总分 Q(0.5) 取有效窗口中位窗（偶数窗取较高中位），特征贡献同取该窗，逐窗状态、分数与贡献见 `window_checks`。

**只在训练分布内解读**：训练语料是中文问答/百科体（HC3-Chinese 5203 对）。同域测试 AUC 0.9243（95% CI 0.9124–0.9376）、EER 0.1613、Brier 0.1088；跨语料 C-ReD 只有 0.590；鲁迅《影的告别》误报 0.94。因此：

- 不回答“这段是不是 AI 写的”，不判定作者；
- 不预测知网、Turnitin、GPTZero、朱雀等外部产品的分数；
- 声明为小说、剧本、诗歌、公文等非问答/百科文体，或全部分窗都有 6 个以上特征远离训练分布时，JSON 返回 `status: out_of_domain`，隐藏 `score`、`score_iqr`、`band` 与逐窗分数，只保留 `reasons`、`window_checks` 和特征观察；个别窗口异常时只剔除该窗，`coverage_status` 为 `partial`，并在 `note`、`warnings` 与 `window_checks` 中说明；
- 不能拿它给改稿“刷分”，也不能把分数下降当文风改善。

指标、校准表、失败边界与禁用场景见 [校准报告](references/calibration-report.md)；特征清单与证据编号见 `ai_rate.py explain`。

评估时可以用 `--classic`、`--calib` 或 `--cred` 替换相应数据目录。前两项读取 Markdown，第三项需要带 `human_` 和 `ai_` 前缀的两类文件。指定的目录缺失或没有合格样本时命令返回 2。

### corpus_build.py 与 evidence_measure.py：复现

```bash
python -B scripts/corpus_build.py --download
python -B scripts/evidence_measure.py
```

使用 `--out <目录>` 时，配对文件和清单都写入指定目录，清单路径相对该目录。默认输出到项目的 `corpora/`，保留从项目根目录解析路径的格式。

`corpus_build.py` 下载 HC3-Chinese、清洗成同题配对、按 `sha256(id)` 切成 train/cal/test 并写 manifest 校验和；`evidence_measure.py` 在冻结语料上测量 31 个特征的 δ=2·AUC−1 与 41 条规则的命中率差，输出 [feature-evidence.json](references/feature-evidence.json) 与 [rule-measurements.json](references/rule-measurements.json)。`--update-ledger` 只登记实测值，不改权重、不升规则集版本。语料来源、许可与未随包数据集见 [语料清单](references/corpus-manifest.md)。

### 退出码约定

| 工具 | 0 | 1 | 2 |
|---|---|---|---|
| `writing_project.py` | 操作成功 / 所查范围通过 | 未齐、过期或未通过 | 参数、路径或状态格式错误 |
| `ledger_check.py` | 检查完整且无红线（仍可能有黄线） | 存在红线 | 输入不完整或调用错误（优先于红线） |
| `ai_smell_lint.py` | 未超静态阈值 | 超过静态阈值，需按文体核读 | 输入不足、语言未确认或参数错误 |
| `compare_report.py` | 报告已生成 | — | 输入/判读无法读取、输出别名碰撞或写入失败 |
| `guard_text.py` | 未发现未登记 hard 项（可仍有观察项） | `--strict` 下有未登记 hard 项 | 输入或 allow 文件无法读取 |
| `ai_rate.py` | 已评分 / 已训练 / 已打印（含 `insufficient` 与 `out_of_domain`） | — | 输入无法解码或参数错误 |

退出码 0 只说明**该工具在该口径下通过了**，不构成作品质量结论。

## 验证与边界

**当前验证基线**

| 项目 | 现状 |
|---|---|
| 维护验证 | 自动化回归和匿名评阅在仓库外执行。[历史盲评记录](https://github.com/geyadawang-boop/humanize-writing/tree/v0.60.15/review-evidence/v0.60.15)按版本归档 |
| 结构审计 | 全部文件 UTF-8 / LF；本地链接可达；84 篇 references 均有加载入口 |
| 规则台账 | 41 条（加权 16 / 观察 15 / 状态 10）；10 条附 HC3 实测登记 |
| 参考分模型 | 31 特征逻辑回归；3667 / 823 / 713 对切分；test AUC 0.9243（CI 0.9124–0.9376）、EER 0.1613、Brier 0.1088 |
| 评估数据 | HC3-Chinese 5203 对，另附公版文本 11 篇和校准样本 7 篇。许可与适用范围见[语料清单](references/corpus-manifest.md) |
| 端到端 | `init` → 写章 → `lint` → 改写 → `compare_report` / `guard_text` → `checkpoint` → `check` |

应同时看正例与反例：空模板拒绝、计划内伏笔不误报、战力逐行判级、正文或台账改动后评阅失效、小说与剧本的完整微型示例，以及真实请求的路由行为。

**历史记录**

- v0.38：81 项自动测试；完成 4015 汉字六章短篇网文（含文件交接续写）与 2252 汉字三集九场微型剧本，均为模型辅助评阅的完整草稿。
- v0.39–v0.40：追加文学选段实改、连载局部只读评阅与新写短请求试用，保留首轮缺陷与修正记录。
- v0.41–v0.58：主要调整文档、lint 计分口径与输入解码；规则集与分数未变，跨版本分数变化不能当作文风改善。
- v0.59：规则集 0.45 → 0.46。词表类信号改频率门、结尾类改门槛制、句式改千字密度，并按文体豁免常规用词；同一文本的分数会低于 0.45，两个版本不可直接比较。
- v0.60：采纳外部资料包中的特征层与校准模型，新增 5203 对语料、31 特征模型、4 个脚本与 8 篇证据文档；lint 规则集仍 0.46，权重未改，台账只增实测登记。跨语料与公版文本的失败边界同时写入文档。

各版本改动与验证证据见 [CHANGELOG.md](CHANGELOG.md)。

**当前不应宣称**

| 可以支持 | 不能宣称 |
|---|---|
| 按文体修订，诊断重复、空洞、视角与对白问题 | 低 lint 分证明好文笔或真人创作 |
| 全书 / 分卷 / 章场目标，人物、规则与伏笔台账 | 有大纲就等于写完整部 |
| 按媒介选格式，分集 / 分场到完整正文 | 文学剧本、拍摄稿、分镜是同一种交付 |
| 保存跨会话状态、最近正文、下一步与未决事项 | 模型凭记忆绝不丢线 |
| 检查正文覆盖、记录新鲜度、承诺处置与评阅证据 | 脚本能判断伏笔自然、战力合理或商业成功 |
| 回归测试、微型作品闭环、独立操作评阅 | 已完成几十万字真实长篇试验或外部检测验证 |
| 同域语料上的参考分与校准表 | AI 生成概率、作者身份结论、外部平台分数预测 |

完整作品需要实际生成全部约定正文、逐章（集）修订与终局回读。工具登记的 assisted 评阅是模型辅助评阅，不能写成真实读者背书。

## 文档索引

- [references/README.md](references/README.md)：84 篇文档与 4 份证据/台账 JSON 的分类索引（路由 / 流程 / 小说工艺 / 文体 / 边界与检测 / 研究档案）。
- [templates/README.md](templates/README.md)：模板分工、每章更新、整书核读与台账检查语义。
- [SKILL.md](SKILL.md)：智能体执行入口，含任务分派表与共同边界。

## 维护原则

1. **定向维护**：只改有明确问题的文档或程序，不做无证据的“全面升级”。 测试、基准脚本和评审中间文件留在仓库外。提交前清除失效入口和无调用的内部代码。
2. **文档与程序分开留证**：文档修改、试用记录、程序回归各自说明范围，互不冒认。
3. **不追分**：不为了压低分数调整阈值、不为了让检查变绿放宽口径。

变更详情见 [CHANGELOG.md](CHANGELOG.md)。

## 许可证

技能代码与文档：[Apache License 2.0](LICENSE)。

随包语料 `corpora/pairs/` 来自 HC3-Chinese，按 **CC BY-SA 4.0** 分发，署名、修改声明与同许可要求见 [NOTICE](NOTICE)；`corpora/corpus_cred/` 的上游未声明许可证，因此样本不进入 git 与 npm 包，只保留来源登记，可通过 `ai_rate.py eval --cred <目录>` 指定本地数据。`models/` 为在本项目冻结语料上训练的权重，不含语料原文。
