# GPT代码生成视频技能包

<p align="center">
  <strong>简体中文</strong> ·
  <a href="./i18n/README.zh-TW.md">繁體中文</a> ·
  <a href="./i18n/README.en.md">English</a> ·
  <a href="./i18n/README.es.md">Español</a> ·
  <a href="./i18n/README.ru.md">Русский</a> ·
  <a href="./i18n/README.ja.md">日本語</a>
</p>

> **GPT、Claude、Gemini、Muse、豆包工作、千问、MiniMax、Kimi 全平台都适用！**  
> 一站式 **AI 代码生成视频、参考视频逆向取证与提示词反推、高保真视频复刻与纯代码动画导演 Agent Skill** —— 全套采用原创模块化架构，内置**零依赖本地视频解析与 6 语种交互网页/PDF 报告引擎**、**3 级省 Token 拆片档案规范（`DOSSIER.md`）**、**高保真复刻工程标准与双语提示词蓝图**、**8 赛道开源视频生态离线精选 + GitHub 实时检索工具**，以及**纯代码 1080p60 有声视频自主导演 SOP**。  
> 完整兼容 **GPT（Codex / ChatGPT）**、**Claude（Claude Code / Claude Desktop）**、**Gemini（Antigravity / Gemini CLI）**、**Muse**、**豆包工作**、**千问（Qwen）**、**MiniMax**、**Kimi** 以及 Cursor / Windsurf 等主流 AI 模型与编程助手。

---

## 案例展示

