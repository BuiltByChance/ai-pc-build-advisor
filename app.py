"""Streamlit 网页入口。数据由 SQLite 和 LangChain Agent 统一提供。"""
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from queue import Empty, Queue
from html import escape
from pathlib import Path

import pandas as pd
import streamlit as st
import altair as alt

from config.constants import CATEGORIES
from config.settings import CATALOG_VERSION, PRICE_LABEL, VERSION, REAL_CATALOG_DIR, USE_REAL_CATALOG, model_settings, provider_name
from services import database, hardware_service, rag_service
from services.advisor import answer
from services.export_service import export_xlsx
from services.pdf_report import export_pdf
from services.constraints import constraints_dict, describe_constraints, CASE_LABELS
from services.hardware_compare import compare_hardware
from services.rag_evaluation import evaluate_rag, sample_questions
from services.requirements import RESOLUTIONS, WORKLOADS
from rag.build_kb_index import load_chunks
from ui_v3 import catalog_page, diagnosis_page, knowledge_page, show_workflow, workflow_badges
from ui_v31 import editor_page, monitor_page

st.set_page_config(page_title='AI 装机顾问', page_icon='🖥️', layout='wide', initial_sidebar_state='expanded')
stylesheet = Path(__file__).with_name('assets') / 'workspace.css'
st.markdown('<style>' + stylesheet.read_text(encoding='utf-8') + '</style>', unsafe_allow_html=True)

NAVIGATION = {
    'workbench': ('装机工作台', ':material/chat:', {'workbench': '装机工作台'}),
    'plans': ('方案与升级', ':material/view_list:', {
        'compare': '方案对比', 'editor': '配置编辑器', 'upgrade': '升级与约束',
        'diagnosis': '整机诊断', 'history': '方案历史',
    }),
    'hardware': ('硬件查询', ':material/memory:', {
        'catalog': '硬件目录', 'product': '单品对比',
    }),
    'ai': ('AI 技术展示', ':material/neurology:', {
        'workflow': 'LangGraph 工作流', 'knowledge': 'RAG 检索与评估', 'monitor': 'Agent 监控',
    }),
    'admin': ('数据管理', ':material/settings:', {
        'catalog_admin': '硬件与价格', 'kb_admin': '知识库管理',
    }),
}
PAGE_TITLES = {
    'workbench': ('装机工作台', '告诉我你的预算、用途与已有配件，获取可核验的整机配置。'),
    'compare': ('方案对比', '对照支出、相对性能和升级空间，选择适合你的配置。'),
    'editor': ('配置编辑器', '更换方案中的单件配件，预览价格及兼容性，再确认保存。'),
    'upgrade': ('升级与约束', '登记旧机、锁定保留配件，并设置预算和装机偏好。'),
    'diagnosis': ('整机诊断', '检查已有配件的相对匹配程度及预算内升级路径。'),
    'history': ('方案历史', '查看当前会话保存的配置快照及报告。'),
    'catalog': ('硬件目录', '查询装机推荐库和真实市场 SKU，核查参数及价格来源。'),
    'product': ('硬件单品对比', '比较同类配件的价格、参数和兼容性。'),
    'workflow': ('LangGraph 工作流', '追踪本次咨询实际执行的节点与校验结果。'),
    'knowledge': ('RAG 检索与评估', '体验向量与关键词融合检索，查看真实引用和评估指标。'),
    'monitor': ('Agent 运行监控', '查看实际模型请求、Token、工具执行和耗时。'),
    'catalog_admin': ('硬件与价格管理', '维护参考目录、采集日期和价格历史。'),
    'kb_admin': ('知识库管理', '维护文档、启用状态和向量索引。'),
}

database.initialize()
if not database.list_sessions():
    database.create_session('装机咨询', 'demo')
sessions = database.list_sessions()
ids = [session['id'] for session in sessions]
requested = st.query_params.get('session', ids[0])
if requested not in ids:
    requested = ids[0]
view = st.query_params.get('view', 'workbench')
if view not in PAGE_TITLES:
    view = 'workbench'
group = next(key for key, (_, _, pages) in NAVIGATION.items() if view in pages)


def navigate(destination):
    st.query_params.from_dict({'session': requested, 'view': destination})
    st.rerun()


def create_consultation():
    new_id = database.create_session()
    st.session_state.session_selector = new_id
    st.session_state.active_url = new_id
    st.query_params.from_dict({'session': new_id, 'view': 'workbench'})


def select_consultation():
    selected = st.session_state.session_selector
    st.session_state.active_url = selected
    st.query_params.from_dict({'session': selected, 'view': st.query_params.get('view', 'workbench')})


@st.dialog('删除会话', width='small')
def confirm_session_deletion(target_id, title):
    st.write(f'确定删除「{title}」吗？')
    st.caption('该会话的聊天记录、需求记忆、配置历史及 Agent 检查点将永久删除。')
    cancel, confirm = st.columns(2, gap='small')
    if cancel.button('取消', width='stretch'):
        st.rerun()
    if confirm.button('确认删除', type='primary', width='stretch'):
        try:
            database.delete_session(target_id)
        except Exception as error:
            st.error(f'删除失败，请重试。{error}')
            return
        remaining = database.list_sessions()
        next_id = remaining[0]['id'] if remaining else database.create_session()
        st.session_state.pop('session_selector', None)
        st.session_state.active_url = next_id
        st.session_state.pop('product_comparison', None)
        st.session_state.pop('diagnosis_report', None)
        st.session_state.pop('editor_notice', None)
        st.session_state['session_deleted'] = True
        st.query_params.from_dict({'session': next_id, 'view': 'workbench'})
        st.rerun()


