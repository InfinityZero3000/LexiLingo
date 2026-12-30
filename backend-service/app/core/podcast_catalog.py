"""The curated English-learning podcasts, shared by the routes and the prefetch task."""

import hashlib

# ── Curated English-Learning Podcasts by CEFR Level ─────────────
CURATED_PODCASTS = [
    # A1-A2 — slow, clear speech
    {
        "id": hashlib.md5(b"https://podcasts.files.bbci.co.uk/p02pc9s1.rss").hexdigest()[:12],
        "title": "BBC Learning English Stories",
        "author": "BBC Learning English",
        "description": (
            "Classic stories retold in clear, simple English. Each episode"
            " teaches vocabulary through short dramas perfect for beginners."
        ),
        "feed_url": "https://podcasts.files.bbci.co.uk/p02pc9s1.rss",
        "artwork_url": "http://ichef.bbci.co.uk/images/ic/3000x3000/p0hxqksj.jpg",
        "episode_count": 100,
        "categories": ["education", "stories"],
        "cefr_level": "A1",
        "language": "en",
    },
    {
        "id": hashlib.md5(b"https://podcasts.files.bbci.co.uk/p02pc9tn.rss").hexdigest()[:12],
        "title": "BBC 6 Minute English",
        "author": "BBC Learning English",
        "description": (
            "Every week we ask an interesting question about the world and discuss"
            " the answer in easy English. With vocabulary explanations."
        ),
        "feed_url": "https://podcasts.files.bbci.co.uk/p02pc9tn.rss",
        "artwork_url": "http://ichef.bbci.co.uk/images/ic/3000x3000/p0hxqkd0.jpg",
        "episode_count": 500,
        "categories": ["education", "learning"],
        "cefr_level": "A2",
        "language": "en",
    },
    # B1-B2 — normal conversational speed
    # voanews.com answers 403 to the VPS's datacenter IP range whatever the
    # User-Agent, so the VOA feeds cannot be served from here.
    {
        "id": hashlib.md5(b"https://podcasts.files.bbci.co.uk/p02pc9zn.rss").hexdigest()[:12],
        "title": "The English We Speak",
        "author": "BBC Learning English",
        "description": (
            "Everyday expressions and real conversations. Every week a new phrase"
            " or word you can use right away, explained in short, clear episodes."
        ),
        "feed_url": "https://podcasts.files.bbci.co.uk/p02pc9zn.rss",
        "artwork_url": "http://ichef.bbci.co.uk/images/ic/3000x3000/p0hxql2c.jpg",
        "episode_count": 800,
        "categories": ["education", "conversation"],
        "cefr_level": "B1",
        "language": "en",
    },
    {
        "id": hashlib.md5(b"https://feeds.feedburner.com/businessenglishpod").hexdigest()[:12],
        "title": "Business English Pod",
        "author": "Business English Pod",
        "description": (
            "Professional English for the workplace — presentations, meetings,"
            " negotiations, and everyday business communication skills."
        ),
        "feed_url": "https://feeds.feedburner.com/businessenglishpod",
        "artwork_url": "https://www.businessenglishpod.com/wordpress/wp-content/uploads/Business-English-Pod-iTunes-3000.jpeg",
        "episode_count": 350,
        "categories": ["education", "business"],
        "cefr_level": "B2",
        "language": "en",
    },
    # C1-C2 — native speed, complex topics
    {
        "id": hashlib.md5(b"https://feeds.npr.org/510298/podcast.xml").hexdigest()[:12],
        "title": "TED Radio Hour",
        "author": "NPR",
        "description": (
            "Idea-driven stories inspired by TED Talks, exploring the most"
            " profound questions of our time with the world's greatest thinkers."
        ),
        "feed_url": "https://feeds.npr.org/510298/podcast.xml",
        "artwork_url": "https://media.npr.org/assets/img/2022/09/23/ted-radio-hour_tile_npr-network-01_sq-3ca507bd2dfa5c26d7db5b41c2b981b24a8789fa.jpg?s=1400&c=66&f=jpg",
        "episode_count": 300,
        "categories": ["education", "technology", "society"],
        "cefr_level": "C1",
        "language": "en",
    },
    {
        "id": hashlib.md5(b"https://feeds.npr.org/500005/podcast.xml").hexdigest()[:12],
        "title": "NPR News Now",
        "author": "NPR",
        "description": (
            "Up-to-the-minute news from NPR, delivered at native English speed"
            " by professional broadcast journalists."
        ),
        "feed_url": "https://feeds.npr.org/500005/podcast.xml",
        "artwork_url": "https://media.npr.org/assets/img/2023/01/24/npr-news-now_tile_sq-2334a5fd44563fa94cdcdb27384b0f05987c2d15.jpg?s=1400&c=66&f=jpg",
        "episode_count": 3650,
        "categories": ["news"],
        "cefr_level": "C2",
        "language": "en",
    },
]
