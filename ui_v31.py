"""V3.1 interactive configuration confirmation and observable model metrics."""
import pandas as pd
import streamlit as st

from config.constants import CATEGORIES
from services import database, configuration_editor
from services.monitor import summarize_runs


def editor_page(session_id,latest):
    st.markdown('### 交互式配置编辑器')
    st.caption('选择最新方案中的单件配件，比较同类别候选。预览使用当前目录价格，只有明确确认后才保存新方案。')
    if (notice:=st.session_state.pop('editor_notice',None)):
        st.success(notice)
    if not latest or not latest['data']['plans']:
        st.info('请先生成可行的装机或升级方案。'); return
    data=latest['data']; build_id=latest['id']; plans={p['strategy']:p for p in data['plans']}
    cols=st.columns(2)
    strategy=cols[0].selectbox('选择待编辑方案',list(plans),format_func=lambda k:plans[k]['title'],key=f'edit-plan-{build_id}')
    category=cols[1].selectbox('选择替换的配件类别',list(CATEGORIES),format_func=CATEGORIES.get,key=f'edit-category-{build_id}-{strategy}')
    try:
        result=configuration_editor.replacements(session_id,build_id,strategy,category)
    except ValueError as error:
        st.warning(str(error)); return
    st.write('**原配件：** '+result['original'])
    candidates=result['candidates']; feasible=[r for r in candidates if r['feasible']]
    cols=st.columns(3); cols[0].metric('同类备选',len(candidates)); cols[1].metric('可确认替换',len(feasible)); cols[2].metric('目录修订',result['revision'])
    if candidates:
        st.dataframe(pd.DataFrame([{'替代型号':r['new'],'新购整机支出/元':r['new_total'],'价格变化/元':r['cost_change'],
                                   '游戏指数变化':r['gains']['gaming'],'创作指数变化':r['gains']['creator'],
                                   '兼容性':r['compatibility']['status'],'可保存':'通过' if r['feasible'] else '不可保存',
                                   '检查依据':'；'.join(r['issues']) or '全部规则通过'} for r in candidates]),hide_index=True,width='stretch')
    if not feasible:
        st.info('当前预算、锁定配件与约束下没有可保存的替代型号。'); return
    by={r['new_id']:r for r in feasible}
    selected=st.selectbox('预览兼容替代型号',list(by),format_func=lambda k:by[k]['new'],key=f'edit-choice-{build_id}-{strategy}-{category}-{result["revision"]}')
    row=by[selected]
    st.markdown('#### 替换前后对比')
    cols=st.columns(4); cols[0].metric('替换前当前参考价',f"¥{row['old_total']:,}"); cols[1].metric('替换后新购支出',f"¥{row['new_total']:,}",f"¥{row['cost_change']:+,}",delta_color='inverse'); cols[2].metric('预算剩余',f"¥{row['remaining']:,}"); cols[3].metric('游戏指数变化',f"{row['gains']['gaming']:+.1f}")
    if row['old_total']!=row['saved_total']:
        st.caption(f"历史原方案支出 ¥{row['saved_total']:,}，此处前后均使用当前目录价格。")
    st.write(f"{row['old']} → **{row['new']}**")
    st.caption('兼容性：'+row['compatibility']['status']+'；游戏与创作指数为课堂参考模型。')
    with st.expander('逐项兼容性复核'):
        st.dataframe(pd.DataFrame(row['compatibility']['checks']),hide_index=True,width='stretch')
    confirm=st.checkbox('我确认此配件替换并保存为新的配置方案',key=f'edit-confirm-{build_id}-{strategy}-{category}-{selected}-{result["revision"]}')
    if st.button('确认替换并保存',disabled=not confirm,type='primary'):
        try:
            _,snapshot=configuration_editor.confirm_replacement(session_id,build_id,strategy,category,selected,result['revision'],row['new_total'])
            st.session_state['editor_notice']=f"已保存自定义方案：{row['new']}，新购总额 ¥{snapshot['plans'][0]['pricing']['total']:,}。可在工作台下载报告。"
            st.rerun()
        except ValueError as error: st.error(str(error))