with st.sidebar:
    st.markdown('<div class="brand-row"><div class="brand-mark">PC</div><div><div class="brand-title">AI 装机顾问</div>'
                '<div class="brand-sub">V3.1 · 智能装机与升级</div></div></div>', unsafe_allow_html=True)
    st.caption('工作空间')
    with st.container(key='main_nav', gap='small'):
        for nav_key, (label, icon, pages) in NAVIGATION.items():
            active = nav_key == group
            if st.button(label, icon=icon, key='nav-' + nav_key, width='stretch',
                         type='primary' if active else 'tertiary') and not active:
                navigate(next(iter(pages)))

    st.divider()
    st.caption('当前会话')
    st.button('新建咨询', icon=':material/add:', width='stretch', type='primary', on_click=create_consultation)
    titles = {session['id']: f"{session['title'][:18]} · {session['id']}" for session in sessions}
    if st.session_state.get('session_selector') not in ids or st.session_state.get('active_url') != requested:
        st.session_state.session_selector = requested
    session_id = st.selectbox('切换历史会话', ids, format_func=lambda x: titles[x], key='session_selector',
                              label_visibility='collapsed', on_change=select_consultation)
    st.session_state.active_url = session_id
    if session_id != requested:
        st.query_params.from_dict({'session': session_id, 'view': view})
        st.rerun()
    if 'session' not in st.query_params:
        st.query_params.from_dict({'session': session_id, 'view': view})
    if st.button('删除当前会话', icon=':material/delete_outline:', type='tertiary',
                 key='delete-current-session', width='stretch'):
        title = next(session['title'] for session in sessions if session['id'] == session_id)
        confirm_session_deletion(session_id, title)
    if st.session_state.pop('session_deleted', False):
        st.toast('会话已删除', icon=':material/check:')

    profile = database.get_profile(session_id)
    demand = profile['demand']
    active_parts = database.catalog()
    all_parts = active_parts + [p for p in database.catalog(include_archived=True)
                                if p.get('archived') and p['id'] in profile['owned_ids']]
    owned_names = [part['name'] for part in all_parts if part['id'] in profile['owned_ids']]
    budget_label = f"¥{profile['budget']:,}" if profile['budget'] else '待确认'
    with st.expander('需求与长期记忆', expanded=False):
        st.write(f"**预算**　{budget_label}")
        st.caption(profile['usage'] or '用途待确认')
        st.caption(f"{RESOLUTIONS[demand['resolution']]} · {WORKLOADS[demand['workload']]}")
        st.caption('旧机升级' if profile['upgrade_mode'] else '新装机')
        for label in describe_constraints(profile['constraints']):
            st.caption('• ' + label)
        if demand['games']:
            st.caption('游戏：' + '、'.join(demand['games']))
        st.write('**已拥有的配件**')
        st.caption('、'.join(owned_names) if owned_names else '尚未记录')
        with st.form('profile_form_' + session_id):
            new_budget = st.number_input('新购预算 / 元', min_value=0, max_value=1000000, value=profile['budget'] or 0, step=100)
            new_usage = st.text_input('用途', value=profile['usage'])
            resolution = st.selectbox('目标分辨率', list(RESOLUTIONS), index=list(RESOLUTIONS).index(demand['resolution']), format_func=RESOLUTIONS.get)
            workload = st.selectbox('主要应用场景', list(WORKLOADS), index=list(WORKLOADS).index(demand['workload']), format_func=WORKLOADS.get)
            games = st.text_input('游戏名称（用逗号分隔）', value='，'.join(demand['games']))
            owned_options = {part['id']: part['name'] for part in all_parts}
            new_owned = st.multiselect('已拥有配件', list(owned_options), default=profile['owned_ids'], format_func=owned_options.get)
            if st.form_submit_button('保存画像', type='primary', width='stretch'):
                try:
                    database.save_profile(session_id, {'budget': new_budget or None, 'usage': new_usage,
                                          'resolution': resolution, 'workload': workload,
                                          'games': [game.strip() for game in games.replace('，', ',').split(',') if game.strip()],
                                          'owned_ids': new_owned, 'remove_owned_ids': list(set(profile['owned_ids']) - set(new_owned))})
                    st.rerun()
                except ValueError as error:
                    st.error(str(error))

    ready = model_settings() is not None
    options = ['agent', 'offline'] if ready else ['offline', 'agent']
    with st.expander('模型与运行模式', expanded=False):
        mode = st.radio('运行模式', options, format_func=lambda x: '真实大模型 Agent' if x == 'agent' else '本地规则演示', key='run_mode', label_visibility='collapsed')
        if mode == 'agent':
            st.caption(f'{provider_name()} / {model_settings()["model"]}' if ready else '未检测到模型配置，请配置 .env。')
        else:
            st.caption('使用本地规则、RAG 与业务工具。')
    st.caption('SQLite · 自动保存会话')

builds = database.build_history(session_id)
latest = builds[0] if builds else None
plans = latest['data']['plans'] if latest else []
heading, description = PAGE_TITLES[view]
online = mode == 'agent' and ready
status_label = model_settings()['model'] + ' · Agent' if online else ('模型未配置' if mode == 'agent' else '本地规则模式')
st.markdown(f'<div class="page-heading"><div><h1>{heading}</h1><p>{description}</p></div>'
            f'<span class="connection {"online" if online else ""}"><span class="dot"></span>{escape(status_label)}</span></div>',
            unsafe_allow_html=True)
subpages = NAVIGATION[group][2]
if len(subpages) > 1:
    with st.container(key='subnav', horizontal=True, horizontal_alignment='left', gap='small'):
        for destination, label in subpages.items():
            if st.button(label, key='subnav-' + destination,
                         type='primary' if view == destination else 'tertiary') and view != destination:
                navigate(destination)

TOOL_LABELS = {'get_user_profile': '读取历史记忆', 'update_profile': '保存需求画像',
               'search_hardware_knowledge': '检索硬件知识库', 'query_hardware': '查询硬件目录',
               'set_build_constraints': '应用装机约束', 'configure_upgrade': '设置旧机与可换配件', 'compare_hardware': '对比硬件单品',
               'recommend_builds': '优化多套配置', 'adjust_component_price': '定向配件调整', 'calculate_price': '复核预算与价格',
               'check_compatibility': '执行兼容性检测', 'compare_builds': '对比历史与当前方案',
               'export_build': '生成配置清单', 'diagnose_pc': '整机瓶颈诊断'}


def show_sources(sources):
    if not sources:
        return
    st.caption('实际检索方式：' + sources[0].get('embedding', '向量检索') + ' + 关键词融合' + ('（语义接口不可用，已降级）' if sources[0].get('fallback') else ''))
    for doc in sources:
        st.markdown(f"**[{doc.get('citation', '参考')}] {doc['source']} · {doc.get('section', '')}**")
        st.caption(f"向量排名：{doc.get('vector_rank') or '—'} · 关键词排名：{doc.get('keyword_rank') or '—'} · 融合排序分 {doc.get('fusion_score', '—')}")
        st.write(doc['content'])
        if doc.get('references'):
            st.markdown('资料依据：' + doc['references'])


def run_with_progress(session, question, mode, target=None):
    events = Queue()
    current = {}
    history=database.build_history(session)
    selected_strategy=st.session_state.get('strategy-'+history[0]['id']) if history else None
    with (target.container() if target is not None else nullcontext()), st.status('正在执行装机工作流…', expanded=True) as status:
        workflow_slot = st.empty()
        display = st.empty()
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(answer, session, question, mode, events.put,
                                     lambda event: events.put(event | {'kind': 'workflow'}), selected_strategy)
            while not future.done() or not events.empty():
                try:
                    event = events.get(timeout=.15)
                except Empty:
                    continue
                current[event['id']] = event
                lines = []
                workflow_events = []
                for item in current.values():
                    marker = '✓' if item['status'] == '成功' else '✗' if item['status'] == '失败' else '⏳'
                    duration = f" · {item['ms']} ms" if 'ms' in item else ''
                    if item.get('kind') == 'workflow':
                        workflow_events.append(item)
                    else:
                        lines.append(f"{marker} **{TOOL_LABELS.get(item['name'], item['name'])}** · {item['origin']}{duration}")
                if workflow_events:
                    workflow_slot.markdown(workflow_badges(workflow_events), unsafe_allow_html=True)
                display.markdown('\n\n'.join(lines))
            text, trace, actual_mode = future.result()
        status.update(label=f'{actual_mode} · {sum(e["status"] == "成功" for e in trace)}/{len(trace)} 个工具成功', state='complete', expanded=False)
    return text, trace, actual_mode


@st.cache_data(max_entries=32, show_spinner=False)
def cached_pdf(data, strategy=None):
    return export_pdf(data, strategy)


