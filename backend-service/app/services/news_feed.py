"""English news from NewsAPI.org, with NewsData.io as the fallback, and its reading level."""

import hashlib
import logging
import re
from typing import Optional

import httpx
from fastapi import HTTPException, status

from app.core.config import settings

logger = logging.getLogger(__name__)

NEWSAPI_BASE = "https://newsapi.org/v2"
NEWSDATA_BASE = "https://newsdata.io/api/1"


def news_cache_key(category: str, page: int = 1, page_size: int = 10, query: Optional[str] = None) -> str:
    """One key per upstream request; the CEFR filter runs after the fetch, so it is not part of it."""
    key = f"news:articles:cat:{category}:p:{page}:ps:{page_size}"
    return f"{key}:q:{query}" if query else key


async def fetch_news(
    category: str = "general",
    page: int = 1,
    page_size: int = 10,
    query: Optional[str] = None,
) -> dict:
    """
    Fetch news from NewsAPI.org (primary) with NewsData.io fallback.
    
    Returns normalized article list.
    """
    # Try NewsAPI.org first
    if settings.NEWSAPI_KEY:
        try:
            return await _fetch_from_newsapi(category, page, page_size, query)
        except Exception as e:
            logger.warning(f"NewsAPI.org failed, trying fallback: {e}")
    
    # Fallback: NewsData.io
    if settings.NEWSDATA_KEY:
        try:
            return await _fetch_from_newsdata(category, page, page_size, query)
        except Exception as e:
            logger.error(f"NewsData.io also failed: {e}")
    
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="No news API keys configured or all providers failed.",
    )


async def _fetch_from_newsapi(
    category: str,
    page: int,
    page_size: int,
    query: Optional[str],
) -> dict:
    """Fetch from NewsAPI.org and normalize to common format."""
    params = {
        "apiKey": settings.NEWSAPI_KEY,
        "language": "en",
        "pageSize": page_size,
        "page": page,
    }
    
    if query:
        # Use /everything endpoint for search
        params["q"] = query
        params["sortBy"] = "relevancy"
        endpoint = f"{NEWSAPI_BASE}/everything"
    else:
        # Use /top-headlines for category browsing
        params["category"] = category
        params["country"] = "us"
        endpoint = f"{NEWSAPI_BASE}/top-headlines"
    
    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.get(endpoint, params=params)
        response.raise_for_status()
        data = response.json()
    
    if data.get("status") != "ok":
        raise Exception(f"NewsAPI error: {data.get('message', 'Unknown')}")
    
    articles = []
    for item in data.get("articles", []):
        # Skip articles with [Removed] content
        if item.get("title") == "[Removed]" or not item.get("content"):
            continue
        
        article_id = hashlib.md5(
            (item.get("url", "") + item.get("title", "")).encode()
        ).hexdigest()[:12]
        
        articles.append({
            "id": article_id,
            "title": item.get("title", ""),
            "description": item.get("description", ""),
            "content": re.sub(r'\s*\[\+\d+ chars\]$', '', item.get("content", "")),
            "url": item.get("url", ""),
            "image_url": item.get("urlToImage", ""),
            "source_name": item.get("source", {}).get("name", ""),
            "author": item.get("author", ""),
            "published_at": item.get("publishedAt", ""),
            "category": category,
            "provider": "newsapi",
        })
    
    return {
        "articles": articles,
        "total_results": data.get("totalResults", 0),
    }


async def _fetch_from_newsdata(
    category: str,
    page: int,
    page_size: int,
    query: Optional[str],
) -> dict:
    """Fetch from NewsData.io (fallback) and normalize to common format."""
    params = {
        "apikey": settings.NEWSDATA_KEY,
        "language": "en",
        "size": min(page_size, 10),  # NewsData free tier limit
    }
    
    if query:
        params["q"] = query
    if category and category != "general":
        params["category"] = category
    
    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.get(f"{NEWSDATA_BASE}/news", params=params)
        response.raise_for_status()
        data = response.json()
    
    if data.get("status") != "success":
        raise Exception(f"NewsData error: {data.get('message', 'Unknown')}")
    
    articles = []
    for item in data.get("results", []):
        article_id = hashlib.md5(
            (item.get("link", "") + item.get("title", "")).encode()
        ).hexdigest()[:12]
        
        articles.append({
            "id": article_id,
            "title": item.get("title", ""),
            "description": item.get("description", ""),
            "content": item.get("content", "") or item.get("description", ""),
            "url": item.get("link", ""),
            "image_url": item.get("image_url", ""),
            "source_name": item.get("source_id", ""),
            "author": item.get("creator", [""])[0] if item.get("creator") else "",
            "published_at": item.get("pubDate", ""),
            "category": category,
            "provider": "newsdata",
        })
    
    return {
        "articles": articles,
        "total_results": data.get("totalResults", 0),
    }


def estimate_cefr(article: dict) -> str:
    """
    Estimate CEFR level from article text using heuristics.
    
    Factors: word count, average word length, sentence complexity.
    In production, replace with AI grading via /ai/grade_text endpoint.
    """
    content = article.get("content", "") or article.get("description", "")
    if not content:
        return "B1"  # Default middle level
    
    words = content.split()
    word_count = len(words)
    
    if word_count == 0:
        return "B1"
    
    avg_word_length = sum(len(w) for w in words) / word_count
    
    # Long words + many words → harder
    # Short words + fewer words → easier
    complexity_score = (avg_word_length - 3) * 10 + (word_count / 50)
    
    if complexity_score < 10:
        return "A1"
    elif complexity_score < 20:
        return "A2"
    elif complexity_score < 35:
        return "B1"
    elif complexity_score < 50:
        return "B2"
    elif complexity_score < 70:
        return "C1"
    else:
        return "C2"


def estimate_reading_time(article: dict) -> int:
    """Estimate reading time in minutes (avg 200 wpm for ESL learners)."""
    content = article.get("content", "") or article.get("description", "")
    word_count = len(content.split()) if content else 0
    return max(1, round(word_count / 150))  # 150 wpm for ESL


def extract_highlight_words(article: dict) -> list[str]:
    """
    Extract potentially challenging vocabulary words to highlight.
    
    Simple heuristic: words longer than 7 characters that aren't common.
    In production, use AI NLP analysis.
    """
    COMMON_LONG_WORDS = {
        "something", "everything", "everyone", "someone", "position",
        "important", "different", "national", "international", "according",
        "government", "president", "countries", "continue", "following",
        "including", "community", "available", "together", "possible",
        "information", "development", "education", "technology", "experience",
        "questions", "companies", "beginning", "financial", "political",
    }
    
    content = article.get("content", "") or article.get("description", "")
    if not content:
        return []
    
    words = re.findall(r'\b[a-zA-Z]+\b', content)
    
    highlights = set()
    for word in words:
        lower = word.lower()
        if len(lower) > 7 and lower not in COMMON_LONG_WORDS:
            highlights.add(lower)
    
    return sorted(list(highlights))[:10]  # Max 10 highlighted words
