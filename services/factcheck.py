"""Evidence-bound reply checking; deterministic business results take precedence over model prose."""
import re

CITATION=re.compile(r'(?<![A-Za-z0-9_-])(?:U[0-9a-f]{10}|\d{2})-\d{2}-\d{2}(?![A-Za-z0-9_-])',re.I)
NUMBER=re.compile(r'(?:[¥￥]\s*[\d,]+(?:\.\d+)?|(?<![A-Za-z0-9])\d[\d,]*(?:\.\d+)?\s*(?:元|块|GB/s|TBW|GB|TB|W|mm|FPS|帧(?:/秒)?|MHz|GHz|MT/s|GT/s|Hz|ms|V|°C|℃)(?![A-Za-z]))',re.I)
MODEL=re.compile(r'(?<![A-Za-z0-9])(?:RTX|GTX|RX)\s*\d{4,5}(?:\s*(?:Ti|SUPER|XT|XTX))?(?![A-Za-z0-9])|(?<![A-Za-z0-9])Ryzen\s*[3579]\s*\d{4,5}(?:X3D|[XFG])?(?![A-Za-z0-9])|(?<![A-Za-z0-9])(?:Core\s*)?i[3579][-\s]?\d{4,5}(?:KF|KS|[KFT])?(?![A-Za-z0-9])',re.I)


def normalized(text):
    return re.sub(r'[\s,，*`_-]+','',str(text).lower()).replace('￥','¥')


def numeric_claims(text):
    return {normalized(m.group()) for m in NUMBER.finditer(text)}


def collected_sources(sources, trace):
    docs={}
    for item in sources or []:
        if isinstance(item,dict) and item.get('citation'): docs[item['citation']]=item
    for e in trace:
        if e['name']=='search_hardware_knowledge' and e['status']=='成功' and isinstance(e.get('result'),list):
            for item in e['result']:
                if item.get('citation'): docs[item['citation']]=item
    return list(docs.values())


def latest(trace,name):
    return next((e['result'] for e in reversed(trace) if e['name']==name and e['status']=='成功'),None)


def format_compatibility(report):
    details='\n'.join(f"- **{r['rule']} · {r['status']}**：{r['detail']}" for r in report['checks'])
    return f"### 检测结果：{report['status']}\n{details or '目前仅识别到一个配件。'}\n\n待补齐：{'、'.join(report['missing']) or '无'}。\n\n{report['note']}"


def source_excerpt(docs):
    if not docs:
        return '当前任务缺少可核验的工具或知识库依据，请补充目录型号或具体问题。'
    return '已根据本轮实际检索结果整理参考依据：\n\n'+'\n\n'.join(
        f"**{d['source']} / {d['section']} [{d['citation']}]**\n\n{d['content']}" for d in docs[:3])+'\n\n具体型号和参数可通过硬件查询或兼容性检查进一步核对。'