def show_trace(trace, mode_label, key):
    if not trace:
        return
    with st.expander(f'执行流程 · {len(trace)} 次工具 · {mode_label}'):
        st.dataframe(pd.DataFrame([{'步骤': TOOL_LABELS.get(e['name'], e['name']), '状态': e['status'],
                                    '来源': e.get('origin', mode_label), '耗时/ms': e['ms']} for e in trace]),
                     hide_index=True, width='stretch')
        for i, event in enumerate(trace, 1):
            st.markdown(f"**{i}. `{event['name']}`**  · {event['status']} · {event['ms']} ms" + (f" · {event['origin']}" if event.get('origin') else ''))
            st.caption('输入参数')
            st.code(json.dumps(event['args'], ensure_ascii=False, indent=2), language='json')
            st.caption('实际返回结果')
            if event['name'] == 'search_hardware_knowledge' and isinstance(event['result'], list):
                show_sources(event['result'])
            st.json(event['result'], expanded=False)


def plan_view(plan, build_id, data):
    pricing = plan['pricing']
    money, check = st.columns([1, 1], gap='small')
    with money:
        st.markdown(f'<div class="tiny">本次新购金额</div><div class="price">¥{pricing["total"]:,}</div>', unsafe_allow_html=True)
        st.caption(f"预算剩余 ¥{pricing['remaining']:,}")
    with check:
        if plan['compatibility']['status'] == '基础规则通过':
            st.markdown('<div class="passed">✓ 基础兼容性通过</div>', unsafe_allow_html=True)
        else:
            st.error(plan['compatibility']['status'])
        st.caption(f"预算利用率 {pricing['total']/max(1, pricing['budget']):.0%}")
        st.progress(min(1.0, pricing['total'] / max(1, pricing['budget'])))
    st.caption(plan['reason'])
    if data.get('constraints', {}).get('reserve'):
        st.caption(f"保留预算要求 ¥{data['constraints']['reserve']:,} · 可购买上限 ¥{data['purchase_budget']:,}")
    export_cols = st.columns(3)
    export_cols[0].download_button('下载 Excel', export_xlsx(data, plan['strategy']),
                                  file_name=f"装机配置-{plan['strategy']}-{build_id}.xlsx",
                                  mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                                  key=f'xlsx-{build_id}-{plan["strategy"]}', width='stretch', type='primary', on_click='ignore')
    export_cols[1].download_button('CSV', hardware_service.export_csv(plan),
                                  file_name=f"装机配置-{plan['strategy']}-{build_id}.csv", mime='text/csv',
                                  key=f'download-{build_id}-{plan["strategy"]}', width='stretch', on_click='ignore')
    export_cols[2].download_button('PDF', cached_pdf(data, plan['strategy']),
                                  file_name=f"配置报告-{plan['strategy']}-{build_id}.pdf", mime='application/pdf',
                                  key=f'pdf-{build_id}-{plan["strategy"]}', width='stretch', on_click='ignore')
    rows = []
    for item in pricing['items']:
        state = '<span class="owned">已有</span>' if item['owned'] else '新购'
        rows.append(f'<tr><td>{escape(item["category"])}</td><td class="model">{escape(item["name"])}</td>'
                    f'<td class="amount">¥{item["cost"]:,}</td><td>{state}</td></tr>')
    st.markdown('<table class="parts-table"><thead><tr><th>配件</th><th>型号</th><th class="amount">新购支出</th>'
                '<th>状态</th></tr></thead><tbody>' + ''.join(rows) + '</tbody></table>', unsafe_allow_html=True)
    with st.expander('报价来源与日期'):
        st.dataframe(pd.DataFrame([{'型号':r['name'],'参考价/元':r['reference_price'],'来源':r.get('price_source') or '历史参考目录',
                                    '采集日期':r.get('price_date') or '未登记','价格来源链接':r.get('price_source_url'),'规格来源链接':r.get('specification_url')} for r in pricing['items']]),
                     hide_index=True, width='stretch', column_config={'价格来源链接':st.column_config.LinkColumn('价格来源链接'),'规格来源链接':st.column_config.LinkColumn('规格来源链接')})
    metrics = plan.get('metrics', {})
    if metrics:
        values = ''.join(f'<div class="score-item"><div class="score-label">{label}<strong>{metrics[key]:.1f}</strong></div>'
                         f'<div class="score-track"><span style="width:{max(0, min(100, metrics[key])):.1f}%"></span></div></div>'
                         for key, label in (('gaming', '游戏'), ('creator', '创作'), ('upgrade', '升级')))
        st.markdown('<div class="score-row">' + values + '</div>', unsafe_allow_html=True)
        st.caption('课堂相对指数 · 0–100')
    if evidence := plan.get('benchmark_evidence'):
        with st.expander('真实性能数据与来源'):
            st.caption('Blender 4.5.0 的社区实测渲染中位分；GPU 数据按芯片关联，游戏相对指数为课堂代理模型。')
            st.dataframe(pd.DataFrame([{'型号':x['name'], '实测设备':x['render_benchmark']['device'],
                                       '渲染中位分':x['render_benchmark']['median_score'], '样本数':x['render_benchmark']['samples'],
                                       '来源':x['render_benchmark']['source_url']} for x in evidence]), hide_index=True,width='stretch',
                         column_config={'来源':st.column_config.LinkColumn('跑分来源')})
            game_rows=[r for x in evidence for r in x.get('game_measurements',[])]
            if game_rows:
                st.caption('以下为原测试平台的实测记录，测试条件与当前推荐整机可能不同。')
                st.dataframe(pd.DataFrame(game_rows),hide_index=True,width='stretch',column_config={'source_url':st.column_config.LinkColumn('游戏跑分来源')})
    if plan.get('warnings'):
        with st.expander('需求与配置提醒'):
            for warning in plan['warnings']:
                st.warning(warning)
    if plan.get('changes'):
        st.markdown('#### 升级收益与配件变动')
        gains = plan['gains']
        gain_cols = st.columns(3)
        for column, label, key in zip(gain_cols, ('游戏', '创作', '扩展'), ('gaming', 'creator', 'upgrade')):
            column.metric(label+'指数变化', f"{gains[key]:+.1f}")
        changed = [row for row in plan['changes'] if row['status'] == '更换']
        st.dataframe(pd.DataFrame([{'配件': r['category'], '原型号': r['old_name'], '新型号': r['new_name'], '新购/元': r['cost']} for r in changed]), hide_index=True, width='stretch')
        st.caption(f"保留 {len(plan['changes'])-len(changed)} 件旧配件，本次更换 {len(changed)} 件。")
    with st.expander('兼容性检测明细'):
        for row in plan['compatibility']['checks']:
            st.write(('✅ ' if row['status'] == '通过' else '❌ ') + f"**{row['rule']}** — {row['detail']}")
        st.caption(plan['compatibility']['note'])