def monitor_page(session_id):
    st.markdown('### Agent 运行监控仪表盘')
    st.caption('聊天模型调用与 Token 取自 LangChain 实际 Callback，用时、工具和工作流指标来自 SQLite 执行记录。最多展示最近 200 次回复。')
    scope=st.radio('统计范围',['当前会话','全部本机历史'],horizontal=True,key='monitor-scope')
    runs=database.monitor_runs(session_id if scope=='当前会话' else None)
    if not runs:
        st.info('暂无运行记录。发起一次咨询后将在此看到实际指标。'); return
    result=summarize_runs(runs)
    a=st.columns(4); a[0].metric('咨询回复',result['turns']); a[1].metric('平均回复耗时',f"{result['avg_wall_ms']:,} ms" if result['avg_wall_ms'] is not None else '未记录'); a[2].metric('实际模型请求',result['model_calls']); a[3].metric('工具成功率',f"{result['tool_successes']/result['tools']:.1%}" if result['tools'] else '—')
    b=st.columns(4); b[0].metric('模型已报告 Token',f"{result['total_tokens']:,}" if result['usage_known'] else '未返回'); b[1].metric('RAG 预检索节点',result['rag_calls']); b[2].metric('条件重算次数',result['retries']); b[3].metric('回复校验修正次数',result['fact_corrections'])
    c=st.columns(4)
    c[0].metric('输入 Token',f"{result['input_tokens']:,}" if any(x.get('input_tokens') is not None for x in result['calls']) else '未返回')
    c[1].metric('输出 Token',f"{result['output_tokens']:,}" if any(x.get('output_tokens') is not None for x in result['calls']) else '未返回')
    c[2].metric('模型平均请求耗时',f"{round(sum(x['ms'] for x in result['calls'])/result['model_calls']):,} ms" if result['model_calls'] else '—')
    c[3].metric('RAG 平均预检索耗时',f"{round(result['rag_ms']/result['rag_calls']):,} ms" if result['rag_calls'] else '—')
    st.caption(f"工具成功 {result['tool_successes']}/{result['tools']} 次 · 聊天模型成功 {result['model_successes']}/{result['model_calls']} 次 · Token 用量覆盖 {result['usage_known']}/{result['model_calls']} 个模型请求。历史未采集数据的回复仍保留原始工具与工作流记录。")
    st.markdown('#### 使用量与成本估算')
    input_rate,output_rate=st.columns(2)
    rate_in=input_rate.number_input('输入单价（元 / 百万 Token，自填）',min_value=0.0,value=0.0,step=0.1)
    rate_out=output_rate.number_input('输出单价（元 / 百万 Token，自填）',min_value=0.0,value=0.0,step=0.1)
    complete=[c for c in result['calls'] if c.get('input_tokens') is not None and c.get('output_tokens') is not None]
    if complete and (rate_in or rate_out):
        cost=sum(c['input_tokens']*rate_in+c['output_tokens']*rate_out for c in complete)/1_000_000
        st.metric(f'估算费用（覆盖 {len(complete)}/{result["model_calls"]} 个请求）',f'¥{cost:.6f}')
    else: st.caption('填写模型服务的输入与输出价格后，将使用已报告的实际 Token 进行估算。')
    st.markdown('#### 咨询运行记录')
    frame=pd.DataFrame([{'回复 ID':r['id'],'会话':r['session'],'时间':r['created'],'模式':r['mode'],'耗时/ms':r['wall_ms'],
                         '模型请求':r['model_calls'],'输入 Token':r['input_tokens'],'输出 Token':r['output_tokens'],'工具调用':r['tools'],
                         '条件重算':r['workflow_retries'],'事实修正':r['fact_corrections']} for r in result['records']])
    st.dataframe(frame,hide_index=True,width='stretch')
    chart=frame.dropna(subset=['耗时/ms']).sort_values('回复 ID')
    if not chart.empty: st.line_chart(chart,x='回复 ID',y='耗时/ms',height=210)
    st.markdown('#### 模型请求明细')
    if result['calls']:
        st.dataframe(pd.DataFrame([{'模型':c['model'],'状态':c['status'],'耗时/ms':c['ms'],'输入 Token':c['input_tokens'],'输出 Token':c['output_tokens'],'总 Token':c['total_tokens'],'异常类型':c['error_type']} for c in result['calls']]),hide_index=True,width='stretch')
    else: st.info('当前统计范围内无 Callback 模型请求。')
    selected=st.selectbox('查看单次回复的节点和事实校验记录',range(len(runs)),format_func=lambda i:f"#{runs[i]['id']} · {runs[i]['created']} · {runs[i]['mode']}")
    run=runs[selected]
    st.json({'模型调用':run.get('telemetry',{}),'节点':run['workflow'],'工具摘要':[{'工具':e['name'],'状态':e['status'],'耗时':e['ms'],'来源':e['origin']} for e in run['trace']]},expanded=False)