[《三相》逐镜报告](#三相逐镜拆解报告) · [跳到第二个案例](#武侠对决--muse-video-2)

### 《三相》· 水、火、风

**复刻模型：GPT-6.3 Astra**　｜　[查看案例与源码](https://github.com/zhenbai123/GPT-code-video-skills/tree/case-sanxiang) · [下载完整工程 ZIP](https://github.com/zhenbai123/GPT-code-video-skills/archive/refs/heads/case-sanxiang.zip)

**左侧为原视频，右侧为复刻版**　·　同步片段预览

[![三相原片与复刻版同步对照](https://raw.githubusercontent.com/zhenbai123/GPT-code-video-skills/case-sanxiang/compare.gif)](https://github.com/zhenbai123/GPT-code-video-skills/tree/case-sanxiang)

从云海对峙到三种元素撞开云层，全片 19.79 秒，共 475 帧。沿用原片人物动作和原声，按帧重绘元素汇合与黑白冲击，拆分三联画面并重新合成光效。

[原视频 MP4](https://raw.githubusercontent.com/zhenbai123/GPT-code-video-skills/case-sanxiang/reference.mp4) · [复刻视频 MP4](https://raw.githubusercontent.com/zhenbai123/GPT-code-video-skills/case-sanxiang/%E4%B8%89%E7%9B%B8.mp4) · [下载逐镜拆解报告（HTML）](https://raw.githubusercontent.com/zhenbai123/GPT-code-video-skills/case-sanxiang/%E6%8B%86%E8%A7%A3/report.html)

---

#### 三相逐镜拆解报告

从总览、故事板、音轨时间轴到全部 11 个镜头，点击图片可放大查看。

![报告总览](https://raw.githubusercontent.com/zhenbai123/GPT-code-video-skills/case-sanxiang/screens/01.jpg)

![故事板](https://raw.githubusercontent.com/zhenbai123/GPT-code-video-skills/case-sanxiang/screens/02.jpg)

![音轨时间轴](https://raw.githubusercontent.com/zhenbai123/GPT-code-video-skills/case-sanxiang/screens/03.jpg)

![镜头 1](https://raw.githubusercontent.com/zhenbai123/GPT-code-video-skills/case-sanxiang/screens/04.jpg)

![镜头 2](https://raw.githubusercontent.com/zhenbai123/GPT-code-video-skills/case-sanxiang/screens/05.jpg)

![镜头 3](https://raw.githubusercontent.com/zhenbai123/GPT-code-video-skills/case-sanxiang/screens/06.jpg)

![镜头 4](https://raw.githubusercontent.com/zhenbai123/GPT-code-video-skills/case-sanxiang/screens/07.jpg)

![镜头 5](https://raw.githubusercontent.com/zhenbai123/GPT-code-video-skills/case-sanxiang/screens/08.jpg)

![镜头 6](https://raw.githubusercontent.com/zhenbai123/GPT-code-video-skills/case-sanxiang/screens/09.jpg)

![镜头 7](https://raw.githubusercontent.com/zhenbai123/GPT-code-video-skills/case-sanxiang/screens/10.jpg)

![镜头 8](https://raw.githubusercontent.com/zhenbai123/GPT-code-video-skills/case-sanxiang/screens/11.jpg)

![镜头 9](https://raw.githubusercontent.com/zhenbai123/GPT-code-video-skills/case-sanxiang/screens/12.jpg)

![镜头 10](https://raw.githubusercontent.com/zhenbai123/GPT-code-video-skills/case-sanxiang/screens/13.jpg)

![镜头 11](https://raw.githubusercontent.com/zhenbai123/GPT-code-video-skills/case-sanxiang/screens/14.jpg)

---

### 武侠对决 · Muse video 2

上方为原版，下方为 Muse video 2。两段画面同步展示拔刀、空中交锋与水面追击。完整视频长 18.02 秒，分辨率 1080 × 1080。

[![武侠对决上下对比](https://raw.githubusercontent.com/zhenbai123/GPT-code-video-skills/case-muse-video-2/duel.gif)](https://raw.githubusercontent.com/zhenbai123/GPT-code-video-skills/case-muse-video-2/duel.MOV)

[下载完整对比视频（MOV）](https://raw.githubusercontent.com/zhenbai123/GPT-code-video-skills/case-muse-video-2/duel.MOV)

---

## 核心功能亮点

本技能包（主技能名：`video-code-studio`）采用**渐进式模块化加载**设计，不冗余占用对话上下文，零第三方 Python 依赖即装即用，核心涵盖 **五大工程模块**：

1. **内置零依赖「视频逆向取证、6 语言可视化报告与提示词反推」引擎（`scripts/video_analyzer.py`）**
   - **全自动信号层取证**：仅凭系统 `python3` + `ffmpeg`/`ffprobe`，即可对任意本地视频完成封装/转码/AIGC 标识检测、智能切镜与 `@f` 精确帧号定位、逐段帧重复率/平坦度/主导 Hex 色板采样、带红色切点标注的音轨波形 `waveform.png`、节拍 BPM 与卡点对齐率估算，以及全片联系表 `contact_sheet.jpg` 与单段首中尾三联帧导出。
   - **双形态专业产出**：同步生成给 AI 逐级读取的 **3 级拆片档案（`DOSSIER.md` + `analysis/*.md`）** 与给人审阅的 **离线交互网页报告 `viewer.html`**（右上角内置 **简体中文 / 繁體中文 / English / Español / Русский / 日本語** 实时切换栏，并支持 `export-pdf` 一键导出可打印 PDF）。
   - **完整视觉来源矩阵与多模态融合**：覆盖 4 大谱系 11 细分制作来源（实拍 / 影视剧 / AI 生成 / 数字人 / 3D 渲染 / 2D 动画 / 定格 / 纯代码动效 / 屏幕实录 / 静图运镜 / 静帧）与 7 类后期视觉改造标记；支持 `merge-audit` 将视觉看图结论与信号取证融合并刷新全套报告。
   - **反推三类即用生产规格**：AI 首帧定妆与动态运镜双语蓝图、可直接交给 **GPT / Claude / Gemini / Muse / 豆包工作 / 千问 / MiniMax / Kimi** 编码还原的纯代码动效规格（精确 `@f` 帧号 + Hex 色板 + 缓动层次），以及基于 `swap_plan.yaml` 的换主体物理动作校验方案。
   - **高速瞬间慢放拆解 + 本地无损时间线拼装**：内置 `inspect-window`（高密帧网格 + `0.25x` 慢放解析片，专攻魔术、反转、特效与画面穿帮）与 `assemble`（自动本地重建静态/推拉镜头，并将替换成片按原时间线与音轨无损拼回预览）。
2. **商业级高保真视频复刻工程标准与双语提示词蓝图**
   - 沉淀 **6 阶段复刻闭环 + 4 项独立状态记录**、**4 条片段制作红线**（口播语速定长与 `±5%/±8%` 总时长控制、底片纯净分离包装层、无真实抠像不做假遮挡、非物理图层运动走代码分层合成）。
   - 完整规范 **商品「实图优先」与 8 维目视比对（二次失真强制回退实图）**、**虚构人物定妆与同场景造型连贯锁定**、**连续口播原生对口型合并录制与干声隔离**、**计费前一次性总确认单**及 **6 重交付终验门禁（`DELIVERY_QA.md`）**。
3. **8 赛道开源视频生态离线索引 + GitHub 实时联网检索（`scripts/skill_finder.py`）**
   - 内置覆盖 **核心渲染引擎、动效矢量、商业演示、科普可视化、智能剪辑字幕、短视频竖屏、2D/3D 动画与开源生成、语音口型与 MV** 8 大赛道的精选开源工具索引（`data/ecosystem_index.json`）。
   - 支持 `--live` 参数直接检索 GitHub 公开仓库获取最新高星 AI 视频技能与框架，并附带 **5 项本地安全审查清单**（`--audit-checklist`），防范未经审查的远程脚本与许可证冲突风险。
4. **零付费 API 纯代码自主导演成片 SOP（6 步确定性闭环）**
   - 从交付规格体检、帧精确分镜排期、无状态确定性渲染（HTML5 Canvas 2D / Remotion / HyperFrames / Manim / Three.js）、**强制关键帧视觉自检**、Python/NumPy 程序化 48kHz 立体声配乐音效对轨，到多核并行封装与 `ffprobe` 终验的全链路指南。
5. **全栈 6 语种自由切换体验**
   - 仓库文档（`README.md` + `i18n/`）、两大 Python CLI 工具（`--lang`）、本地记忆配置（`config set lang`）与交互网页报告（`viewer.html`）全面支持 **简体中文、繁體中文、English、Español、Русский、日本語** 自由切换。

---

## 核心手册与模块总览

| 编号 | 模块 | 说明 | 文件入口 |
|---:|---|---|---|
| 01 | 🔍 视频逆向取证工作流 | 6 大分析维度、7 条内置命令、3 级阅读流与高速瞬间慢放 | [01-video-forensics-pipeline.md](./guides/01-video-forensics-pipeline.md) |
| 02 | 🧠 画面来源与音画核查 | 4 谱系 11 细分来源矩阵、7 类后期改造、易混鉴别与转场音频分析 | [02-visual-source-and-audio-guide.md](./guides/02-visual-source-and-audio-guide.md) |
| 03 | 📋 拆片档案与提示词反推 | 3 级 `DOSSIER.md` 规范、AI/代码反推写法、`swap_plan.yaml` 与 `assemble` | [03-dossier-and-prompt-reverse-guide.md](./guides/03-dossier-and-prompt-reverse-guide.md) |
| 04 | 🛡️ 高保真复刻工程标准 | 6 阶段闭环、4 红线、商品实图优先、人物同场、原生对口型与 6 重门禁 | [04-production-fidelity-standards.md](./guides/04-production-fidelity-standards.md) |
| 05 | 🎯 双语提示词生产蓝图 | 提交前静态防错、商品/人物/同场/同步口播/纯代码结构化蓝图与确认单 | [05-bilingual-prompt-blueprints.md](./guides/05-bilingual-prompt-blueprints.md) |
| 06 | 🎬 纯代码导演 6 步 SOP | 技术栈选型矩阵、确定性渲染、视觉自检、程序化立体声与 `ffprobe` 终验 | [06-code-video-director-sop.md](./guides/06-code-video-director-sop.md) |
| 07 | 🌐 开源视频生态与安全 | 8 大赛道选型、离线索引 + GitHub 实时联网检索与 5 项本地安全红线 | [07-open-source-video-ecosystem.md](./guides/07-open-source-video-ecosystem.md) |

---

## 仓库目录结构

```text
.
├── README.md                                  # 项目主文档（简体中文，顶部支持 6 语种切换）
├── i18n/                                      # 多语种文档（繁體中文 / English / Español / Русский / 日本語）
│   ├── README.zh-TW.md
│   ├── README.en.md
│   ├── README.es.md
│   ├── README.ru.md
│   └── README.ja.md
├── SKILL.md                                   # 跨平台 Agent Skill 主指令（支持 8 大 AI 平台与 6 语种）
├── LICENSE                                    # MIT 开源许可
├── scripts/
│   ├── video_analyzer.py                      # 零依赖视频取证、3 级拆片档案、6 语言交互报告、慢放与拼装主入口
│   ├── analyzer_forensics.py                  # 媒体封装、音频波形/BPM、切镜与像素信号取证模块
│   ├── analyzer_render.py                     # 3 级 DOSSIER.md 拆片档案与 6 语种 viewer.html 渲染模块
│   └── skill_finder.py                        # 零依赖 6 语言开源视频工具检索器（离线索引 + GitHub 实时搜索）
├── data/
│   ├── ecosystem_index.json                   # 8 大赛道开源视频引擎、框架与 Agent 工具双语精选索引
│   └── analyzer_i18n.json                     # 6 语种可视化报告与 CLI 本地化语言包
└── guides/
    ├── 01-video-forensics-pipeline.md         # 视频逆向取证工作流
    ├── 02-visual-source-and-audio-guide.md    # 画面来源分类与音画核查
    ├── 03-dossier-and-prompt-reverse-guide.md # 3 级拆片档案与提示词反推
    ├── 04-production-fidelity-standards.md    # 高保真视频复刻工程标准
    ├── 05-bilingual-prompt-blueprints.md      # 中英双语提示词生产蓝图库
    ├── 06-code-video-director-sop.md          # 纯代码自主导演 6 步 SOP
    └── 07-open-source-video-ecosystem.md      # 开源视频生态 8 赛道与安全核查
```

---

## 快速安装与使用

### 1. 安装为本地 AI Agent Skill（GPT / Claude / Gemini / Muse / 豆包工作 / 千问 / MiniMax / Kimi 通用）

```bash
# Gemini / Antigravity / Muse / 通用 .agents 目录
git clone https://github.com/zhenbai123/GPT-code-video-skills.git ~/.agents/skills/video-code-studio

# Claude（Claude Code / Claude Desktop）
git clone https://github.com/zhenbai123/GPT-code-video-skills.git ~/.claude/skills/video-code-studio

# GPT（Codex CLI）
git clone https://github.com/zhenbai123/GPT-code-video-skills.git ~/.codex/skills/video-code-studio
```

> 豆包工作（电脑版工作模式）、千问（Qwen Code / 百炼 Agent）、MiniMax（MiniMax Agent / Coding Plan）、Kimi（Kimi Code / Kimi Agent）同样支持直接加载本仓库中的 `SKILL.md`、7 份核心手册（`guides/`）与零依赖 Python 工具脚本。

### 2. 命令行直接使用（零 pip 依赖 · 支持 6 语种自由切换）

支持语言代码：`zh-CN`、`zh-TW`、`en`、`es`、`ru`、`ja`。

```bash
# ① 视频逆向拆解、6 语言交互可视化报告、慢放拆解与本地时间线拼装
python3 scripts/video_analyzer.py analyze ref.mp4 -o out/ref --lang zh-CN
python3 scripts/video_analyzer.py digest out/ref --lang en
python3 scripts/video_analyzer.py merge-audit out/ref --reviewer agent --lang zh-CN
python3 scripts/video_analyzer.py inspect-window ref.mp4 -o out/ref --start 5.0 --end 7.0 --step 0.1 --speed 0.25
python3 scripts/video_analyzer.py assemble out/ref
python3 scripts/video_analyzer.py export-pdf out/ref
python3 scripts/video_analyzer.py config set lang zh-CN

# ② 检索开源视频工具（离线 8 赛道精选 + GitHub 公开仓库实时联网搜索）
python3 scripts/skill_finder.py --stats --lang zh-CN
python3 scripts/skill_finder.py -t engines --lang zh-CN
python3 scripts/skill_finder.py --live -q "remotion video agent skill" --min-stars 50 --lang en
python3 scripts/skill_finder.py --audit-checklist --lang zh-CN
```

---

## 开源许可

本项目以 [MIT License](./LICENSE) 开源发布。
