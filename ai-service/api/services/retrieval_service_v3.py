"""V3 Retrieval service with Graph Analytics.

Hybrid retrieval design:
1) Vector retrieval (semantic match)
2) KG expansion (1-2 hops)
3) Centrality-based ranking (structural importance)
4) Community-aware pruning (output diversity + memory optimization)

Enhanced with TraceCAG principles for optimal LLM context.
"""

from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np

from api.models.v3_schemas import (
    ExamplePair,
    KGHits,
    RetrievalBundleV3,
    V3PipelineContext,
    VectorHit,
)
from api.services.embedding_service_v3 import EmbeddingServiceV3
from api.services.graph_analytics import get_graph_analytics
from api.services.kg_service_v3 import KnowledgeGraphServiceV3
from api.services.trace_cag.env_helpers import kg_context_v2
from api.services.trace_cag.kg_utils import CEFR_DISTANCE_BOOST, _CEFR_ORD, kg_concept_text, level_is_reliable


logger = logging.getLogger(__name__)

# A learner turn either names one of the graph's topics or it does not, and the
# two are cleanly separable: over 120 topic phrasings the best topic similarity
# has median 0.550 (p10 0.412); over 120 grammar/idiom questions drawn from the
# graph itself it has median 0.180 (p90 0.287). At 0.40 the gate keeps 91.7% of
# topic turns and misroutes 2.5% of the rest.
_TOPIC_ROUTE_MIN_SIM = 0.40
_TOPIC_ROUTE_TOP_N = 2
_TOPIC_PREFIX = "topic:"


@dataclass
class RetrievalConfig:
    """Configuration for retrieval behavior."""
    # Vector retrieval settings
    vector_top_k: int = 10
    min_similarity: float = 0.3
    
    # Centrality settings
    use_centrality_ranking: bool = True
    centrality_boost: float = 0.3
    min_centrality: float = 0.05
    
    # Community settings
    use_community_detection: bool = True
    community_match_boost: float = 0.2
    prefer_community_diversity: bool = True
    
    # Output pruning
    max_output_concepts: int = 5
    
    # Memory optimization
    enable_pruning: bool = True


