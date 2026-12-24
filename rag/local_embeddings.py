"""本地中文 n-gram 哈希向量。实现 LangChain Embeddings 接口，无网络依赖。"""
import hashlib
import math
import re
from collections import Counter

from langchain_core.embeddings import Embeddings


class ChineseNgramEmbeddings(Embeddings):
    dimension = 1024

    def _embed(self, text: str) -> list[float]:
        cleaned = re.sub(r'[^\w\u4e00-\u9fff]+', ' ', text.lower())
        words = re.findall(r'[a-z0-9]+|[\u4e00-\u9fff]+', cleaned)
        counts = Counter()
        for word in words:
            if re.search(r'[\u4e00-\u9fff]', word):
                for size in (1, 2, 3):
                    for i in range(len(word) - size + 1):
                        counts[word[i:i + size]] += size
            else:
                counts[word] += 3
        vector = [0.0] * self.dimension
        for term, count in counts.items():
            digest = hashlib.blake2b(term.encode(), digest_size=8).digest()
            index = int.from_bytes(digest, 'little') % self.dimension
            vector[index] += 1 + math.log(count)
        norm = math.sqrt(sum(x*x for x in vector)) or 1
        return [x / norm for x in vector]

    def embed_documents(self, texts):
        return [self._embed(text) for text in texts]

    def embed_query(self, text):
        return self._embed(text)
