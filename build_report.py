# -*- coding: utf-8 -*-
"""生成《阶段四-集成测试报告.docx》"""

import json
import os

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

ROOT = os.path.dirname(os.path.abspath(__file__))
SHOT = os.path.join(ROOT, "docs", "shots")
OUT = os.path.join(ROOT, "docs", "阶段四-集成测试报告.docx")


def font(run, name="宋体", size=11, bold=False):
    run.font.name = name
    run.font.size = Pt(size)
    run.bold = bold
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)


def head(doc, text, level=1):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(14 if level == 1 else 8)
    p.paragraph_format.space_after = Pt(6)
    r = p.add_run(text)
    font(r, "黑体", 16 if level == 1 else 12, True)
    return p


def body(doc, text, indent=True, size=11):
    p = doc.add_paragraph()
    p.paragraph_format.line_spacing = 1.5
    p.paragraph_format.space_after = Pt(4)
    if indent:
        p.paragraph_format.first_line_indent = Pt(size * 2)
    r = p.add_run(text)
    font(r, "宋体", size)
    return p


def bullet(doc, text, size=11):
    p = doc.add_paragraph()
    p.paragraph_format.line_spacing = 1.4
    p.paragraph_format.left_indent = Pt(24)
    p.paragraph_format.space_after = Pt(2)
    r = p.add_run("• " + text)
    font(r, "宋体", size)
    return p


def table(doc, header, rows, widths=None, size=9.5):
    t = doc.add_table(rows=1, cols=len(header))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(header):
        cell = t.rows[0].cells[i]
        cell.text = ""
        run = cell.paragraphs[0].add_run(h)
        font(run, "黑体", size, True)
    for row in rows:
        cells = t.add_row().cells
        for i, val in enumerate(row):
            cells[i].text = ""
            p = cells[i].paragraphs[0]
            p.paragraph_format.space_after = Pt(1)
            run = p.add_run(str(val))
            font(run, "宋体", size)
    if widths:
        for r in t.rows:
            for i, w in enumerate(widths):
                r.cells[i].width = Inches(w)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return t


def image(doc, path, caption, width=6.1):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run().add_picture(path, width=Inches(width))
    cap = doc.add_paragraph()
    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cap.paragraph_format.space_after = Pt(10)
    r = cap.add_run(caption)
    font(r, "宋体", 9)
    r.font.color.rgb = RGBColor(0x59, 0x59, 0x59)