def chat_panel(messages, session_id, profile, welcome=False):
    pending = None
    if not messages:
        if welcome:
            st.markdown('<div class="welcome-heading">'
                        '<h2>今天，想组一台什么电脑？</h2><p>告诉我你的预算和用途。我会帮你挑选配件、检查兼容性，生成可下载的装机方案。</p></div>',
                        unsafe_allow_html=True)
        else:
            st.markdown('<div class="section">装机咨询</div>', unsafe_allow_html=True)
    else:
        if not welcome:
            st.markdown('<div class="section">装机咨询</div>', unsafe_allow_html=True)
        waiting = database.clarification(session_id)
        if waiting:
            from services.clarification import QUESTIONS
            st.warning('待确认：' + '；'.join(QUESTIONS[key] for key in waiting['missing']))
        with st.container(key='chat_history', height=440 if not welcome else 460, border=False, autoscroll=True):
            for message in messages:
                with st.chat_message(message['role'], avatar=':material/smart_toy:' if message['role'] == 'assistant' else ':material/person:'):
                    if message['mode']:
                        st.caption(message['mode'] + ' · ' + message['created'].replace('T', ' '))
                    st.markdown(message['content'])
                    show_trace(message['trace'], message['mode'], message['id'])

    question = st.chat_input('预算、游戏、剪辑或已有配件……', key='chat-' + session_id)
    examples = ['我有5000元预算，主要打游戏，偶尔剪视频。', '我已经有一张 RTX 4060 显卡了。',
                '预算提高到6000元，主要玩2K游戏。', '检查 Ryzen 5 7500F 和 B760 主板兼容吗？']
    labels = ['5000 元游戏装机', '已有 RTX 4060', '6000 元 2K 游戏', '检查硬件兼容性']
    with (st.expander('快捷咨询', expanded=False) if messages else nullcontext()):
        if not messages:
            st.caption('你可以这样开始')
        with st.container(horizontal=True, gap='small', horizontal_alignment='left'):
            for i, (label, example) in enumerate(zip(labels, examples)):
                if st.button(label, key=f'example-{i}', icon=':material/arrow_outward:'):
                    pending = example

    if messages or profile['budget'] or profile['owned_ids']:
        with st.container(horizontal=True, gap='small'):
            if st.button('重新推荐', key='rebuild-current', icon=':material/refresh:'):
                pending = '根据当前已保存的升级模式、装机约束和预算，重新推荐配置。' if profile['upgrade_mode'] else '根据当前已保存的装机约束和预算，重新推荐配置。'
            if st.button('整机诊断', key='diagnose-current', icon=':material/monitor_heart:'):
                pending = '请诊断我的电脑瓶颈，并分析适合的升级路径。'
    return pending or question


def agent_detail(messages):
    last = next((message for message in reversed(messages) if message['role'] == 'assistant' and (message['trace'] or message['workflow'])), None)
    if not last:
        return
    trace = last['trace']
    good = sum(event['status'] == '成功' for event in trace)
    label = f"AI 执行记录 · {good}/{len(trace)} 次工具成功" if trace else "AI 执行记录 · 需求处理"
    with st.container(key='agent_detail'):
        with st.expander(label, expanded=False):
            st.caption(last['mode'])
            show_workflow(last['workflow'], compact=True)
            audit = next((node['detail'] for node in reversed(last['workflow']) if node['name'] == 'fact_check'), None)
            if audit:
                st.markdown('**事实与引用校验 · ' + ('已修正' if audit.get('corrected') else '已核对') + '**')
                st.caption(audit.get('method', ''))
                for issue in audit.get('issues', []):
                    st.write('• ' + issue)
                st.caption(audit.get('scope', ''))
            if trace:
                st.dataframe(pd.DataFrame([{'工具': TOOL_LABELS.get(event['name'], event['name']), '状态': event['status'],
                                           '来源': event.get('origin', last['mode']), '耗时/ms': event['ms']} for event in trace]),
                             hide_index=True, width='stretch', height=215)
                event_id = st.selectbox('查看单次工具结果', range(len(trace)),
                                        format_func=lambda i: TOOL_LABELS.get(trace[i]['name'], trace[i]['name']),
                                        key=f'event-{last["id"]}')
                event = trace[event_id]
                st.json({'输入': event['args'], '结果': event['result']}, expanded=False)


def configuration_panel(plans, latest, profile):
    if latest['data'].get('catalog_revision', 0) != database.revision('catalog'):
        st.markdown('<div class="notice-line">目录价格已更新，可重新推荐获取当前价格。</div>', unsafe_allow_html=True)
    if latest['data']['budget'] != profile['budget'] or sorted(latest['data']['owned_ids']) != sorted(profile['owned_ids']) or latest['data'].get('demand') != profile['demand'] or latest['data'].get('constraints') != profile['constraints'] or latest['data'].get('upgrade_mode', False) != profile['upgrade_mode'] or sorted(latest['data'].get('replaceable_ids', [])) != sorted(profile['replaceable_ids'] if profile['upgrade_mode'] else []):
        st.markdown('<div class="notice-line">当前显示上次方案，需求更新后可重新推荐。</div>', unsafe_allow_html=True)
    by_strategy = {plan['strategy']: plan for plan in plans}
    if len(plans) > 1:
        strategy = st.segmented_control('选择配置方案', list(by_strategy), default=plans[0]['strategy'],
                                        format_func=lambda key: by_strategy[key]['title'],
                                        required=True, key='strategy-' + latest['id'], label_visibility='collapsed', width='stretch')
    else:
        strategy = plans[0]['strategy']
        st.caption(plans[0]['title'])
    if adjustment:=latest['data'].get('adjustment'):
        st.caption(f"定向调整 · 保留 {adjustment['retained_count']} 件原方案配件 · 新购价差 ¥{adjustment['price_difference']:+,}")
        with st.expander('本次配件调整明细'):
            st.dataframe(pd.DataFrame([{'配件':item['category'],'原型号':item['old'],'新型号':item['new'],
                                       '原参考价':item['old_price'],'新参考价':item['new_price']}
                                      for item in adjustment['changes']]),hide_index=True,width='stretch')
    if audit := latest['data'].get('rerank'):
        if audit['status'] == 'applied':
            st.caption(f"LLM 重排序 · {audit['model']} · {audit['candidate_count']} 个候选 · {audit['changed_count']} 套调整")
        else:
            st.caption('LLM 重排序 · ' + audit['message'])
        group = next((item for item in audit['groups'] if item['strategy'] == strategy), None)
        if group:
            with st.expander('LLM 候选选择记录'):
                priorities = {'gaming': '游戏性能', 'creator': '创作性能', 'upgrade': '升级空间',
                              'fit': '需求匹配', 'value': '性价比', 'cost': '新购成本', 'balance': '综合权衡'}
                if group['priority']:
                    st.caption('模型关注指标：' + priorities[group['priority']])
                ranks = {candidate: i for i, candidate in enumerate(group['model_order'], 1)}
                rows = []
                for candidate in group['candidates']:
                    candidate_id = candidate['id']
                    labels = []
                    if candidate_id == group['algorithm_selected']:
                        labels.append('算法默认')
                    if candidate_id == group['selected']:
                        labels.append('最终方案')
                    rows.append({'候选': candidate_id, '核心配件': ' / '.join(candidate['core']),
                                 '价格/元': candidate['price'], '算法得分': candidate['score'],
                                 '模型排名': str(ranks[candidate_id]) if candidate_id in ranks else '—',
                                 '选择': ' · '.join(labels)})
                st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch')
                st.caption('候选配置均先经过预算、兼容性及强制约束检查，最终方案按候选 ID 读取并复核。')
    plan_view(by_strategy[strategy], latest['id'], latest['data'])
    with st.expander('全部方案报告'):
        excel_col, pdf_col = st.columns(2, gap='small')
        excel_col.download_button('全部 Excel', export_xlsx(latest['data']), file_name=f"全部配置-{latest['id']}.xlsx",
                                  mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', type='primary',
                                  icon=':material/download:', width='stretch', on_click='ignore')
        pdf_col.download_button('全部 PDF', cached_pdf(latest['data']), file_name=f"全部配置-{latest['id']}.pdf",
                                mime='application/pdf', icon=':material/download:', width='stretch', on_click='ignore')
        stats = latest['data'].get('search_stats', {})
        if stats and not latest['data'].get('edit'):
            st.caption(f"搜索 {stats['compatible_candidates']:,} 个兼容候选，{stats['affordable_candidates']:,} 个预算内候选")
    st.caption(PRICE_LABEL)


