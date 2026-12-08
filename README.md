# AI Engineer Mentor · 阶段四（记忆 + 多轮路由 + 推荐）

课程咨询助手：登录、会话管理、聊天记录、文件上传、知识库检索增强问答（RAG）、意图识别、网络搜索，
**外加本阶段新增的「对话历史管理与上下文记忆」「意图引导与多轮任务路由」「后续问题推荐」三个模块**，
一条提问由「记忆 → 指代消解 → 路由 → 执行 → 生成 → 推荐」串起来。

除 `.docx` 解析用到 `python-docx`、模型调用与网络检索用到 `requests` 外，其余均为 Python 标准库。

## 运行

```bash
cd E:\test.py\PBL
python app.py
```

浏览器打开 <http://127.0.0.1:8848>，输入任意用户名（如 `1`、`12345678912`）进入，也可以双击 `start.bat`。

知识库全站共用一份（所有账号看到同一批资料）；**删除知识库资料仅管理员可操作**，当前管理员账号是 `1`。

生成模型（可选）：程序会自动探测 OpenAI 兼容接口 `http://127.0.0.1:8080/v1`
（llama.cpp / vLLM 均可），也可用环境变量指定：

```bash
set AEM_LLM_BASE=http://127.0.0.1:8000/v1
set AEM_LLM_MODEL=qwen2.5-7b-instruct
set AEM_LLM_KEY=sk-local
```

网络搜索（可选）：默认用必应，若配置了 Tavily Key 会自动优先用 Tavily：

```bash
set TAVILY_API_KEY=tvly-xxxxxxxx
```

探测不到模型时**不会报错**：知识库类问题降级为检索摘要，联网类降级为实时结果摘录，闲聊类用规则回复，
多步问题降级为分步摘要，正文里都会标注降级原因。

## 阶段四需求对照

| 任务要求 | 实现位置 | 说明 |
| --- | --- | --- |
| **模块1：对话历史管理与上下文记忆** | `memory.py` | 三层记忆：长期事实（`user_memory`，键值对，跨会话）＋ 会话记忆（`session_memory`，本轮摘要 + 主题词）＋ 指代消解（把「它/这个/上面那个」补成具体对象再检索）|
| 不能每次都像第一次见到用户 | `memory.build_block` → `llm.build_prompt` | 每轮把【用户已知信息】【本会话已聊过】拼进 prompt；没有模型时也会用它做指代消解与推荐 |
| 参照 A2 的 `chat_history` 管理 | `memory.session_memory` / `update_summary` | 每轮刷新会话摘要（抽取式，取近几轮实义句）与主题词，`gap=1` 时回填上一轮，替代无边界塞满历史 |
| **模块2：意图引导与多轮任务路由** | `router.py` | 四步：预处理（分句 / 剥动作词）→ 复杂度判断（`simple` / `complex`）→ 起草流程（每步带 n、query、intent、tool、purpose）→ 执行；简单问题直接走原链路 |
| 判断不出意图时引导用户 | `router.missing_slot` + `clarify` | 只给动作词（如「帮我查一下」）、file 意图但没传文件、超短指代句、低置信度时，反问一句具体该查什么，而不是硬猜 |
| 多轮：追问沿用上文 | `router.route` 的 `followup` 判定 | 「继续」「详细说说」「再展开」等延续词不重新拆解，沿用上一条链路 |
| **模块3：后续问题推荐（非必做，已做）** | `recommend.py` | 模板 + 问题主体词抽取，按意图分 5 组模板（rag / web / file / chat / multi / memory）；前端渲染成 chips，点一下直接发问 |
| 保证已有功能稳定 | `test_integration.py` + `eval_intent.py` | 28 项集成用例全 PASS；意图主集 112/112、留出集 40/40、多轮 12/12 仍为 100% |
| **提交完整集成测试报告** | `docs/阶段四-集成测试报告.docx` | 各阶段问题与解决方案、各模块优化方案、各功能运行截图、心得体会 |

### 一次提问的处理流程

