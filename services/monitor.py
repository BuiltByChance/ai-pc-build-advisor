"""Actual per-call model telemetry. Prompts and credentials are never recorded here."""
from threading import Lock
from time import perf_counter

from langchain_core.callbacks import BaseCallbackHandler


class ModelUsageRecorder(BaseCallbackHandler):
    def __init__(self):
        self._active = {}
        self._calls = []
        self._lock = Lock()

    def _start(self, run_id, kwargs):
        invocation=kwargs.get('invocation_params') or {}
        model=invocation.get('model') or invocation.get('model_name') or '未报告'
        with self._lock:
            self._active.setdefault(str(run_id),(perf_counter(),model))

    def on_chat_model_start(self, serialized, messages, *, run_id, **kwargs):
        self._start(run_id,kwargs)

    def on_llm_start(self, serialized, prompts, *, run_id, **kwargs):
        self._start(run_id,kwargs)

    def on_llm_end(self, response, *, run_id, **kwargs):
        output=response.llm_output or {}
        usage=output.get('token_usage') or output.get('usage') or {}
        model=output.get('model_name') or output.get('model')
        for group in response.generations:
            for generation in group:
                message=getattr(generation,'message',None)
                if message is not None:
                    metadata=getattr(message,'response_metadata',{}) or {}
                    model=model or metadata.get('model_name') or metadata.get('model')
                    usage=usage or getattr(message,'usage_metadata',None) or metadata.get('token_usage') or {}
        self._finish(run_id,'成功',usage,model)

    def on_llm_error(self, error, *, run_id, **kwargs):
        self._finish(run_id,'失败',{},None,type(error).__name__)

    def _finish(self, run_id, status, usage, model=None, error=None):
        def count(*keys):
            value=next((usage[k] for k in keys if k in usage),None)
            return value if isinstance(value,int) and value>=0 else None
        input_tokens=count('input_tokens','prompt_tokens'); output_tokens=count('output_tokens','completion_tokens')
        total_tokens=count('total_tokens')
        if total_tokens is None and input_tokens is not None and output_tokens is not None:
            total_tokens=input_tokens+output_tokens
        with self._lock:
            started=self._active.pop(str(run_id),None)
            if started is None:
                return
            start, fallback_model=started
            self._calls.append({'id':str(run_id),'model':model or fallback_model,'status':status,
                'ms':round((perf_counter()-start)*1000),'input_tokens':input_tokens,'output_tokens':output_tokens,
                'total_tokens':total_tokens,'error_type':error})

    def calls(self):
        with self._lock:
            return [dict(row) for row in self._calls]


def summarize_runs(runs):
    calls=[]; tools=[]; nodes=[]; durations=[]; records=[]
    for run in runs:
        telemetry=run.get('telemetry') or {}; model_calls=telemetry.get('model_calls',[])
        trace=run.get('trace',[]); workflow=run.get('workflow',[])
        calls.extend(model_calls); tools.extend(trace); nodes.extend(workflow)
        if isinstance(telemetry.get('wall_ms'),int): durations.append(telemetry['wall_ms'])
        records.append({'id':run['id'],'session':run.get('title',run.get('session_id')),'created':run['created'],
                        'mode':run['mode'],'wall_ms':telemetry.get('wall_ms'),'model_calls':len(model_calls),
                        'input_tokens':sum(c['input_tokens'] for c in model_calls if c.get('input_tokens') is not None) if any(c.get('input_tokens') is not None for c in model_calls) else None,
                        'output_tokens':sum(c['output_tokens'] for c in model_calls if c.get('output_tokens') is not None) if any(c.get('output_tokens') is not None for c in model_calls) else None,
                        'tools':len(trace),'workflow_retries':sum(n['name']=='retry' for n in workflow),
                        'fact_corrections':sum(n['name']=='fact_check' and n.get('detail',{}).get('corrected',False) for n in workflow if isinstance(n.get('detail'),dict))})
    return {'turns':len(runs),'recorded_turns':len(durations),'avg_wall_ms':round(sum(durations)/len(durations)) if durations else None,
            'model_calls':len(calls),'model_successes':sum(c['status']=='成功' for c in calls),
            'usage_known':sum(c.get('total_tokens') is not None for c in calls),
            'input_tokens':sum(c['input_tokens'] for c in calls if c.get('input_tokens') is not None),
            'output_tokens':sum(c['output_tokens'] for c in calls if c.get('output_tokens') is not None),
            'total_tokens':sum(c['total_tokens'] for c in calls if c.get('total_tokens') is not None),
            'input_output_known':sum(c.get('input_tokens') is not None and c.get('output_tokens') is not None for c in calls),
            'tools':len(tools),'tool_successes':sum(t['status']=='成功' for t in tools),
            'rag_calls':sum(n['name']=='retrieve' for n in nodes),'rag_ms':sum(n['ms'] for n in nodes if n['name']=='retrieve'),
            'retries':sum(n['name']=='retry' for n in nodes),'fact_corrections':sum(r['fact_corrections'] for r in records),
            'records':records,'calls':calls}