if view == 'workbench':
    messages = database.history(session_id)
    if not plans:
        with st.container(key='welcome_shell'):
            pending = chat_panel(messages, session_id, profile, welcome=True)
            flow_slot = st.empty()
            if latest:
                st.warning(latest['data']['message'])
            if not pending:
                agent_detail(messages)
    else:
        summary = [('新购预算', budget_label), ('已拥有配件', f"{len(profile['owned_ids'])} 件"), ('当前方案', f'{len(plans)} 套')]
        st.markdown('<div class="summary-strip">' + ''.join(
            f'<div class="summary-item"><div class="summary-label">{label}</div><div class="summary-value">{value}</div></div>'
            for label, value in summary) + '</div>', unsafe_allow_html=True)
        st.space('small')
        with st.container(key='workbench_grid'):
            left, right = st.columns([1, 1.18], gap='large')
            with left, st.container(key='conversation_panel'):
                pending = chat_panel(messages, session_id, profile)
            with right, st.container(key='recommendation_panel', border=True):
                st.markdown('<div class="section">推荐配置</div>', unsafe_allow_html=True)
                flow_slot = st.empty()
                if not pending:
                    agent_detail(messages)
                configuration_panel(plans, latest, profile)
    if pending:
        run_with_progress(session_id, pending, mode, flow_slot)
        st.rerun()

if view == 'compare':
    st.caption('统一比较游戏、创作、升级与需求指标；均为课程相对评分，性价比为每千元综合分。')
    if not plans:
        st.info('生成装机配置后即可查看对比图表。')
    else:
        overview = pd.DataFrame([{'方案': p['title'], '新购支出': p['pricing']['total'], '预算剩余': p['pricing']['remaining'],
                                  '游戏指数': p.get('metrics', {}).get('gaming'), '创作指数': p.get('metrics', {}).get('creator'),
                                  '升级指数': p.get('metrics', {}).get('upgrade'), '需求匹配': p.get('metrics', {}).get('fit'),
                                  '性价比/千元': p.get('metrics', {}).get('value')} for p in plans])
        st.dataframe(overview, hide_index=True, width='stretch', column_config={
            '新购支出': st.column_config.NumberColumn(format='¥%d'), '预算剩余': st.column_config.NumberColumn(format='¥%d')})
        budget_col, score_col = st.columns(2)
        with budget_col:
            st.markdown('#### 预算分配')
            budget_data = overview.melt(id_vars='方案', value_vars=['新购支出', '预算剩余'], var_name='金额类型', value_name='人民币元')
            budget_data['顺序'] = budget_data['金额类型'].map({'新购支出': 0, '预算剩余': 1})
            budget_chart = alt.Chart(budget_data).mark_bar(cornerRadiusEnd=3).encode(
                y=alt.Y('方案:N', sort=overview['方案'].tolist(), title=None), x=alt.X('人民币元:Q', title='人民币（元）', stack='zero'),
                color=alt.Color('金额类型:N', scale=alt.Scale(domain=['新购支出', '预算剩余'], range=['#5965A8', '#DADCE5']), title=None),
                order=alt.Order('顺序:Q', sort='ascending'), tooltip=['方案', '金额类型', '人民币元']).properties(height=220)
            st.altair_chart(budget_chart, width='stretch')
        with score_col:
            st.markdown('#### 相对性能与升级空间')
            metric_labels = ['游戏指数', '创作指数', '升级指数', '需求匹配']
            score_data = overview.melt(id_vars='方案', value_vars=metric_labels, var_name='指标', value_name='相对指数')
            score_chart = alt.Chart(score_data).mark_bar(cornerRadiusEnd=2).encode(
                y=alt.Y('方案:N', sort=overview['方案'].tolist(), title=None), yOffset=alt.YOffset('指标:N', sort=metric_labels),
                x=alt.X('相对指数:Q', scale=alt.Scale(domain=[0, 100]), title='相对指数（0–100）'),
                color=alt.Color('指标:N', scale=alt.Scale(domain=metric_labels, range=['#5965A8', '#8791BA', '#B0B3BD', '#7F8590']), title=None),
                tooltip=['方案', '指标', alt.Tooltip('相对指数:Q', format='.1f')]).properties(height=240)
            st.altair_chart(score_chart, width='stretch')
        allocation_plans = {p['strategy']: p for p in plans}
        selected_strategy = st.selectbox('查看配件支出分布', list(allocation_plans),
                                         format_func=lambda strategy: allocation_plans[strategy]['title'],
                                         key=f'allocation-plan-{latest["id"]}')
        allocation_plan = allocation_plans[selected_strategy]
        allocations = pd.DataFrame(allocation_plan.get('allocation', []) or [{'name': p['category'], 'cost': p['cost']} for p in allocation_plan['pricing']['items']])
        st.bar_chart(allocations, x='name', y='cost', x_label='配件', y_label='新购支出 / 元', color='#5965A8', height=280, sort=False)
        if len(builds) > 1:
            st.markdown('#### 与上一次已保存方案比较')
            previous = {p['strategy']: p for p in builds[1]['data']['plans']}
            rows = [{'方案': p['title'], '上次新购/元': previous[p['strategy']]['pricing']['total'], '本次新购/元': p['pricing']['total'],
                     '差额/元': p['pricing']['total'] - previous[p['strategy']]['pricing']['total']} for p in plans if p['strategy'] in previous]
            if rows:
                st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch')
        if latest['data'].get('upgrade_mode'):
            st.markdown('#### 与旧电脑基线比较')
            baseline = latest['data'].get('baseline') or {}
            if baseline.get('compatibility', {}).get('status') == '不兼容':
                st.warning('登记的旧机存在基础规则冲突，升级前后指数只反映目录参数。请确认旧配件具体型号。')
            st.dataframe(pd.DataFrame([{'方案': p['title'], '游戏变化': p.get('gains',{}).get('gaming'),
                                       '创作变化': p.get('gains',{}).get('creator'), '升级变化': p.get('gains',{}).get('upgrade'),
                                       '更换件数': sum(r['status']=='更换' for r in p.get('changes',[]))} for p in plans]), hide_index=True, width='stretch')

if view == 'editor':
    editor_page(session_id,latest)

