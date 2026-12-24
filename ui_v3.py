"""V3 Streamlit management, diagnosis and persisted LangGraph visualization."""
from datetime import date
from html import escape

import pandas as pd
import streamlit as st

from config.constants import CATEGORIES
from services import catalog_admin, database, knowledge_admin, rag_service
from services.diagnosis import diagnose_build
from services.requirements import RESOLUTIONS, WORKLOADS
from services.workflow import NODE_NAMES


def workflow_badges(events):
    colors={'成功':('#DCF5E5','#166534'),'失败':('#FDE8E7','#991B1B'),'降级':('#FFF0C5','#854D0E'),
            '跳过':('#EDF1F6','#475569'),'运行中':('#DCEAFF','#1D4ED8'),'待确认':('#FFF0C5','#854D0E')}
    badges=[]
    for event in events:
        background, foreground=colors.get(event['status'],('#EDF1F6','#475569'))
        badges.append(f'<span style="display:inline-block;border-radius:6px;background:{background};color:{foreground};padding:5px 8px;margin:3px 0;font-size:.8rem;font-weight:600;">{escape(event["label"])} · {escape(event["status"])}</span>')
    return '<div style="line-height:1.7">'+' <span style="color:#8293A8">→</span> '.join(badges)+'</div>'


def show_workflow(events, compact=False):
    if not events:
        st.info('发起装机咨询或整机诊断后，查看实际 LangGraph 节点执行记录。')
        return
    if compact:
        st.caption('LangGraph 执行路径')
        st.markdown(workflow_badges(events),unsafe_allow_html=True)
        return
    states={e['name']:e for e in events}
    colors={'成功':'#DFF6E7','失败':'#FBE4E3','降级':'#FFF0C5','跳过':'#EEF2F8','运行中':'#DBEAFE','待确认':'#FFF0C5'}
    dot=['digraph workflow {rankdir=LR; graph [bgcolor="transparent"]; node [shape=box, style="rounded,filled", fontname="Microsoft YaHei", fontsize=13, color="#96A9C4", fontcolor="#142845"]; edge [color="#7990B5"];']
    for name,label in NODE_NAMES.items():
        event=states.get(name)
        fill=colors.get(event['status'],'#F1F4FA') if event else '#F1F4FA'
        status=f"\\n{event['status']} · {event.get('ms',0)} ms" if event else '\\n未经过'
        dot.append(f'{name} [label="{label}{status}",fillcolor="{fill}"];')
    traversed={(a['name'],b['name']) for a,b in zip(events,events[1:])}
    edges=[('read_memory','route_request',''),('route_request','clarify','咨询'),('clarify','retrieve','信息齐全'),('clarify','finish','待确认'),('route_request','retrieve','诊断'),('route_request','agent','直接任务'),
                            ('retrieve','agent',''),('retrieve','diagnosis',''),('agent','verify',''),('diagnosis','verify',''),
                            ('verify','retry','失败 / 一次'),('retry','verify',''),('verify','fact_check','通过 / 跳过'),('fact_check','finish','')]
    if ('verify','finish') in traversed:
        edges.append(('verify','finish','历史流程'))
    for start,end,label in edges:
        color='#2865E5' if (start,end) in traversed else '#A8B7CB'
        dot.append(f'{start} -> {end} [label="{label}", color="{color}", penwidth={2.5 if (start,end) in traversed else 1}];')
    dot.append('}')
    st.graphviz_chart('\n'.join(dot),width='stretch')
    st.dataframe(pd.DataFrame([{'节点':e['label'],'结果':e['status'],'耗时/ms':e['ms']} for e in events]),hide_index=True,width='stretch')
    for i,e in enumerate(events,1):
        with st.expander(f"{i}. {e['label']} · {e['status']} · {e['ms']} ms"):
            st.json(e['detail'])