class RetrievalServiceV3:
    """
    Enhanced retrieval service with Graph Analytics.
    
    Key optimizations:
    - Centrality ranking: Prioritize structurally important concepts
    - Community detection: Group related concepts, ensure diversity
    - Smart pruning: Output only necessary information
    """
    
    # Concept embeddings stacked for one matmul; rebuilt when _concept_embeddings is replaced.
    _concept_order: List[str] = []
    _concept_row: Dict[str, int] = {}
    _concept_matrix: Optional[np.ndarray] = None
    _matrix_source: Optional[Dict[str, np.ndarray]] = None
    _concept_level_ord: np.ndarray = np.zeros(0, dtype=np.int16)

    def __init__(
        self,
        kg: KnowledgeGraphServiceV3,
        config: Optional[RetrievalConfig] = None,
    ):
        self.kg = kg
        self.config = config or RetrievalConfig()
        analytics_enabled = os.getenv("V3_ENABLE_GRAPH_ANALYTICS", "true").lower() in {"1", "true", "yes"}
        if not analytics_enabled:
            # ponytail: skip O(VE) NetworkX analytics on latency-sensitive nodes;
            # enable it on larger workers when structural reranking is required.
            self.config.use_centrality_ranking = False
            self.config.use_community_detection = False
        self.embedder = EmbeddingServiceV3()
        self.analytics = get_graph_analytics(kg)
        
        # Cache for embeddings
        self._concept_cache: Dict[str, Dict[str, str]] = {}
        self._concept_embeddings: Dict[str, np.ndarray] = {}
        # Tier-1 routing index: topic ids, their stacked embeddings, members
        self._topic_ids: List[str] = []
        self._topic_matrix: Optional[np.ndarray] = None
        
        # Pre-compute analytics on init
        if analytics_enabled:
            self._precompute_analytics()
    
    def _precompute_analytics(self) -> None:
        """Pre-compute graph analytics and warm the concept embedding cache."""
        try:
            self.analytics.compute_centrality()
            logger.info("Graph analytics pre-computed successfully")
            
            # Pre-warm concept embeddings
            concepts = self.kg.get_concepts()
            if concepts:
                self._refresh_concept_cache(concepts)
                logger.info(f"Concept embedding cache pre-warmed successfully for {len(concepts)} concepts")
        except Exception as e:
            logger.warning(f"Failed to pre-compute analytics or embeddings: {e}")
    
    async def retrieve(
        self,
        query: str,
        seed_concepts: List[str],
        ctx: V3PipelineContext,
    ) -> RetrievalBundleV3:
        """
        Retrieve relevant concepts using hybrid approach.
        
        Steps:
        1. Semantic vector retrieval
        2. KG expansion from seeds
        3. Centrality-based ranking
        4. Community-aware pruning
        
        Args:
            query: User query text
            seed_concepts: Initial concepts from diagnosis
            ctx: Pipeline context with learner info
            
        Returns:
            RetrievalBundleV3 with optimized concept set
        """
        # Tier 1: is this turn about one of the graph's topics? If so its own
        # subgraph is a better corpus than all 15,129 concepts — measured over
        # the 120 learner phrasings, restricting to the top-2 topics moves
        # recall 89.2% -> 92.5% and the share of on-topic evidence 73.5% ->
        # 87.7%, at 60 dot products instead of a full scan.
        # Embed once. Routing and retrieval both need the query vector, and a
        # second encode is ~30ms against an 80ms vector budget — enough on its
        # own to push the stage past its deadline and drop it entirely.
        # Off the event loop: the encode is the rest of this stage's cost, and wait_for cannot interrupt it here.
        query_vec = await asyncio.to_thread(self.embedder.embed_text, (query or "").strip())
        # Handed to the caller on the per-request context so concept cards reuse it instead of encoding again.
        ctx.query_vec = query_vec
        routed_topics, topic_similarity = self.route_to_topics(query, query_vec=query_vec)
        if routed_topics:
            members = self.kg.get_topic_members()
            pool = [cid for topic in routed_topics for cid in members.get(topic, [])]
            if pool:
                return RetrievalBundleV3(
                    query=query,
                    # Centrality and community pruning are deliberately skipped:
                    # both spread the selection across communities, which is the
                    # opposite of what a turn already narrowed to one topic wants.
                    vector_hits=self._semantic_retrieval(
                        query,
                        limit=self.config.vector_top_k,
                        restrict_to=pool,
                        query_vec=query_vec,
                        learner_level=ctx.learner_level,
                    ),
                    kg_hits=KGHits(seed_nodes=routed_topics, expanded_nodes=[], paths=[]),
                    routed_topics=routed_topics,
                    topic_similarity=topic_similarity,
                )

        # Step 1: KG expansion
        kg_hits = await self.kg.expand(seed_nodes=seed_concepts, hops=1)
        
        # Step 2: Semantic retrieval
        all_vector_hits = self._semantic_retrieval(
            query,
            limit=self.config.vector_top_k,
            query_vec=query_vec,
            learner_level=ctx.learner_level,
        )
        
        # Step 3: Apply centrality ranking if enabled
        if self.config.use_centrality_ranking:
            all_vector_hits = self._rank_by_centrality(
                all_vector_hits,
                seed_concepts,
            )
        
        # Step 4: Apply community-aware pruning if enabled
        if self.config.enable_pruning:
            vector_hits = self._prune_with_diversity(
                all_vector_hits,
                max_output=self.config.max_output_concepts,
            )
            
            # Log memory savings
            if all_vector_hits:
                pruned_count = len(all_vector_hits) - len(vector_hits)
                if pruned_count > 0:
                    logger.debug(
                        f"Pruned {pruned_count} concepts, "
                        f"saved ~{pruned_count * 0.5:.1f}KB context"
                    )
        else:
            vector_hits = all_vector_hits[:self.config.max_output_concepts]
        
        # Build examples for specific concepts
        examples = self._build_examples(seed_concepts, kg_hits)
        
        return RetrievalBundleV3(
            query=query,
            vector_hits=vector_hits,
            kg_hits=kg_hits,
            examples=examples,
            topic_similarity=topic_similarity,
        )
    
    def _semantic_retrieval(
        self,
        query: str,
        limit: int = 10,
        restrict_to: Optional[List[str]] = None,
        query_vec: Optional[np.ndarray] = None,
        learner_level: Optional[str] = None,
    ) -> List[VectorHit]:
        """Embedding-based semantic retrieval over KG concepts.

        ``restrict_to`` narrows the corpus to a candidate set (tier-2 of topic
        routing); None scans every concept.
        """
        normalized = (query or "").strip()
        if not normalized:
            return []

        concepts = self.kg.get_concepts()
        if not concepts:
            return []

        self._refresh_concept_cache(concepts)

        if query_vec is None:
            query_vec = self.embedder.embed_text(normalized)

        ranked = self._similar_concepts(query_vec, restrict_to, limit, learner_level)
        hits: List[VectorHit] = []
        for concept_id, similarity in ranked:
            meta = self._concept_cache.get(concept_id) or {}
            # The embedding was made from "title. keywords"; the prompt must get that content back, not the bare title
            title = meta.get("title", concept_id)
            if kg_context_v2() or concept_id.startswith("phrase:"):
                snippet = kg_concept_text(title, meta.get("keywords", ""), meta.get("level", ""), concept_id)
            else:
                snippet, title = title, ""   # before 2026-11-11 the prompt got the bare title
            hits.append(VectorHit(id=concept_id, score=max(0.0, min(1.0, similarity)), snippet=snippet, title=title))
        return hits

    def _similar_concepts(
        self, query_vec: np.ndarray, restrict_to: Optional[List[str]], limit: int,
        learner_level: Optional[str] = None,
    ) -> List[Tuple[str, float]]:
        """Top concepts by cosine, in one matmul.

        A Python loop of np.dot over 18,694 concepts held the event loop on every turn and alone
        spent the 80 ms vector budget: 11% of production turns lost the whole dense stage to it.
        """
        self._ensure_concept_matrix()
        matrix = self._concept_matrix
        if matrix is None or matrix.shape[1] != np.shape(query_vec)[0]:
            return []
        if restrict_to is None:
            rows = None
            sims = matrix @ query_vec
        else:
            rows = np.asarray(
                [self._concept_row[cid] for cid in dict.fromkeys(restrict_to)
                 if cid in self._concept_row and cid in self._concept_cache],
                dtype=np.intp,
            )
            if rows.size == 0:
                return []
            sims = matrix[rows] @ query_vec
        keep = np.flatnonzero(sims >= self.config.min_similarity)
        weighted = sims[keep]
        learner_ord = _CEFR_ORD.get(str(learner_level or "").upper())
        if learner_ord is not None and keep.size:
            # The threshold above stays on the raw cosine; only the order is level-aware, as in query_concepts.
            levels = self._concept_level_ord[keep if rows is None else rows[keep]]
            distance = np.minimum(np.abs(levels - learner_ord), len(CEFR_DISTANCE_BOOST) - 1)
            boost = np.where(levels == 0, 1.0, np.asarray(CEFR_DISTANCE_BOOST, dtype=np.float32)[distance])
            weighted = weighted * boost
        # Stable on ties, as the sort it replaces was.
        order = keep[np.argsort(-weighted, kind="stable")][:limit]
        return [
            (self._concept_order[int(i if rows is None else rows[i])], float(sims[i])) for i in order
        ]

    def _ensure_concept_matrix(self) -> None:
        if self._matrix_source is self._concept_embeddings:
            return
        ids = [cid for cid in self._concept_embeddings if cid in self._concept_cache]
        self._concept_order = ids
        self._concept_row = {cid: i for i, cid in enumerate(ids)}
        self._concept_matrix = (
            np.stack([self._concept_embeddings[cid] for cid in ids]).astype(np.float32) if ids else None
        )
        # 0 = no reliable label (the loader stores "B1" for an unlabelled concept), so it is never boosted or demoted.
        self._concept_level_ord = np.asarray(
            [
                _CEFR_ORD.get(str(self._concept_cache[cid].get("level") or "").upper(), 0) if level_is_reliable(cid) else 0
                for cid in ids
            ],
            dtype=np.int16,
        )
        self._matrix_source = self._concept_embeddings

    def _rank_by_centrality(
        self,
        hits: List[VectorHit],
        seed_concepts: List[str],
    ) -> List[VectorHit]:
        """
        Re-rank hits by combining semantic score with centrality.
        
        Combined score = semantic_score + (centrality_boost * centrality)
        """
        if not hits:
            return hits
        
        # Get community of seed concepts for bonus
        query_community: Optional[int] = None
        if seed_concepts and self.config.use_community_detection:
            query_community = self.analytics.get_concept_community(seed_concepts[0])
        
        # Rank with centrality
        ranked_ids = self.analytics.rank_concepts(
            candidates=[h.id for h in hits],
            boost_centrality=self.config.centrality_boost,
            boost_community_match=self.config.community_match_boost,
            query_community=query_community,
        )
        
        # Create ID -> analytics_score mapping
        analytics_scores = {cid: score for cid, score in ranked_ids}
        
        # Combine with semantic score
        reranked: List[Tuple[VectorHit, float]] = []
        for hit in hits:
            semantic = hit.score
            analytics = analytics_scores.get(hit.id, 1.0)
            combined = semantic * 0.7 + analytics * 0.3  # 70% semantic, 30% analytics
            reranked.append((hit, combined))
        
        # Sort by combined score
        reranked.sort(key=lambda x: x[1], reverse=True)
        
        # Update scores and return
        result = []
        for hit, combined in reranked:
            result.append(VectorHit(
                id=hit.id,
                score=round(combined, 4),
                snippet=hit.snippet,
                title=hit.title,
            ))
        
        return result
    
    def _prune_with_diversity(
        self,
        hits: List[VectorHit],
        max_output: int = 5,
    ) -> List[VectorHit]:
        """
        Prune hits with community diversity.
        
        Ensures we don't return too many concepts from the same community,
        providing more diverse and useful context to LLM.
        """
        if len(hits) <= max_output:
            return hits
        
        if not self.config.use_community_detection:
            return hits[:max_output]
        
        community_map = self.analytics._detect_communities()
        
        selected: List[VectorHit] = []
        communities_used: Dict[int, int] = {}  # community_id -> count
        max_per_community = max(1, max_output // 2)  # At most half from same community
        
        # First pass: prioritize diversity
        for hit in hits:
            if len(selected) >= max_output:
                break
                
            comm = community_map.get(hit.id, -1)
            comm_count = communities_used.get(comm, 0)
            
            if comm_count < max_per_community:
                selected.append(hit)
                communities_used[comm] = comm_count + 1
        
        # Second pass: fill remaining slots if needed
        for hit in hits:
            if len(selected) >= max_output:
                break
            if hit not in selected:
                selected.append(hit)
        
        return selected
    
    def _build_examples(
        self,
        seed_concepts: List[str],
        kg_hits,
    ) -> List[ExamplePair]:
        """Build example pairs for specific grammar concepts."""
        examples = []
        
        # Subject-verb agreement examples
        if "concept:grammar.subject_verb_agreement" in seed_concepts:
            examples.append(
                ExamplePair(
                    good="I go to school every day.",
                    bad="I goes to school every day.",
                    why="With 'I', use the base verb form: 'go'.",
                )
            )
        
        # Third-person -s examples
        if "concept:grammar.third_person_s" in seed_concepts:
            examples.append(
                ExamplePair(
                    good="She goes to work by bus.",
                    bad="She go to work by bus.",
                    why="With 'she/he/it', add -s to the verb: 'goes'.",
                )
            )
        
        # Past simple examples
        if "concept:grammar.past_simple" in seed_concepts:
            examples.append(
                ExamplePair(
                    good="I went to the store yesterday.",
                    bad="I go to the store yesterday.",
                    why="Use past tense with 'yesterday': 'went' (irregular past of 'go').",
                )
            )
        
        # Articles examples
        if "concept:grammar.articles_a_an" in seed_concepts:
            examples.append(
                ExamplePair(
                    good="I saw an elephant at the zoo.",
                    bad="I saw elephant at zoo.",
                    why="Use 'an' before vowel sounds and 'the' for specific nouns.",
                )
            )
        
        return examples
    
    def _refresh_concept_cache(self, concepts: Dict[str, Dict[str, str]]) -> None:
        """Refresh cached concept embeddings."""
        if concepts is self._concept_cache or concepts == self._concept_cache:
            return

        self._concept_cache = concepts
        texts = []
        ids = []
        for concept_id, meta in concepts.items():
            text = f"{meta.get('title', concept_id)}. {meta.get('keywords', '')}".strip()
            ids.append(concept_id)
            texts.append(text)

        embeddings = self.embedder.embed_texts(texts)
        self._concept_embeddings = {cid: emb for cid, emb in zip(ids, embeddings)}
        self._ensure_concept_matrix()
        self._refresh_topic_index()

    def _refresh_topic_index(self) -> None:
        """Stack the topic-node embeddings so tier-1 routing is one matmul."""
        topic_ids = [
            cid for cid in self._concept_cache
            if cid.startswith(_TOPIC_PREFIX) and cid in self._concept_embeddings
        ]
        self._topic_ids = topic_ids
        self._topic_matrix = (
            np.stack([self._concept_embeddings[cid] for cid in topic_ids])
            if topic_ids else None
        )

    def route_to_topics(
        self,
        query: str,
        query_vec: Optional[np.ndarray] = None,
    ) -> Tuple[List[str], float]:
        """Tier 1: which topics is this turn about, if any?

        Returns the topic ids to draw evidence from and the best similarity.
        An empty list means the turn is not topic-shaped and the caller should
        keep its corpus-wide behaviour — over the graph's own grammar and idiom
        questions, lexical retrieval answers ~100% of them and this path would
        only bury that under an unrelated topic's material.
        """
        if self._topic_matrix is None or not self._topic_ids:
            # Normally built by the boot-time warmup; rebuild rather than
            # silently disable routing if a request beat it here.
            self._refresh_topic_index()
        if self._topic_matrix is None or not self._topic_ids:
            return [], 0.0
        if query_vec is None:
            query_vec = self.embedder.embed_text((query or "").strip())
        sims = self._topic_matrix @ query_vec
        best = float(sims.max())
        if best < _TOPIC_ROUTE_MIN_SIM:
            return [], best
        order = np.argsort(-sims)[:_TOPIC_ROUTE_TOP_N]
        return [self._topic_ids[i] for i in order], best
    
    def get_analytics_summary(self) -> Dict:
        """Get summary of graph analytics for debugging."""
        importance = self.analytics.compute_centrality()
        communities = self.analytics.get_communities()
        
        # Top 5 most important concepts
        top_concepts = sorted(
            importance.values(),
            key=lambda x: x.combined_score,
            reverse=True,
        )[:5]
        
        return {
            "total_concepts": len(importance),
            "total_communities": len(communities),
            "top_concepts": [
                {
                    "id": c.concept_id,
                    "title": c.title,
                    "score": round(c.combined_score, 4),
                    "community": c.community_id,
                }
                for c in top_concepts
            ],
            "communities": [
                {
                    "id": c.community_id,
                    "name": c.name,
                    "size": len(c.concepts),
                    "central": c.central_concept,
                }
                for c in communities
            ],
        }