```
用户输入
  ├─ 写入 messages + 刷新会话摘要
  ├─ 抽取长期事实（称呼/城市/阶段/目标/背景/偏好）→ 命中则前端提示「已记入长期记忆」
  ├─ 指代消解：它/这个/上面说的 → 结合本会话主题词补全
  ├─ 路由：分句 → 复杂度
  │     ├─ simple  → 直接走阶段三的四类链路（rag / web / file / chat）
  │     ├─ complex → 起草 N 步计划 → 逐步取数 → 合并上下文 → 一次生成（无模型时分步摘要）
  │     └─ 缺槽位 → 反问（clarify）
  └─ 生成回答 → 推荐 3 条后续问题 → 前端渲染（意图标签 / 计划块 / 记忆提示 / 来源 chips / 推荐 chips）
```

### 路由与降级

| 情况 | 走什么 | 生成不可用时的降级 |
| --- | --- | --- |
| `rag` | `rag.search` → 知识库 Top-5 → 拼 prompt | 检索摘要 + 段号标注 |
| `web` | `websearch.search` → 结果拼上下文 | 实时结果摘录（标题、摘要、链接） |
| `file` | 只注入本会话最近上传文件正文 | 文件前 400 字摘录；没传文件时提示先去上传 |
| `chat` | 不检索、不带上下文 | 规则回复；若是自我介绍，先确认「已记住」并给下一步选项 |
| `multi_step` | 逐步执行各工具 → 合并 | 分步摘要（每步标工具与命中条数） |
| `clarify` | 不检索 | 反问补齐对象（如「今天成都天气」「最近 AI 新闻」） |

### 评测与测试怎么跑

```bash
python test_integration.py       # 阶段一~四全量集成测试，28 项，退出码 0 表示全通过
python test_integration.py --json > docs/integration_test_result.json
python eval_intent.py            # 意图主集 112 条 + 多轮 12 条
python eval_intent_holdout.py    # 留出集 40 条（未参与调规则）
```

### 阶段一/二/三基础功能对照（沿用）

| 任务要求 | 实现位置 |
| --- | --- |
| 界面由顶栏、侧栏、主聊天区构成 | `static/index.html` + `static/style.css` |
| 顶栏显示当前用户名、登出回登录页 | `.topbar` / `#logout-btn` → `POST /api/logout` |
| 侧栏新建对话、历史对话按时间分组 | `#new-session-btn`；`今天/昨天/前7天/更早` |
| 删除会话、编号顺延 | `DELETE /api/sessions/{id}` |
| 上传文件（32M、多格式） | 前端校验 + `POST /api/sessions/{id}/upload` |
| 知识库预处理→索引 | `rag.extract_text` → `chunk_text`（420 字 / 60 重叠）→ `index_document` |
| 相似度查询返回结果 | `rag.search`：TF-IDF 余弦 + 查询词覆盖率（各 50%），Top-5、阈值 0.03 |
| 检索结果注入 prompt | `rag.build_context` 拼 `[资料i]（来源：文件名 第n段）` |
| 意图识别（≥98%） | `intent.py` 规则打分 4 类；主集 / 留出集 / 多轮均 100% |
| 网络搜索模块 | `websearch.py`：Tavily → 必应 → 百度，多版 query 择优 + IDF 重排 + 领域词模板 |
| 前端展示意图与来源 | 意图徽标 + 来源 chips（资料段号 / 网页链接） |

## 目录结构

```
PBL/
├── app.py                     # 后端：鉴权、会话/消息/文件/知识库、记忆+路由+生成+推荐
├── memory.py                  # 阶段四：长期事实 / 会话摘要 / 指代消解
├── router.py                  # 阶段四：预处理、复杂度判断、计划、引导反问、追问识别
├── recommend.py               # 阶段四：后续问题推荐（模板 + 主体词）
├── intent.py                  # 阶段三：意图识别（规则打分，4 类）
├── websearch.py               # 阶段三：网络搜索（Tavily → Bing → 百度）
├── rag.py                     # 解析 / 切片 / TF-IDF 索引 / 检索 / 上下文拼装
├── llm.py                     # OpenAI 兼容调用，自动探测本地服务，失败降级
├── eval_intent.py             # 意图主评测集（112 条 + 多轮 12 条）
├── eval_intent_holdout.py     # 留出集（40 条）
├── test_integration.py        # 阶段四：全量集成测试（26 项）
├── shot.py                    # 生成报告截图（Chrome CDP 驱动真实界面）
├── start.bat                  # 一键启动
├── static/                    # 登录页 + 主界面 + 知识库面板
├── data/                      # app.db、uploads/
└── docs/                      # 验收说明、评测结果、报告、截图（docs/shots/）
```