def diagnosis_page(session_id, profile, builds, parts):
    st.markdown('### 整机瓶颈与升级诊断')
    st.caption('按当前用途比较 CPU/GPU 相对匹配、内存/存储容量和电源余量，沿用基础兼容检查与实际预算优化。')
    options={'owned':'已登记的电脑'}
    snapshots={'owned':profile['owned_ids']}
    if builds:
        for plan in builds[0]['data']['plans']:
            key=plan['strategy']; options[key]='最新方案 · '+plan['title']; snapshots[key]=plan['ids']
    subject=st.selectbox('诊断对象',list(options),format_func=options.get,key='diagnosis-subject-'+session_id)
    names={p['id']:f"{CATEGORIES[p['category']]} · {p['name']} ({p['id']})" for p in parts}
    left,right=st.columns([1.25,1])
    with left:
        ids=st.multiselect('诊断配件',list(names),default=snapshots[subject],format_func=names.get,key=f'diag-parts-{session_id}-{subject}-'+','.join(snapshots[subject]))
        allowed=profile['replaceable_ids'] if subject=='owned' and profile['upgrade_mode'] else [p['id'] for p in parts if p['category'] in ('cpu','gpu','ram','ssd')]
        replaceable=st.multiselect('预算升级允许更换',ids,default=[i for i in ids if i in allowed],format_func=names.get,key=f'diag-replace-{session_id}-{subject}-'+','.join(ids)+'-'+','.join(allowed))
    with right:
        resolution=st.selectbox('诊断目标分辨率',list(RESOLUTIONS),index=list(RESOLUTIONS).index(profile['demand']['resolution']),format_func=RESOLUTIONS.get,key='diag-res-'+session_id+'-'+profile['demand']['resolution'])
        workload=st.selectbox('诊断应用场景',list(WORKLOADS),index=list(WORKLOADS).index(profile['demand']['workload']),format_func=WORKLOADS.get,key='diag-work-'+session_id+'-'+profile['demand']['workload'])
        budget=st.number_input('诊断升级预算 / 元（0 仅诊断）',0,1000000,profile['budget'] or 0,step=100,key='diag-budget-'+session_id+'-'+str(profile['budget']))
    criteria=(session_id,tuple(ids),tuple(replaceable),resolution,workload,budget,database.revision('catalog'),str(profile['constraints']))
    if st.button('分析整机并计算升级路径',type='primary'):
        try:
            demand=profile['demand']|{'resolution':resolution,'workload':workload}
            st.session_state['diagnosis_report']=(criteria,diagnose_build(ids,demand,budget or None,replaceable,profile['constraints']))
        except ValueError as error:
            st.error(str(error))
    stored=st.session_state.get('diagnosis_report')
    if not stored or stored[0]!=criteria:
        return
    result=stored[1]; st.write('**基础兼容性：** '+result['compatibility']['status'])
    if result['missing']:
        st.warning('待登记：'+'、'.join(result['missing']))
    metrics=result['metrics']
    if metrics:
        cols=st.columns(4)
        for col,key,label in zip(cols,('gaming','creator','balance','upgrade'),('游戏指数','创作指数','匹配指数','升级指数')):
            col.metric(label,f"{metrics[key]:.1f}")
    st.markdown('#### 诊断依据与优先级')
    if result['findings']:
        st.dataframe(pd.DataFrame([{'检查项':x['category'],'判断':x['level'],'依据':x['detail'],'建议':x['action']} for x in result['findings']]),hide_index=True,width='stretch')
    else:
        st.info('请选择至少一个已知硬件，补充信息后可以进行诊断。')
    st.markdown('#### 预算内升级路径')
    st.caption(result['upgrade_message'])
    if result['upgrades']:
        st.dataframe(pd.DataFrame([{'策略':p['title'],'升级支出/元':p['new_cost'],'剩余预算':p['remaining'],'新配件':'、'.join(x['new_name'] for x in p['changes']),
                                   '游戏指数增量':p['gains']['gaming'],'创作指数增量':p['gains']['creator'],'兼容性':p['compatibility']} for p in result['upgrades']]),hide_index=True,width='stretch')
    st.caption(result['note'])


def knowledge_page():
    st.markdown('### 知识库文档管理')
    st.caption('内置知识文档和上传的 Markdown、TXT、文字型 PDF 统一切分、检索。修改后以新知识库版本自动建立索引。')
    notice=st.session_state.pop('knowledge_notice',None)
    if notice: st.success(notice)
    docs=knowledge_admin.documents(); revision=database.revision('knowledge')
    cols=st.columns(3); cols[0].metric('文档总数',len(docs)); cols[1].metric('已启用',sum(d['enabled'] for d in docs)); cols[2].metric('知识库修订',revision)
    st.dataframe(pd.DataFrame([{'文档':d['filename'],'来源':'内置' if d['builtin'] else '上传','状态':'启用' if d['enabled'] else '停用','字符数':len(d['content']),'最近修改':d['updated']} for d in docs]),hide_index=True,width='stretch',height=270)
    st.markdown('#### 导入新知识')
    file=st.file_uploader('上传知识文档',type=['md','txt','pdf'],key=f'kb-upload-{revision}',max_upload_size=3)
    if st.button('导入并更新知识库',disabled=file is None,type='primary'):
        try:
            code=knowledge_admin.upload_document(file.name,file.getvalue()); st.session_state['knowledge_notice']=f'文档 {code} 已导入，下次检索使用新版本。'; st.rerun()
        except ValueError as error: st.error(str(error))
    st.markdown('#### 编辑、停用或恢复文档')
    by={d['id']:d for d in docs}; selected=st.selectbox('选择知识文档',list(by),format_func=lambda k:by[k]['filename'],key=f'kb-selected-{revision}')
    doc=by[selected]
    with st.form(f'kb-edit-{selected}-{revision}'):
        content=st.text_area('知识正文',doc['content'],height=210)
        active=st.checkbox('参与 RAG 检索',doc['enabled'])
        if st.form_submit_button('保存文档及启用状态',type='primary'):
            try:
                knowledge_admin.update_document(selected,content,active); st.session_state['knowledge_notice']='知识文档已保存。'; st.rerun()
            except ValueError as error: st.error(str(error))
    if doc['builtin']:
        if st.button('恢复内置原文'):
            knowledge_admin.restore_document(selected); st.session_state['knowledge_notice']='内置文档已恢复。'; st.rerun()
    else:
        confirmed=st.checkbox('确认删除此上传文档',key=f'kb-confirm-{selected}')
        if st.button('删除上传文档',disabled=not confirmed):
            try:
                knowledge_admin.remove_document(selected); st.session_state['knowledge_notice']='上传文档已删除，后续检索不再使用。'; st.rerun()
            except ValueError as error: st.error(str(error))
    st.divider(); st.markdown('#### 构建并验证当前向量索引')
    mode=st.radio('索引模式',['local','dashscope'],format_func=lambda m:'本地 n-gram' if m=='local' else '真实语义 Embedding',horizontal=True,key='kb-index-mode')
    if st.button('构建当前知识库索引'):
        with st.spinner('正在切分文档并建立向量索引…'):
            info=rag_service.warm_index(mode)
        st.session_state['kb-index-info']=(revision,info)
    info=st.session_state.get('kb-index-info')
    if info and info[0]==revision:
        data=info[1]; st.success(f"修订 {revision} · {data['documents']} 篇 · {data['chunks']} 块 · {data['embedding']}"+('（语义接口降级）' if data['fallback'] else ''))


