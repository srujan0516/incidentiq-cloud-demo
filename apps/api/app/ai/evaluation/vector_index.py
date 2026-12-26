"""FAISS Vector Index for Incident Similarity Retrieval."""

import time
from typing import Any

import faiss
from sentence_transformers import SentenceTransformer


class FAISSIncidentIndex:
    """In-memory FAISS vector index implementing dense cosine similarity search."""

    def __init__(self, model_name: str = "all-MiniLM-L6-v2", dimension: int = 384):
        self.model_name = model_name
        self.dimension = dimension
        self.model = SentenceTransformer(model_name)
        # Using IndexFlatIP on L2-normalized vectors produces exact Cosine Similarity
        self.index = faiss.IndexFlatIP(dimension)
        self.indexed_ids: list[str] = []
        self.id_to_metadata: dict[str, dict[str, Any]] = {}

    def build_index(self, incidents: list[dict[str, Any]]) -> float:
        """Encode all incidents and populate the FAISS index.

        Returns:
            build_time_seconds: Total time taken to encode and build index.
        """
        t0 = time.perf_counter()
        texts = []
        self.indexed_ids = []
        self.id_to_metadata = {}

        for inc in incidents:
            title = inc.get("title", "")
            desc = inc.get("description", "") or ""
            text = f"{title}. {desc}".strip()
            texts.append(text)
            self.indexed_ids.append(inc["id"])
            self.id_to_metadata[inc["id"]] = inc

        if texts:
            embeddings = self.model.encode(
                texts,
                batch_size=32,
                show_progress_bar=False,
                convert_to_numpy=True,
            ).astype("float32")
            faiss.normalize_L2(embeddings)
            self.index.reset()
            self.index.add(embeddings)

        build_time = time.perf_counter() - t0
        return build_time

    def search(
        self,
        query_text: str,
        top_k: int = 10,
        exclude_id: str | None = None,
    ) -> tuple[list[str], list[float], float, float]:
        """Execute semantic search against the FAISS index.

        Returns:
            (retrieved_ids, similarities, embedding_time_ms, search_latency_ms)
        """
        # 1. Measure Embedding Time
        t_emb_start = time.perf_counter()
        query_vec = self.model.encode(
            [query_text],
            convert_to_numpy=True,
        ).astype("float32")
        faiss.normalize_L2(query_vec)
        embedding_time_ms = (time.perf_counter() - t_emb_start) * 1000.0

        # 2. Measure FAISS Search Latency
        # Request top_k + 1 in case we need to filter out the query incident itself
        k_request = min(top_k + (1 if exclude_id else 0), max(1, self.index.ntotal))
        t_search_start = time.perf_counter()
        distances, indices = self.index.search(query_vec, k_request)
        search_latency_ms = (time.perf_counter() - t_search_start) * 1000.0

        retrieved_ids = []
        similarities = []

        for dist, idx in zip(distances[0], indices[0], strict=False):
            if idx < 0 or idx >= len(self.indexed_ids):
                continue
            cand_id = self.indexed_ids[idx]
            if exclude_id and cand_id == exclude_id:
                continue
            retrieved_ids.append(cand_id)
            similarities.append(float(dist))
            if len(retrieved_ids) >= top_k:
                break

        return retrieved_ids, similarities, embedding_time_ms, search_latency_ms