def check_reply(text, question, trace, sources, profile, verification=None):
    from stages.offline_demo import format_plan_summary, format_hardware_comparison, component_query
    from services.diagnosis import format_diagnosis
    from services.configuration_editor import format_component_adjustment
    from services.clarification import is_knowledge_question
    docs=collected_sources(sources,trace)
    # Prefer the exact same retrieval result the Agent used when rendering recommendation summaries.
    agent_docs=latest(trace,'search_hardware_knowledge') or sources or []
    result=latest(trace,'recommend_builds')
    canonical=None; method='显式陈述与来源检查'; issues=[]
    if verification=='failed':
        return text,{'method':'基础方案校验未通过','corrected':False,'issues':['推荐尚未完成验证'],'citations':[],'scope':'工作流结束时提示重新生成'},'跳过'
    if (adjusted:=next((event.get('result') for event in reversed(trace) if event['name']=='adjust_component_price'),None)) is not None:
        canonical=format_component_adjustment(adjusted); method='定向配件调整工具结果对齐'
    elif isinstance(result,dict) and not is_knowledge_question(question):
        canonical=format_plan_summary(result,profile,agent_docs) if result.get('plans') else result.get('message',text)
        method='结构化推荐结果对齐'
    elif (result:=latest(trace,'compare_hardware')) is not None:
        canonical=format_hardware_comparison(result); method='单品对比工具结果对齐'
    elif (result:=latest(trace,'diagnose_pc')) is not None:
        canonical=format_diagnosis(result,sources); method='规则诊断工具结果对齐'
    elif (result:=latest(trace,'export_build')) is not None:
        canonical=f"{result['message']}\n\n文件：**{result['filename']}**，{result['bytes']/1024:.1f} KB。"; method='实际导出结果对齐'
    elif (result:=latest(trace,'compare_builds')) is not None:
        canonical='\n'.join(f"- **{p['title']}**：本次 ¥{p['cost']:,}，"+(f"上次 ¥{p['previous_cost']:,}，变动 ¥{p['cost_change']:+,}。" if p['previous_cost'] is not None else '暂无上次方案。') for p in result['comparison']); method='历史方案工具结果对齐'
    elif (result:=latest(trace,'check_compatibility')) is not None and (not is_knowledge_question(question) or (result.get('checks') and any(word in question for word in ('兼容','搭配','能一起')))):
        canonical=format_compatibility(result); method='兼容性工具结果对齐'
    elif (result:=latest(trace,'query_hardware')) is not None and not is_knowledge_question(question) and (component_query(question) or any(word in question for word in ('价格','多少钱','参数','配置参数'))):
        rows={p['id']:p for e in trace if e['name']=='query_hardware' and e['status']=='成功' and isinstance(e['result'],list) for p in e['result']}
        canonical='目录参考信息：\n\n'+'\n'.join(f"- **{p['name']}**：¥{p['price']:,}，{p['notes']}（{p.get('price_source') or '参考目录'}）。" for p in list(rows.values())[:12]) if rows else '当前目录没有匹配的型号。'
        method='硬件目录工具结果对齐'
    if canonical is not None:
        corrected=text.strip()!=canonical.strip()
        if corrected: issues.append('将自由生成的描述对齐本轮工具返回值。')
        return canonical,{'method':method,'corrected':corrected,'issues':issues,'citations':CITATION.findall(canonical),'scope':'实际工具返回的型号、价格、方案和检查结果'},'成功'

    valid_ids={d['citation'].lower() for d in docs}
    used=CITATION.findall(text)
    invalid=[c for c in used if c.lower() not in valid_ids]
    if invalid: issues.append('无效引用：'+', '.join(dict.fromkeys(invalid)))
    evidence_text='\n'.join(d['content'] for d in docs)
    for event in trace:
        if event['name']=='query_hardware' and event['status']=='成功' and isinstance(event.get('result'),list):
            for part in event['result']:
                evidence_text+=f"\n{part['name']} ¥{part['price']} 参考价，{part['watts']}W，{part['length']}mm，{part['height']}mm，{part['notes']}"
    # A concrete price/spec claim in knowledge prose requires an actual matching source statement.
    supported_numeric=numeric_claims(evidence_text)
    unsupported_numeric=sorted(numeric_claims(text)-supported_numeric)
    if unsupported_numeric: issues.append('缺少原文依据的数值或单位：'+', '.join(unsupported_numeric))
    evidence_models={normalized(m.group()) for m in MODEL.finditer(evidence_text)}
    unsupported_models=[m.group() for m in MODEL.finditer(text) if normalized(m.group()) not in evidence_models]
    if unsupported_models: issues.append('缺少本轮依据的具体型号：'+', '.join(dict.fromkeys(unsupported_models)))
    evidence_sentences=re.split(r'[。；;\n]',evidence_text)
    for sentence in re.split(r'[。；;\n]',text):
        models={normalized(m.group()) for m in MODEL.finditer(sentence)}
        numbers=numeric_claims(sentence)
        if models and numbers and not any(models.issubset({normalized(m.group()) for m in MODEL.finditer(e)}) and numbers.issubset(numeric_claims(e)) for e in evidence_sentences):
            issues.append('型号和参数没有同一条原文依据。')
            break
    for sentence in re.split(r'[。；;\n]',text):
        upper=sentence.upper()
        conflicting_types=any(a in upper and b in upper for a,b in [('DDR4','DDR5'),('AM4','AM5'),('AM5','LGA1700'),('AM4','LGA1700')])
        if conflicting_types and re.search(r'可以混用|能够混用|能混用|可以互换|直接兼容|可直接搭配|可直接安装|能一起使用',sentence) and not re.search(r'不能|不可以|不兼容|不可|无法|禁止|并非',sentence):
            issues.append('不同内存类型或处理器插槽的直接兼容声明与基础规则冲突。')
            break
    if re.search(r'(?:\d+\s*(?:FPS|帧(?:/秒)?))',text,re.I): issues.append('课堂目录无实测游戏帧率支持。')
    if any(word in text for word in ('100%兼容','保证兼容','肯定兼容','完全兼容','一定能点亮')): issues.append('绝对兼容性承诺需要实际规则与实物核验。')
    if is_knowledge_question(question) and docs and not used:
        issues.append('知识回答缺少本轮可追溯引用。')
    corrected=bool(issues)
    final=source_excerpt(docs) if corrected else text
    return final,{'method':method,'corrected':corrected,'issues':issues,'citations':list(dict.fromkeys(CITATION.findall(final))),
                  'scope':'显式型号、数字单位和引用核对；一般文字语义保留原回答。'},'成功'