if view == 'upgrade':
    st.caption('登记原机所有配件，选择允许更换的型号，其余配件锁定。系统只计算本次新购支出。')
    OLD_PC = ['C02','M02','G03','R01','S02','P03','K02','H01']
    preset = st.button('载入 2000 元旧机升级示例（覆盖当前设置）', type='primary')
    if preset:
        if not set(OLD_PC).issubset(p['id'] for p in active_parts):
            sample = hardware_service.recommend_builds(4500, usage='1080P游戏')['plans']
            OLD_PC = sample[-1]['ids'] if sample else []
        replaceable = [p['id'] for p in active_parts if p['id'] in OLD_PC and p['category'] in ('cpu','gpu','ram')]
        database.save_profile(session_id, {'budget': 2000, 'usage': '旧电脑升级，主要玩2K游戏', 'resolution': '1440p', 'workload': 'gaming',
                          'owned_ids': OLD_PC, 'remove_owned_ids': list(set(profile['owned_ids']) - set(OLD_PC)),
                          'upgrade_mode': True, 'replaceable_ids': replaceable, 'constraints': constraints_dict()})
        st.rerun()
    names = {p['id']: f"{CATEGORIES[p['category']]} · {p['name']} ({p['id']})" for p in all_parts}
    setup_a, setup_b = st.columns([1,1])
    with setup_a:
        enabled = st.toggle('启用旧电脑升级模式', value=profile['upgrade_mode'], key=f'upgrade-mode-{session_id}-{profile["upgrade_mode"]}')
        budget_input = st.number_input('本次新购预算 / 元', min_value=0, max_value=1000000, value=profile['budget'] or 0, step=100, key=f'upgrade-budget-{session_id}-{profile["budget"]}')
        use_resolution = st.selectbox('升级目标分辨率', list(RESOLUTIONS), index=list(RESOLUTIONS).index(demand['resolution']), format_func=RESOLUTIONS.get, key=f'upgrade-res-{session_id}-{demand["resolution"]}')
        use_workload = st.selectbox('升级主要场景', list(WORKLOADS), index=list(WORKLOADS).index(demand['workload']), format_func=WORKLOADS.get, key=f'upgrade-use-{session_id}-{demand["workload"]}')
    with setup_b:
        inventory = st.multiselect('已有配件（每类一个目录型号）', list(names), default=profile['owned_ids'], format_func=names.get,
                                   key=f'upgrade-inventory-{session_id}-{",".join(profile["owned_ids"])}')
        replaceable = st.multiselect('允许更换的已有配件', inventory, default=[i for i in profile['replaceable_ids'] if i in inventory],
                                     format_func=names.get, key=f'upgrade-replace-{session_id}-{",".join(inventory)}-{",".join(profile["replaceable_ids"])}')
        known_categories = {p['category'] for p in all_parts if p['id'] in inventory}
        missing = [CATEGORIES[c] for c in CATEGORIES if c not in known_categories]
        if enabled and missing:
            st.warning('旧机还缺少：' + '、'.join(missing) + '。补齐后才能准确计算升级支出。')
        elif enabled:
            st.success(f'已登记 {len(inventory)} 件，允许更换 {len(replaceable)} 件，其余锁定。')
    buttons = st.columns(2)
    save_setup = buttons[0].button('保存旧机及升级设置', width='stretch')
    generate_upgrade = buttons[1].button('保存并生成升级 / 装机方案', width='stretch', type='primary')
    if save_setup or generate_upgrade:
        try:
            database.save_profile(session_id, {'budget': budget_input or None, 'resolution': use_resolution, 'workload': use_workload,
                                  'owned_ids': inventory, 'remove_owned_ids': list(set(profile['owned_ids']) - set(inventory)),
                                  'upgrade_mode': enabled, 'replaceable_ids': replaceable})
            if generate_upgrade:
                run_with_progress(session_id, '根据当前已保存的旧机升级设置和预算推荐三套升级方案。' if enabled else '根据当前已保存的装机约束和预算重新推荐配置。', mode)
                navigate('workbench')
            st.rerun()
        except ValueError as error:
            st.error(str(error))
    st.divider()
    st.markdown('### 装机强制约束与软偏好')
    st.caption('强制条件在评分之前过滤，软偏好仅影响排序。可预留部分预算而无需把钱全部花完。')
    rules = profile['constraints']
    revision = json.dumps(rules, sort_keys=True)
    with st.form(f'constraints-form-{session_id}-{revision}'):
        hard, soft = st.columns([1.3,1])
        with hard:
            st.markdown('#### 强制条件')
            min_ram = st.number_input('最低内存容量（GB）', 0, 256, rules['min_ram_gb'], step=8)
            min_ssd = st.number_input('最低 SSD 容量（GB）', 0, 16000, rules['min_ssd_gb'], step=500)
            reserve = st.number_input('必须预留预算（元）', 0, 1000000, rules['reserve'], step=100)
            cpu_brand = st.selectbox('CPU 限定品牌', ['any','AMD','Intel'], index=['any','AMD','Intel'].index(rules['cpu_brand']), format_func=lambda x:'不限' if x=='any' else x)
            gpu_brand = st.selectbox('显卡限定品牌', ['any','AMD','NVIDIA'], index=['any','AMD','NVIDIA'].index(rules['gpu_brand']), format_func=lambda x:'不限' if x=='any' else x)
            memory_type = st.selectbox('内存平台', ['any','DDR4','DDR5'], index=['any','DDR4','DDR5'].index(rules['memory_type']), format_func=lambda x:'不限' if x=='any' else x)
            case_size = st.selectbox('机箱规格', list(CASE_LABELS), index=list(CASE_LABELS).index(rules['case_size']), format_func=CASE_LABELS.get)
        with soft:
            st.markdown('#### 软偏好')
            pref_cpu = st.selectbox('优先 CPU 品牌', ['any','AMD','Intel'], index=['any','AMD','Intel'].index(rules['preferred_cpu_brand']), format_func=lambda x:'无偏好' if x=='any' else x)
            pref_gpu = st.selectbox('优先显卡品牌', ['any','AMD','NVIDIA'], index=['any','AMD','NVIDIA'].index(rules['preferred_gpu_brand']), format_func=lambda x:'无偏好' if x=='any' else x)
            st.caption('偏好命中增加少量排序分，匹配度更高的其他品牌仍可能入选。')
            st.write('**当前限制**')
            st.write('；'.join(describe_constraints(rules)) or '未设置附加限制。')
        if st.form_submit_button('保存装机约束', type='primary'):
            database.save_profile(session_id, {'constraints': {'min_ram_gb':min_ram,'min_ssd_gb':min_ssd,'reserve':reserve,
                                  'cpu_brand':cpu_brand,'gpu_brand':gpu_brand,'memory_type':memory_type,'case_size':case_size,
                                  'preferred_cpu_brand':pref_cpu,'preferred_gpu_brand':pref_gpu}})
            st.rerun()
    if st.button('清除全部附加约束'):
        database.save_profile(session_id, {'constraints': constraints_dict()})
        st.rerun()