## 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/login` / `/api/logout` | 登录（写 Cookie 令牌）/ 登出 |
| GET | `/api/me` | 当前用户名 |
| GET | `/api/sessions` | 按时间分组返回会话列表 |
| POST | `/api/sessions` | 新建会话，命名「会话N」 |
| DELETE | `/api/sessions/{id}` | 删除会话并重排编号 |
| GET | `/api/sessions/{id}/messages` | 消息列表（含 `sources`、`meta`） |
| POST | `/api/sessions/{id}/messages` | 提问 → 记忆 → 路由 → 执行 → 生成 → 推荐；返回 `reply / sources / engine / intent / plan / suggestions / memory / route` |
| POST | `/api/sessions/{id}/upload` | 上传并解析，返回 `chars / parse_error` |
| GET | `/api/sessions/{id}/memory` | **本会话记忆视图**：长期事实、会话摘要与主题词 |
| POST | `/api/route` | **只看路由结果**：`{query}` → action（answer / plan / clarify）、level、plan 步骤 |
| POST | `/api/intent` | 只看意图识别结果（阶段三） |
| POST | `/api/web/search` | 只看网络搜索模块返回（阶段三） |
| GET | `/api/kb` | 文档列表、片段总数、模型是否可用、`can_manage` |
| POST | `/api/kb/upload` | 上传知识库文件：解析 → 切片 → 建索引（全站共用） |
| DELETE | `/api/kb/docs/{id}` | 删除知识库文档（仅管理员账号） |
| POST | `/api/kb/search` | 只跑检索、不生成 |
| GET | `/api/demo-login?user=xxx` | 演示/截图用免密登录，建会话后跳首页 |
| GET | `/api/health` | 健康检查 |

## 数据表

- `users / sessions / messages(id, session_id, role, content, created_at, meta)`
- `files(id, session_id, filename, stored_path, size, created_at, text)`
- `kb_docs(id, user_id, filename, chars, chunk_count, created_at)` / `kb_chunks(id, doc_id, user_id, seq, text, terms)`
- **`user_memory(id, user_id, key, value, source, updated_at)`**：长期事实，`UNIQUE(user_id, key)`
- **`session_memory(session_id, summary, topics, updated_at)`**：会话摘要与主题词

## 已知限制

- 检索是 TF-IDF 词频匹配，不是语义向量检索：同义改写召回较弱（例如知识库里只写了 `chunk_size=1000` 的代码片段，
  问「切片怎么定」只能召回这段代码）。下一步换 embedding / Rerank 才治本。
- 长期事实靠规则模板抽取（`我叫X` / `我在X工作` / `我想转做X` 等），句式差别大时会漏抽；可用模型二次抽取补齐。
- 会话记忆是抽取式摘要，不做压缩改写；长会话（>20 轮）摘要会以最近几轮为主。
- 多步计划只覆盖「同一轮内多件事」和「下一轮追问沿用」，不支持跨轮暂停/续跑的计划队列。
- 生成模型未启动时多步回答是分步摘要拼接，语气与衔接不如模型融合。
- 网络搜索默认走必应：连续高频请求会被限流，行业/就业类长句常只回通用介绍页；此时系统按实体覆盖率判定低相关，直接说「没找到对得上的结果」而不是拿通用页凑答案。配置 `TAVILY_API_KEY` 后明显好转。
- 登录不做密码校验（需求中「登录界面不做要求」）。
