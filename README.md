# 人工智能训练师（三级）在线实操练习平台

面向「人工智能训练师（三级）」操作技能考核的本地练习平台：内置 40 道实操题，
提供网页内代码填空 + 真实 Python 执行 + 自动评分，文本题可接入大模型辅助评分，
并附带完整的 JupyterLab 在线作答环境。

> 题目与素材为公开考试资料，解析内容整理自
> [ai-trainer.nccloudservice.com](https://ai-trainer.nccloudservice.com/)，
> 仅供个人学习备考使用，请勿用于商业用途。

## 功能特性

- **40 道实操题**（1.1.1 – 4.2.5，覆盖全部章节）：试题单、评分细则、素材文件一览与下载
- **代码填空题（20 题）**
  - 网页内直接编辑代码单元格，支持**逐格单独运行**（输出与报错实时回显）或整卷运行评分
  - 服务端以 nbclient 在 uv venv 内核中**真实执行**（隔离工作目录、限时）
  - **双信号评分**：逐空与标准答案比对（按评分细则分值计分）∨ 所在单元格无错且输出与参考输出一致——等价写法也能得分
  - 可一键「在 Jupyter 中打开」到 JupyterLab 作答，保存后导回平台评分
- **文本/设计题（20 题）**：对照评分细则与参考答卷，由大模型（OpenAI 兼容接口均可）打分并给出逐项评语
- **作答记录**：自动保存、历史成绩曲线、「重做」一键清空重来
- **参考答案**：逐空参考填充 + 网站逐步解析（默认隐藏，需确认后查看）

## 快速开始

依赖：macOS / Linux、[uv](https://docs.astral.sh/uv/)、[pandoc](https://pandoc.org/)（仅重建答案时需要）。

```bash
git clone <本仓库>
cd practice-platform

./setup.sh          # 首次：创建 uv venv 并安装全部依赖（Python 3.12）
cp .env.example .env   # 按需修改配置（可选，见下表）
./start.sh          # 启动平台，访问 http://127.0.0.1:8600
./start-jupyter.sh  # （可选）启动 JupyterLab，端口 8601
```

## 配置（`.env`）

`start.sh` / `start-jupyter.sh` 启动时自动加载同目录 `.env`（模板见 `.env.example`），
命令行环境变量优先于 `.env`。**`.env` 已被 gitignore，不会进入仓库。**

| 变量 | 默认 | 说明 |
|---|---|---|
| HOST / PORT | 127.0.0.1 / 8600 | 平台服务地址（**请保持 127.0.0.1，服务无鉴权且会执行提交的代码**） |
| JUPYTER_HOST / JUPYTER_PORT / JUPYTER_TOKEN | 127.0.0.1 / 8601 / trainer-exam | JupyterLab 服务 |
| LLM_API_KEY | 空 | 文本题 AI 评分开关（不填则禁用） |
| LLM_BASE_URL | 空 | OpenAI 兼容接口地址（Z.ai / DeepSeek / 通义 / 智谱等均可） |
| LLM_MODEL | glm-4.6 | 评分使用的模型 |

示例：

```bash
LLM_API_KEY=你的key LLM_BASE_URL=https://api.z.ai/api/paas/v4 LLM_MODEL=glm-4.6 ./start.sh
```

## 模拟考试

- **官方模拟卷**：复现《第6部分 操作技能模拟试卷》6 道试题（25/15/20/15/20/5，共 100 分）
- **随机抽题模拟卷**：按《第1部分 认定方案》考核项目表从 40 题库随机组卷
  （业务分析 1.1∪1.2 抽一、2.1/2.2/3.1/3.2 各一、培训与指导 4.1∪4.2 抽一）
- 整卷 120 分钟计时，**可随时暂停退出、续考**；考试中隐藏参考答案/评分细则，交卷后解锁
- 计分与官方评分细则一致：代码题按细则配分分组加权，文字/报告部分 AI 对照细则评分
  （需配置 `LLM_API_KEY`），未配置时该部分标注“待评分”
- 60 分合格；历史成绩单可在「模拟考试」页回顾

## 目录结构

```
practice-platform/
├── setup.sh / start.sh / start-jupyter.sh   # 环境与启动脚本
├── requirements.txt                         # 考试环境依赖（numpy/pandas/sklearn/torch/opencv...）
├── materials/{qid}-素材/                    # 各题素材（数据集 + 骨架 notebook）
├── data/site/{qid}/                         # 各题页面（question/rubric/step-by-step/...）
├── answers/                                 # 逐空标准答案 + 参考 notebook（由脚本生成/校对）
│   └── overrides.json                       # 人工校对的个别复杂空位
├── server/
│   ├── app.py                               # FastAPI 后端（题目/保存/评分/重置/AI 评分/Jupyter 联动）
│   └── grader.py                            # 评分引擎（nbclient 执行 + 逐空/输出比对）
├── scripts/
│   ├── scrape_site.py                       # 抓取网站 40 题的题目/细则/解析/参考代码
│   └── build_answers.py                     # 参考代码 ↔ 骨架空位对齐，生成逐空标准答案
├── static/index.html                        # 前端单页应用（无构建工具）
├── attempts/          # 你的作答与成绩历史（gitignore）
└── work/              # 每次执行的工作目录（gitignore）
```

## 评分原理

1. **答案对齐**（离线，`scripts/build_answers.py`）：将网站 step-by-step 参考代码与骨架
   notebook 的 `_____` 空位逐行正则对齐（含宽松括号回退、纯空行邻行插值、
   SequenceMatcher 兜底），提取每空标准答案；分值来自骨架注释（如 `# 读取数据集 1分`），
   无注释时按空位均分，并归一到评分细则的合计配分。个别复杂空位以
   `answers/overrides.json` 人工校对。
2. **执行评分**（在线，`server/grader.py`）：学生代码以 nbclient 在 venv 内核中真实执行
   （每次运行在隔离的素材拷贝目录中，限时 180s）；每空得分 =
   字符串匹配（忽略空白与引号差异）∨（所在单元格无错 ∧ 整体 stdout 与参考一致）。
3. **参考输出**：执行填好答案的参考 notebook（与学生同一引擎，保证 pandas
   显示格式一致）；失败时兜底执行 step-by-step 脚本。

## 数据更新

网站内容更新后重新抓取并重建答案：

```bash
.venv/bin/python scripts/scrape_site.py
rm -f answers/*.ref_outputs.json
.venv/bin/python scripts/build_answers.py
```

## 安全提示

- 平台设计为**本机单人使用**：无鉴权、评分接口会执行提交的任意 Python 代码。
  请保持 `HOST=127.0.0.1`，不要暴露到公网。
- 文本题 AI 评分会把题目、评分细则、参考答卷与你的答案发送至所配置的大模型服务。

## 已知限制

- 20 道代码题的 355 个空位已 100% 对齐出标准答案；个别参考代码使用旧版 pandas API
  （如 `fillna(method='ffill')`），在新版 pandas 上参考输出兜底为脚本执行，不影响评分。
- AI 评分为参考性质，请对照评分细则复核。
- 评分引擎单线程执行（单用户场景）；并发评分会串行等待。

## License

平台代码以 [MIT](LICENSE) 协议开源；题目、素材与解析内容的版权归原作者/机构所有。