def catalog_page(parts):
    st.markdown('### 硬件目录与参考价格管理')
    st.caption('价格来源和采集日期由操作者登记。新价格影响后续推荐，过去保存的配置报告使用当时的快照。')
    notice=st.session_state.pop('catalog_notice',None)
    if notice: st.success(notice)
    revision=database.revision('catalog'); names={p['id']:p for p in parts}
    cols=st.columns(3); cols[0].metric('目录型号',len(parts)); cols[1].metric('目录修订',revision); cols[2].metric('硬件分类',len(CATEGORIES))
    st.markdown('#### 单个型号价格更新')
    code=st.selectbox('选择价格更新型号',list(names),format_func=lambda k:f"{k} · {names[k]['name']}",key='admin-hardware')
    part=names[code]
    with st.form(f'price-edit-{code}-{revision}'):
        c1,c2,c3=st.columns([1,2,1]); price=c1.number_input('新参考价格 / 元',1,1000000,part['price']); source=c2.text_input('价格来源或数据说明',part['price_source']); observed=c3.date_input('采集日期',date.fromisoformat(part['price_date']))
        if st.form_submit_button('保存参考价格',type='primary'):
            try:
                result=catalog_admin.apply_rows([{'id':code,'price':price,'source':source,'observed_on':observed.isoformat()}]); st.session_state['catalog_notice']=f"价格已保存 · 修订 {result['revision']}"; st.rerun()
            except ValueError as error: st.error(str(error))
    history=catalog_admin.price_history(code)
    st.markdown('#### 价格更新历史')
    st.dataframe(pd.DataFrame([{'参考价/元':r['price'],'来源':r['source'],'采集日期':r['observed_on'],'记录时间':r['created']} for r in history]),hide_index=True,width='stretch')
    if len(history)>1:
        chart=pd.DataFrame([{'记录':i+1,'参考价/元':item['price']} for i,item in enumerate(reversed(history))]); st.line_chart(chart,x='记录',y='参考价/元',height=180)
    st.divider(); st.markdown('#### Excel 批量维护目录')
    st.caption('下载当前目录模板，修改已有型号价格、来源和日期，或者填写全新 ID 和完整规格以新增型号。提交时整批校验。')
    st.download_button('↓ 下载硬件目录模板',catalog_admin.template_xlsx(),file_name='硬件目录维护模板.xlsx',mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',on_click='ignore')
    file=st.file_uploader('上传已填写的 Excel 目录',type=['xlsx'],key=f'catalog-upload-{revision}',max_upload_size=2)
    if file:
        try:
            rows=catalog_admin.read_xlsx(file.getvalue()); st.write(f'待导入 {len(rows)} 行。'); st.dataframe(pd.DataFrame(rows).head(20),hide_index=True,width='stretch')
            if st.button('校验并提交目录更新',type='primary'):
                result=catalog_admin.apply_rows(rows); st.session_state['catalog_notice']=f"新增 {result['new']}、更新 {result['updated']}、无变化 {result['unchanged']} · 修订 {result['revision']}"; st.rerun()
        except Exception as error:
            st.error(str(error) if isinstance(error,ValueError) else f'无法读取目录：{type(error).__name__}')