if view == 'product':
    st.caption('比较价格、相对指数、目录参数以及对当前已有配件可判断的兼容性规则。')
    selected_category = st.selectbox('选择比较类别', list(CATEGORIES), index=list(CATEGORIES).index('gpu'), format_func=CATEGORIES.get)
    products = {p['id']: p['name'] for p in all_parts if p['category'] == selected_category}
    initial = ['G04','G05'] if selected_category == 'gpu' and {'G04','G05'}.issubset(products) else list(products)[:2]
    selected_ids = st.multiselect('选择 2–4 款型号', list(products), default=initial,
                                  format_func=products.get, max_selections=4, key=f'product-selection-{session_id}-{selected_category}')
    if st.button('对比所选硬件', type='primary', disabled=len(selected_ids)<2):
        result = compare_hardware(selected_ids, profile['owned_ids'])
        st.session_state['product_comparison'] = (session_id, tuple(selected_ids), result)
    stored = st.session_state.get('product_comparison')
    if stored and stored[0] == session_id and stored[1] == tuple(selected_ids):
        result = stored[2]
        rows = pd.DataFrame([{'型号': p['name'], '参考价/元': p['reference_price'], '游戏指数': p['game_index'], '创作指数': p['creator_index'],
                             '功耗/容量 W':p['power'], '容量': p['capacity'], '插槽':p['socket'], '内存类型':p['memory_type'],
                             '已有配件兼容性':p['compatibility']['status'] if p['compatibility'] else '待登记其他配件'} for p in result['parts']])
        st.dataframe(rows, hide_index=True, width='stretch')
        if any(p['game_index'] is not None for p in result['parts']):
            chart = rows.melt(id_vars='型号',value_vars=['游戏指数','创作指数'],var_name='指标',value_name='相对指数')
            st.bar_chart(chart, x='型号', y='相对指数', color='指标', stack=False, horizontal=True, height=250)
        for part in result['parts']:
            with st.expander(part['name']):
                st.write(part['notes'])
                if part['compatibility']:
                    for rule in part['compatibility']['checks']:
                        st.write(f"{rule['status']} · {rule['rule']}：{rule['detail']}")
                    st.caption('待补齐：' + '、'.join(part['compatibility']['missing']) if part['compatibility']['missing'] else '已提供完整目录配件。')
        st.caption(result['price_note'])

if view == 'diagnosis':
    diagnosis_page(session_id, profile, builds, all_parts)

if view == 'workflow':
    st.caption('绿色为已通过节点，黄色为降级，红色为失败，灰色为跳过或未经过。条件分支依照实际请求和校验结果执行。')
    workflow_messages = [m for m in reversed(database.history(session_id)) if m.get('workflow')]
    if workflow_messages:
        selected_run = st.selectbox('历史工作流', range(len(workflow_messages)), format_func=lambda i: workflow_messages[i]['created'].replace('T',' ')+' · '+workflow_messages[i]['mode']+' · '+str(workflow_messages[i]['id']))
        show_workflow(workflow_messages[selected_run]['workflow'])
    else:
        show_workflow([])

if view == 'monitor':
    monitor_page(session_id)

if view == 'knowledge':
    chunks = load_chunks()
    current_revision = database.revision('knowledge')
    if st.session_state.get('rag_revision') != current_revision:
        st.session_state.pop('rag_result', None)
        st.session_state.pop('rag_evaluation', None)
        st.session_state['rag_revision'] = current_revision
    sources = sorted({d.metadata['source'] for d in chunks})
    stats_cols = st.columns(3)
    stats_cols[0].metric('知识文档', f'{len(sources)} 篇')
    stats_cols[1].metric('可追溯知识块', f'{len(chunks)} 个')
    stats_cols[2].metric('检索召回', '最多 4 条')
    rag_view = st.segmented_control('RAG 任务', ['知识检索', '检索评估', '原文浏览'], default='知识检索',
                                    required=True, key='rag-view', label_visibility='collapsed')
    if rag_view == '知识检索':
        st.caption('向量相似度检索与中文关键词召回经 RRF 融合，返回小节、引用编号和实际搜索方式。')
        with st.form('rag-search'):
            search_query = st.text_input('搜索知识库', value='2K 游戏如何分配 CPU 和显卡预算？')
            selected_mode = st.radio('向量模式', ['auto', 'local'], format_func=lambda x: '自动 / 优先语义向量' if x == 'auto' else '本地向量', horizontal=True)
            st.caption('真实语义模式会向阿里云 Embedding API 发送待编码的知识文本或查询；向量索引保存在本机。')
            submitted = st.form_submit_button('检索知识库', type='primary')
        if submitted and search_query.strip():
            with st.spinner('执行向量与关键词融合检索…'):
                st.session_state['rag_result'] = rag_service.retrieve_hardware_knowledge(search_query, None if selected_mode == 'auto' else 'local')
        if st.session_state.get('rag_result'):
            show_sources(st.session_state['rag_result'])
    elif rag_view == '检索评估':
        st.markdown('### RAG 检索质量评估')
        st.caption(f'{len(sample_questions())} 道人工标注题目，统一取 Top-4 知识块，比较真实关键词、向量和混合 RRF。')
        st.caption(f'当前知识修订 {current_revision}。评估标注基于内置文档来源，编辑、停用或新增文档会影响评估结果。')
        evaluation_mode = st.radio('评估向量模式', ['local','dashscope'], format_func=lambda x:'本地向量（无需 API）' if x=='local' else '真实语义 Embedding', horizontal=True)
        st.caption('真实语义评估使用云端 Embedding API；选本地向量可在本机完成检索评估。')
        if st.button(f'运行 {len(sample_questions())} 题检索评估', type='primary'):
            with st.spinner('正在实际召回全部问题并计算指标…'):
                st.session_state['rag_evaluation'] = evaluate_rag(evaluation_mode)
        evaluation = st.session_state.get('rag_evaluation')
        if evaluation:
            st.write(f"实际向量方式：**{evaluation['embedding']}** · {evaluation['questions']} 题 · {evaluation['duration_ms']} ms" + (' · 语义接口降级' if evaluation['fallback'] else ''))
            results = pd.DataFrame([{'方法':row['method'], '命中率':round(row['hit']*100,1), '召回率':round(row['recall']*100,1),
                                     '精确率':round(row['precision']*100,1),'MRR':round(row['mrr']*100,1)} for row in evaluation['metrics']])
            st.dataframe(results, hide_index=True, width='stretch', column_config={key:st.column_config.NumberColumn(format='%.1f%%') for key in ('命中率','召回率','精确率','MRR')})
            plot = results.melt(id_vars='方法', var_name='指标',value_name='百分比')
            chart = alt.Chart(plot).mark_bar(cornerRadiusEnd=2).encode(y=alt.Y('方法:N', title=None), yOffset='指标:N',
                    x=alt.X('百分比:Q',scale=alt.Scale(domain=[0,100]),title='%'), color=alt.Color('指标:N',scale=alt.Scale(range=['#5965A8','#8791BA','#B0B3BD','#7F8590'])),tooltip=['方法','指标','百分比']).properties(height=235)
            st.altair_chart(chart,width='stretch')
            st.caption(evaluation['definition'] + '；各方法的分数来自实测，不预设混合一定最高。')
            inspected = st.selectbox('查看单题评估依据', [q['id'] for q in sample_questions()], format_func=lambda i: next(q['question'] for q in sample_questions() if q['id']==i))
            for row in (r for r in evaluation['details'] if r['id']==inspected):
                st.write(f"**{row['method']}** · 标注来源 {', '.join(row['expected_sources'])} · 召回引用 {', '.join(row['retrieved_citations']) or '无'} · 召回率 {row['recall']:.0%}")
        comparison_path = Path(__file__).parent / 'data' / 'rag_evaluation_comparison.json'
        if comparison_path.is_file():
            comparison = json.loads(comparison_path.read_text(encoding='utf-8'))
            with st.expander('内置知识库优化前后实测对比'):
                st.caption('固定 60 题、相同真实 Embedding 和 Top-4 检索参数的版本快照。新增主题可能在旧知识库中缺失。')
                rows = [{'知识库':label, '方法':m['method'], '命中率':m['hit']*100, '召回率':m['recall']*100,
                         '精确率':m['precision']*100, 'MRR':m['mrr']} for label,key in (('优化前','before'),('优化后','after'))
                        for m in comparison[key]['metrics']]
                st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch', column_config={
                    **{key:st.column_config.NumberColumn(format='%.2f%%') for key in ('命中率','召回率','精确率')},
                    'MRR':st.column_config.NumberColumn(format='%.4f')})
                st.download_button('下载完整评估与单题引用', comparison_path.read_bytes(),
                                   file_name='RAG检索优化对比.json', mime='application/json', on_click='ignore')
    elif rag_view == '原文浏览':
        selected_source = st.selectbox('浏览原始知识文档', sources)
        for chunk in chunks:
            if chunk.metadata['source'] == selected_source:
                st.markdown(f"**{chunk.metadata['section']} [{chunk.metadata['citation']}]**")
                st.write(chunk.page_content)
                if chunk.metadata.get('references'):
                    st.markdown('资料依据：' + chunk.metadata['references'])