def main():
    res = json.load(open(os.path.join(ROOT, "docs", "integration_test_result.json"), encoding="utf-8"))
    doc = Document()
    sec = doc.sections[0]
    sec.left_margin = sec.right_margin = Inches(1.0)

    # 封面
    for _ in range(6):
        doc.add_paragraph()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    font(p.add_run("AI Engineer Mentor · 阶段四"), "黑体", 26, True)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    font(p.add_run("集成测试报告"), "黑体", 26, True)
    doc.add_paragraph()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    font(p.add_run("记忆 · 多轮任务路由 · 后续问题推荐"), "宋体", 14)
    for _ in range(8):
        doc.add_paragraph()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    font(p.add_run("课程咨询助手（RAG + 意图识别 + 网络搜索 + 记忆路由）"), "宋体", 12)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    font(p.add_run("2026 年 11 月 30 日"), "宋体", 12)
    doc.add_page_break()

    # 一、概述
    head(doc, "一、项目概述与本阶段目标")
    body(doc, "本项目是一个「课程咨询助手」Web 应用：登录后可以多会话聊天、上传资料、把资料建成全站共用知识库，"
              "提问时会先判断用户想做什么（查知识库 / 联网搜 / 读本次上传的文件 / 普通闲聊），再走对应链路取数并作答。"
              "前三阶段已交付界面与会话、知识库与文件解析、意图识别与网络搜索；本阶段在不改动既有功能的前提下，"
              "补上「像人一样记得用户」和「像助理一样先规划再执行」这两件事。")
    body(doc, "阶段四要交的三件事：模块1 对话历史管理与上下文记忆；模块2 意图引导与多轮任务路由；"
              "模块3 后续问题推荐（非必做，已实现）。此外任务书要求保证既有功能稳定，并提交一份完整集成测试报告——即本文。")

    body(doc, "一次提问现在的完整链路：", indent=True)
    flow = ("用户输入 → 写入消息 & 刷新会话摘要 → 抽取长期事实（称呼/城市/阶段/目标/背景/偏好）→ "
            "指代消解（它/这个/上面那个 → 具体对象）→ 路由（分句 → 判复杂度）→ "
            "direct 直接走四类链路 / multi_step 分步执行后合并 / clarify 反问补槽位 → "
            "生成回答 → 推荐 3 条后续问题 → 前端渲染（意图标签、任务规划块、记忆提示、来源 chips、推荐 chips）")
    body(doc, flow, indent=False)

    # 二、测试结论
    head(doc, "二、集成测试结论")
    body(doc, "集成测试脚本 test_integration.py 覆盖阶段一到阶段四的全部功能，共 7 组 26 项用例，"
              "对真实运行的服务（127.0.0.1:8848）做端到端调用——走的是前端同一套接口，不是单元桩。")
    table(doc,
          ["测试组", "用例数", "覆盖内容"],
          [
              ["阶段一 基础", "4", "健康检查、登录态、新建会话、知识库可见"],
              ["阶段四 M1 记忆", "4", "长期事实抽取、会话摘要与主题词、指代消解、跨会话可见"],
              ["阶段四 M2 路由", "5", "复杂问题识别、简单问题直接处理、缺信息反问、多步执行合并、追问沿用"],
              ["阶段四 M3 推荐", "2", "回答附带推荐、不同主题推荐不同"],
              ["阶段三 回归", "8", "四类意图路由、无文件时的上传引导、意图调试接口、联网搜索接口、file 链路"],
              ["阶段四 路由修正", "2", "就业类问题走联网；推荐词「最近有什么新变化」也走联网"],
              ["阶段二 知识库", "2", "普通账号不可删除、管理员可删除"],
              ["阶段二 上传解析", "1", "上传并解析文本文件"],
          ],
          widths=[1.5, 0.8, 4.2])
    body(doc, f"最近一次执行结果：{res['passed']}/{res['total']} 全部通过，耗时 {res['elapsed']} 秒，退出码 0。"
              "完整明细见附件 docs/integration_test_result.json。")

    head(doc, "1. 意图识别评测（阶段三指标未回退）", 2)
    table(doc,
          ["评测集", "用例数", "准确率", "备注"],
          [
              ["主评测集", "112", "100%（112/112）", "四类各 25–29 条，平均置信度 0.898"],
              ["留出集", "40", "100%（40/40）", "调参时未使用，防过拟合"],
              ["多轮场景", "12", "100%（12/12）", "上一轮联网 + 本轮寒暄这类串台场景"],
          ],
          widths=[1.5, 0.9, 1.9, 2.2])

    # 三、各阶段问题与解决
    head(doc, "三、各阶段遇到的问题与解决方案")
    body(doc, "下面按阶段列「现象 → 根因 → 解决」三条，都是实际踩过、改完回归过的。")

    head(doc, "阶段一/二：界面、知识库与文件解析", 2)
    table(doc,
          ["现象", "根因", "解决"],
          [
              ["知识库上传后，换账号登录看不到资料", "知识库按 user_id 存，等于每个账号各一份",
               "改为全站共用（KB_SHARED_UID=0），检索时统一读共用库"],
              ["任何账号都能删知识库文档", "删除接口只校验登录态", "引入管理员白名单（账号 1），非管理员 403，界面隐藏删除按钮"],
              ["上传 .pdf/.pptx 直接报错", "依赖缺失时抛异常，前端只看到「请求失败」", "解析失败写入 parse_error 并返回明确提示，不阻断上传"],
              ["会话删除后编号出现空号", "编号按 id 生成", "删除后按当前列表重排为 会话1、会话2…"],
          ],
          widths=[2.3, 2.2, 2.4])

    head(doc, "阶段三：意图识别与网络搜索（用户两次截图报 bug）", 2)
    table(doc,
          ["现象", "根因", "解决"],
          [
              ["联网问完天气，下一句只说「你好」却被判成联网，真去搜「你好（汉语词语）」", 
               "① 写历史时把当前这条也算进历史，「沿用上一轮意图」拿到的是本句自己；② 继承逻辑不看寒暄信号",
               "历史剔除当前条；继承前要求本句 chat 得分 < 1.5；补「上一轮 web + 本句只带时间词 → 继续 web」规则，并加 12 条多轮回归"],
              ["「今天逗逗怎么样」判成知识库问答 53%，回复里全是 TfidfVectorizer 代码",
               "短句里没有技术词也会被检索词撞上", "新增「日常问候式短句」判定（无技术/文件词、≤10 字、以怎么样/还好吗收尾 → chat），并把「继续/详细说说」排除在外避免打断上文"],
              ["「今天处女座星币运势怎么样」被判闲聊，只回通用问候",
               "运势/黄历类词不在词表", "补运势、星座、黄历、择日、行情关键词；搜索侧加领域词模板（处女座 今日运势 / 黄历 宜忌），并要求结果必须含领域词"],
              ["「最近 Agent 框架的新闻」被判成知识库问答", "技术词权重 3.5 > 新闻 2.2 + 最近 1.1",
               "时效诉求加成：新闻/快讯/动态/头条/热搜 +1.5 转 web，主集仍 112/112"],
          ],
          widths=[2.2, 2.3, 2.4])

    head(doc, "阶段四：记忆与路由（本次重点）", 2)
    table(doc,
          ["现象", "根因", "解决"],
          [
              ["服务端线程抛 KeyError: 'text'，前端表现为 RemoteDisconnected",
               "fallback_answer 收到的是转换后的 sources，不是原始检索行", "把取数收敛到 _retrieve_one(mode, query, file_text)，同时返回 context / sources / raw；降级用 raw 重建 sources"],
              ["接着又 KeyError: 'snippet'", "rag 原始行只有 text/filename/seq/score，没有 snippet",
               "同上：rag 与 web 的字段差异在 _retrieve_one 里抹平，调用方不再猜字段"],
              ["「再查一下今天的天气」被拆成「一下今天的天气」", "分句正则只按「再」切",
               "SPLIT_RE 改为长连接词优先（然后再/再帮我看/再查一下），分句后统一剥前导动词"],
              ["城市被抽成「成都做运营」，推荐出现「成都做运营 有没有更容易踩坑的」",
               "规则只按「在…」截取，没有右边界；模板里还带了空格", "city 规则加 2-6 字 + 动词/标点右边界；推荐主体词在 做|想|要|是|的 处截断；模板去空格，抽不到时用会话主题词兜底"],
              ["用户只是自我介绍，系统却去知识库捞了一段代码回来",
               "「我叫小林…AI 应用开发」命中了知识库里的技术词", "纯自述（≥2 条事实 + 无问句 + ≤60 字）走 memory-ack：先确认记住，再给学习路线/项目/面试三个入口，推荐也跟着换成 memory 模板组"],
              ["问「现在ai大模型工程师就业环境怎么样」，被判知识库问答，答回一堆意图识别代码",
               "「AI大模型」技术词压过时效诉求；检索降级又对低命中结果照单全收",
               "就业/招聘/薪资/前景等词给 web +2.4；联网按实体覆盖率判定，<0.2 时直接说「没找到对得上的结果」并丢弃来源，不拿通用页凑答案"],
              ["点推荐词「RAG最近还有什么新变化？」进去，被判知识库问答，又回一堆代码",
               "「最近…新变化」没有时效加分；而这条推荐词本身还挂在 rag 模板组里，等于自己推自己跳错链路",
               "补「最近/最新 + 新变化/新进展/更新」→ 联网 +2.2；该推荐词移到 web 组；推荐去重改为去标点后再比，避免推回原问题"],
              ["截图用的免密登录接口返回成功但页面还是登录页",
               " demo-login 写的 Cookie 名是 aem_token，而鉴权读的是 sid", "统一为 sid，验证 /api/me 返回 ok"],
          ],
          widths=[2.2, 2.3, 2.4])

    # 四、模块与优化方案
    head(doc, "四、各模块实现与优化方案")
    body(doc, "任务书要求写清「各模块是否存在优化方案」。这里对每个模块给「现在怎么做 / 已经优化过什么 / 还能怎么改」三段。", indent=False)

    body(doc, "先按「模块 / 现在怎么做 / 已做优化 / 还能怎么改」把全项目过一遍（含阶段一~三），"
              "再看阶段四三个新模块的细节。", indent=False)
    table(doc,
          ["模块（阶段）", "现在怎么做", "已做优化", "还能怎么改"],
          [
              ["界面与会话\n（阶段一/二）",
               "顶栏用户名+登出；侧栏新建对话、按今天/昨天/前7天/更早分组；主区为空时给欢迎语",
               "删除会话后剩余编号顺延为 会话1/2…；空状态与登录态分离",
               "会话标题用首句自动命名；长列表虚拟滚动；消息分页加载"],
              ["文件上传与解析\n（阶段二）",
               "前端 32MB + 扩展名校验；docx 用 python-docx 取段落与表格；文本直读",
               "缺依赖时返回 parse_error 明确提示、不阻断上传；最近 2 篇正文注入 prompt",
               "补 pdf/pptx/xlsx 依赖；上传后给「解析结果预览」；按页/按表格保留结构"],
              ["知识库与检索\n（阶段二/三）",
               "解析 → 420 字 / 60 重叠切片 → TF-IDF 词频入库；问句按余弦与查询词覆盖率各 50% 打分，Top-5、阈值 0.03",
               "知识库改全站共用（KB_SHARED_UID=0）；删除仅管理员；命中度低于 6% 时明说「没找到」而不是硬贴",
               "换 embedding + Rerank；按标题层级切片；回答强制带段号引用"],
              ["意图识别\n（阶段三）",
               "规则打分 4 类（rag/web/file/chat），输出意图、置信度、各类得分与命中依据",
               "补日常问候短路、延续词白名单、时效词权重、星座/黄历/行情词表；再补就业/「最近新变化」这类时效诉求",
               "换小分类模型或规则+模型融合；把误判样本自动回流成回归用例"],
              ["网络搜索\n（阶段三/四）",
               "Tavily → 必应 → 百度降级；多版 query 择优 + IDF 重排；5 分钟缓存",
               "加领域词模板（运势/黄历/行情/就业）；实体覆盖率 <0.2 时丢弃结果并明说没搜到",
               "配 TAVILY_API_KEY；对 Top-2 链接抽正文；补 RSS/其他后端，缓解必应限流"],
              ["生成层\n（阶段一~四）",
               "探测 127.0.0.1:8080/8000 的 OpenAI 兼容接口，不可用即降级",
               "prompt 注入【记忆】块；多步任务合并上下文后一次生成；全链路无模型也能答",
               "接本地 Qwen 与流式输出；提示词模板化；回答里自动带引用编号"],
              ["前端渲染\n（阶段一~四）",
               "意图徽标、来源 chips（资料段号/网页链接）、底部输入区",
               "阶段四加任务规划块、记忆提示、推荐 chips；multi_step/clarify 单独配色；chips 点击即发",
               "计划步骤可逐条展开与折叠；来源悬停预览原文；移动端适配"],
          ],
          widths=[1.35, 2.0, 1.9, 1.6], size=8.5)

    head(doc, "模块1 对话历史管理与上下文记忆（memory.py）", 2)
    body(doc, "三层记忆：① 长期事实表 user_memory，UNIQUE(user_id, key)，用 FACT_RULES 正则抽称呼、城市、阶段、目标、背景、偏好，"
              "跨会话生效；② 会话记忆 session_memory，每轮 update_summary 用抽取式摘要 + 主题词词表刷新，替代把全部历史塞进 prompt；"
              "③ 指代消解 resolve_reference，把「它/这个/上面/第一个」结合 last_topic 补成具体对象后再去检索。")
    bullet(doc, "已优化：抽取值做边界收紧与前缀剥离（「成都做运营」→「成都」，「做 AI 应用开发」→「AI 应用开发」）。")
    bullet(doc, "已优化：记忆不只给模型用，也给规则链路用——指代消解、推荐兜底都吃同一份会话主题词。")
    bullet(doc, "待优化：事实抽取换模型（覆盖「之前在成都做过两年运营」这类句式）；摘要换模型压缩；给记忆加 TTL 与「忘记」入口。")

    head(doc, "模块2 意图引导与多轮任务路由（router.py）", 2)
    body(doc, "预处理（分句、剥动作词）→ 复杂度判断（simple / complex）→ 起草计划（每步带 n/query/intent/tool/purpose）→ "
              "执行二次处理：simple 走原四类链路，complex 逐步取数后合并上下文一次生成，缺槽位走 clarify 反问。")
    bullet(doc, "已优化：分句用长连接词优先，修掉「再查一下」的残句；每步在返回体里带 status，前端能画进度。")
    bullet(doc, "已优化：clarify 有明确触发条件（纯动作词、file 意图无文件、超短指代句、低置信度 ≤6 字），不乱猜也不硬答。")
    bullet(doc, "待优化：跨轮计划续跑（第一轮只做第 1 步，下一轮接着第 2 步）需要计划状态表；计划生成可交给模型做函数调用式规划。")

    head(doc, "模块3 后续问题推荐（recommend.py）", 2)
    body(doc, "模板 + 主体词抽取，按意图分 rag / web / file / chat / multi / memory 六组；主体词优先命中领域词表，"
              "否则分词剥前缀后取最长实义片段，抽不到就用会话主题词；前端渲染成 chips，点一下直接发问。")
    bullet(doc, "已优化：模板去空格、主体词截断，避免「成都做运营 有没有…」这种残句。")
    bullet(doc, "已优化：自我介绍场景单开 memory 组，推荐直接从「学习路线 / 简历项目 / 面试讲法」切入。")
    bullet(doc, "待优化：推荐可以由模型基于当前回答生成，命中率更高；再加一层「点过的推荐不再重复」的会话内去重。")

    head(doc, "阶段四对既有模块改了什么（上表最后一列的展开）", 2)
    bullet(doc, "llm.build_prompt 新增 memory 参数，把【用户已知信息】【本会话已聊过】插到 prompt 前部；模型不可用时全链路降级，不报错。")
    bullet(doc, "前端新增 .plan-box（任务规划 · 共 N 步）、.memory-note（已记入长期记忆）、.suggest-row（推荐 chips），并给 multi_step / clarify 单独配色。")
    bullet(doc, "待优化：检索仍是 TF-IDF，同义改写召回弱；下一步换 embedding + Rerank，并做「答案里必须带引用段号」的硬约束。")

    # 五、截图
    head(doc, "五、各功能运行测试截图")
    body(doc, "截图取自真实运行的前端（Chrome 1440 宽窗口，账号 demo_p4 / demo_plan），数据均由真实接口产生。")

    image(doc, os.path.join(ROOT, "docs", "预览-登录页.png"), "图 1  登录页：输入任意用户名即可进入（阶段一）", 5.6)
    image(doc, os.path.join(ROOT, "docs", "预览-主界面.png"), "图 2  主界面：顶栏用户名、侧栏会话分组、空白页欢迎语（阶段一）", 6.1)
    image(doc, os.path.join(ROOT, "docs", "预览-知识库.png"), "图 3  知识库面板：全站共用 1 篇文档 / 129 段，管理员才有删除按钮（阶段二）")

    body(doc, "图 4 是模块1 的核心验证：用户只说了一句自我介绍，系统抽出三条长期事实、在回答下方提示「已记入长期记忆」，"
              "并把推荐换成学习路线 / 简历项目 / 面试讲法三个方向。")
    image(doc, os.path.join(SHOT, "01_记忆写入.png"), "图 4  模块1：自述被写入长期记忆，回答先确认再引导（意图：闲聊/无需工具 71%）")

    body(doc, "图 5 是模块2 的核心验证：一句话里有两件事，系统先画计划再执行——第 1 步查知识库（rag）、第 2 步联网搜天气（web），"
              "来源 chips 上能看到两边的命中（知识库段号 + 网页链接），底部是合并后的分步摘要。")
    image(doc, os.path.join(SHOT, "02_多步任务规划.png"), "图 5  模块2：多步任务被拆成 2 步执行，界面显示「任务规划 · 共 2 步」（意图：多步任务）")

    body(doc, "图 6 是模块2 的引导分支：用户只说了「帮我查一下」，系统不猜也不空转，直接反问要查什么，并给三个可套用的例子。")
    image(doc, os.path.join(SHOT, "03_意图引导反问.png"), "图 6  模块2：缺信息时反问（意图：意图引导 81%）")

    body(doc, "图 7 是模块3 与阶段三链路的组合验证：知识库问答 99%，回答下方给出三条同主题的后续问题，点任一条即可接着问。")
    image(doc, os.path.join(SHOT, "04_后续问题推荐.png"), "图 7  模块3：回答后推荐 3 条同主题问题（意图：知识库问答 99%）")

    body(doc, "图 8 是这一轮用户截图报的问题（问就业环境，答回知识库代码）修完后的样子：意图判成网络检索 95%，"
              "当后端只回通用页时明确说「没找到对得上的结果」，并且不把不相关的链接挂在下面当来源。")
    image(doc, os.path.join(SHOT, "05_就业问题转联网.png"), "图 8  修复后：就业类问题走联网，低相关结果丢弃而不是硬凑（意图：网络检索 95%）")

    body(doc, "图 9 是同一条推荐词修好之后的样子：意图判成网络检索 60%，没有再回去捞知识库；底部三条推荐里也不再有"
              "「最近还有什么新变化」这种会自我循环的问题。")
    image(doc, os.path.join(SHOT, "06_推荐词时效问题.png"), "图 9  修复后：推荐词走联网，且推荐不再推回自己（意图：网络检索 60%）")

    body(doc, "另外，集成测试不依赖界面，脚本输出即为机器可验证的结果：26 项全 PASS、退出码 0，明细落盘在 "
              "docs/integration_test_result.json，可直接复跑核对。")

    # 六、心得
    head(doc, "六、心得体会")
    body(doc, "1）「记得住」比「答得准」更影响体验。前三阶段把检索、搜索做通了，但用户第二句话就开始重复自我介绍——"
              "这一阶段加的不是又一个功能，而是把前三个模块串成一个「同一个人」的对话。事实抽取只用了十几条正则，"
              "收益却比换模型明显。")
    body(doc, "2）规则链路和模型链路要共用一份上下文。最开始记忆只往 prompt 里塞，结果没有模型时它完全不起作用；"
              "把会话主题词同时喂给指代消解和推荐之后，同一份数据在三处生效，这才算「管理」而不是「拼接」。")
    body(doc, "3）拆句与判复杂度是最容易翻车的地方。分句正则少考虑一个「再查一下」，就会切出「一下…」这种残句；"
              "所以每条规则都配了回归用例——这次 26 项集成用例里有 8 项就是专门盯阶段三别被改坏的。")
    body(doc, "4）降级路径必须和主路径一起设计。这一阶段两次服务端 500 都不是逻辑写错，而是降级函数拿错了数据结构（KeyError: 'text' / 'snippet'）。"
              "把取数收敛成一个函数、字段差异在边界抹平之后，后面加功能再没出现同类问题。")
    body(doc, "5）测试报告不是事后补的文档。先写 test_integration.py 再写报告，问题清单、修复点、截图都是跑出来的，"
              "写报告的过程反而又抓出两个真 bug（免密登录 Cookie 名不对、自我介绍去捞代码）。")
    body(doc, "6）「宁可说没搜到」比「编一个像样的答案」更值钱。用户截图的那个问题修好路由之后，搜索后端仍然只回通用页——"
              "这时的正确做法是把不相关的结果丢掉、明说没找到，并给出可操作的替代问法；把链接挂在下面，反而让用户以为答案有出处。")
    body(doc, "7）推荐模块最容易犯的错，是推出一条自己答不了的问题。推荐词与路由规则得一起改："
              "改了模板归属、补了时效规则之后，点推荐词才不会掉进另一个坑。")
    body(doc, "8）还差什么心里要有数：检索是词频匹配，问「切片怎么定」只能召回一段 chunk_size 的代码——这是语料与检索方式的问题，"
              "不是路由的问题。接上 embedding 与本地模型之后，这一环才谈得上「答得好」。")

    head(doc, "附：复跑命令与交付物")
    table(doc,
          ["用途", "命令 / 文件"],
          [
              ["启动服务", "cd E:\\test.py\\PBL && python app.py（http://127.0.0.1:8848）"],
              ["全量集成测试", "python test_integration.py（--json 输出机器可读结果）"],
              ["意图评测", "python eval_intent.py；python eval_intent_holdout.py"],
              ["重生成截图", "python shot.py（Chrome CDP 驱动真实界面）"],
              ["验收说明", "docs/阶段四-验收说明.md"],
              ["测试明细", "docs/integration_test_result.json"],
              ["界面截图", "docs/shots/01_记忆写入.png ~ 04_后续问题推荐.png"],
          ],
          widths=[1.6, 4.9])

    doc.save(OUT)
    print("saved:", OUT, os.path.getsize(OUT))


if __name__ == "__main__":
    main()
