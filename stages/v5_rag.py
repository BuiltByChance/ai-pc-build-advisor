"""老师 V5 的 RAG 链：Runnable、Prompt 和检索器。"""
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnablePassthrough, RunnableLambda
from langchain_core.output_parsers import StrOutputParser

from config.llm_factory import get_chat_model
from services.rag_service import retrieve_hardware_knowledge


def build_v5_chain():
    prompt = ChatPromptTemplate.from_messages([
        ('system', '依据知识库回答硬件问题并标注来源。\n{context}'), ('human', '{question}')])
    return (RunnablePassthrough.assign(context=RunnableLambda(lambda x: retrieve_hardware_knowledge(x['question'])))
            | prompt | get_chat_model() | StrOutputParser())