if view == 'kb_admin':
    knowledge_page()

if view == 'catalog':
    catalog_sections = ['装机推荐库', '真实市场目录', '详细规格'] if USE_REAL_CATALOG else ['装机推荐库']
    section = st.segmented_control('目录范围', catalog_sections, default=catalog_sections[0],
                                   required=True, key='catalog-section', label_visibility='collapsed')
    if section == '装机推荐库':
        st.caption(f'{len(active_parts)} 款当前装机配件 · 参与预算计算、推荐及基础兼容性检查。')
        st.caption(CATALOG_VERSION + ' · ' + PRICE_LABEL + '。同型号不同 SKU 的尺寸、供电与价格可能变化。')
        c1, c2 = st.columns([1, 2])
        category = c1.selectbox('配件类型', [''] + list(CATEGORIES), format_func=lambda c: CATEGORIES.get(c, '全部类型'))
        keyword = c2.text_input('搜索型号或 ID', placeholder='RTX 4060、B650、C04…')
        price_ceiling = max(5000, ((max(p['price'] for p in active_parts) + 99) // 100) * 100)
        max_price = st.slider('参考价格上限（元）', 100, price_ceiling, price_ceiling, 100)
        parts = hardware_service.search_hardware(keyword, category, max_price)
        frame = pd.DataFrame([{'ID': p['id'], '分类': CATEGORIES[p['category']], '型号': p['name'], '参考价/元': p['price'],
                               '价格来源': p['price_source'], '采集日期': p['price_date'], '插槽': p['socket'], '内存': p['memory'],
                               '功耗/容量 W': p['watts'] or None, 'Blender中位分':p.get('benchmark',{}).get('median_score'),
                               '样本数':p.get('benchmark',{}).get('samples'),'规格链接':p.get('specification_url'), '说明': p['notes']} for p in parts])
        st.dataframe(frame, hide_index=True, width='stretch',column_config={'规格链接':st.column_config.LinkColumn('规格链接')})
    elif section == '真实市场目录':
        st.markdown("#### 真实市场硬件数据")
        st.caption('Pricify 开放数据 · 美国零售市场 2026-W41 至 W51 · 按 SKU 去重保留最近一周记录。'
                   '人民币列统一按 2026-12-18 中间价 6.7060 折算，空白表示该周无价格。下方目录用于查询参考。')
        market = pd.read_csv(REAL_CATALOG_DIR / 'market_latest.csv', dtype={'part_number': str, 'upc': str})
        labels = CATEGORIES | {'hdd': '机械硬盘 / 外置硬盘', 'ecc': '服务器 ECC 内存'}
        x1, x2 = st.columns([1, 2])
        mc = x1.selectbox('真实市场分类', [''] + sorted(market['category'].unique()),
                          format_func=lambda value: labels.get(value, '全部'))
        mk = x2.text_input('搜索真实型号 / 品牌 / SKU', placeholder='9800X3D、Samsung、DUAL-RTX5060')
        shown = market
        if mc:
            shown = shown[shown['category'] == mc]
        if mk.strip():
            from services.hardware_service import normalize
            query = normalize(mk)
            mask = shown[['name', 'maker', 'part_number']].fillna('').apply(
                lambda column: column.map(lambda value: query in normalize(str(value)))).any(axis=1)
            shown = shown[mask]
        st.caption(f'共 {len(market):,} 个市场条目 · 当前显示 {len(shown):,} 条 · 可通过来源链接核查')
        shown = shown.assign(category=shown['category'].map(labels))
        columns = {'category': '分类', 'name': '真实型号', 'maker': '品牌', 'part_number': 'SKU',
                   'observed_on': '记录日期', 'price_usd': '美元参考价', 'price_cny_ref': '人民币折算',
                   'lowest_store': '报价商家', 'source_url': '来源链接'}
        st.dataframe(shown[list(columns)].rename(columns=columns), hide_index=True, width='stretch',
                     column_config={'来源链接': st.column_config.LinkColumn('来源链接')})
        st.download_button('下载完整真实硬件数据 CSV', (REAL_CATALOG_DIR / 'market_latest.csv').read_bytes(),
                           file_name='真实硬件目录-2026W51.csv', mime='text/csv', on_click='ignore')
    elif section == '详细规格':
        st.caption(f'{len(active_parts)} 款当前目录硬件，可查看完整规格、价格来源及测量依据。')
        by_id = {p['id']:p for p in active_parts}
        chosen = st.selectbox('选择硬件型号', list(by_id), format_func=lambda k: f"{CATEGORIES[by_id[k]['category']]} · {by_id[k]['name']} ({k})")
        st.json(by_id[chosen], expanded=True)
        st.download_button('下载当前装机推荐库 JSON',json.dumps(active_parts,ensure_ascii=False,indent=2),file_name='当前装机推荐库.json',mime='application/json',on_click='ignore')

if view == 'catalog_admin':
    catalog_page(active_parts)

if view == 'history':
    if not builds:
        st.info('还没有保存的方案。回到装机工作台开始咨询。')
    else:
        for build in builds:
            data = build['data']
            with st.expander(f"{build['created'].replace('T', ' ')}  ·  ¥{data['budget']:,}  ·  {len(data['plans'])} 套方案"):
                st.caption(data['usage'] or '用途未填写')
                st.write(data['message'])
                if data['plans']:
                    st.download_button('↓ 下载该次全部方案 Excel', export_xlsx(data), file_name=f"配置历史-{build['id']}.xlsx",
                                       mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', key=f'history-xlsx-{build["id"]}', on_click='ignore')
                    st.download_button('↓ 下载该次 PDF 报告', cached_pdf(data), file_name=f"配置历史-{build['id']}.pdf",
                                       mime='application/pdf', key=f'history-pdf-{build["id"]}', on_click='ignore')
                for plan in data['plans']:
                    st.write(f"**{plan['title']}** 　¥{plan['pricing']['total']:,}　 ·　 {plan['compatibility']['status']}")
                    st.download_button('下载 ' + plan['title'], hardware_service.export_csv(plan),
                                       file_name=f"装机配置-{build['id']}-{plan['strategy']}.csv", mime='text/csv',
                                       key=f'history-{build["id"]}-{plan["strategy"]}')

