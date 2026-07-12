"""Módulo de sentimiento de mercado: noticias, redes sociales, Fear & Greed."""

import httpx
import json
from datetime import datetime, timedelta
from config_loader import CONN
from data.market_news import _parse_rss

_TIMEOUT = 10
_HEADERS = {"User-Agent": "Mozilla/5.0 (FinancIA/1.0)"}

_COIN_KEYWORDS = {
    "BTC": ["bitcoin", "btc"], "ETH": ["ethereum", "eth"], "SOL": ["solana", "sol"],
    "BNB": ["bnb", "binance coin"], "XRP": ["xrp", "ripple"], "ADA": ["cardano", "ada"],
}

_CRYPTO_RSS_FEEDS = [
    ("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/"),
    ("CoinTelegraph", "https://cointelegraph.com/rss"),
]


def get_fear_greed() -> dict:
    """Alternative.me Fear & Greed Index — gratis, sin API key."""
    try:
        r = httpx.get("https://api.alternative.me/fng/?limit=7", timeout=_TIMEOUT)
        data = r.json()["data"]
        current = data[0]
        history = [{"date": d["timestamp"], "value": int(d["value"]), "label": d["value_classification"]} for d in data]
        return {
            "value": int(current["value"]),
            "label": current["value_classification"],
            "history_7d": history,
            "interpretation": _interpret_fg(int(current["value"])),
        }
    except Exception as e:
        return {"error": str(e)}


def _interpret_fg(value: int) -> str:
    if value <= 25:   return "Miedo extremo — posible oportunidad de compra contraria"
    if value <= 45:   return "Miedo — mercado pesimista, cautela"
    if value <= 55:   return "Neutro — sin señal clara"
    if value <= 75:   return "Codicia — mercado optimista, considerar toma de ganancias"
    return "Codicia extrema — riesgo alto de corrección"


def get_crypto_news(symbol: str = "bitcoin", limit: int = 20) -> list[dict]:
    """CryptoPanic API pública — noticias en tiempo real sin API key."""
    coin_map = {
        "BTC": "BTC", "ETH": "ETH", "SOL": "SOL",
        "BNB": "BNB", "XRP": "XRP", "ADA": "ADA",
    }
    base = symbol.split("/")[0].upper() if "/" in symbol else symbol.upper()
    currency = coin_map.get(base, base)

    try:
        url = f"https://cryptopanic.com/api/free/v1/posts/?auth_token=free&currencies={currency}&kind=news&public=true"
        r = httpx.get(url, timeout=_TIMEOUT)
        results = r.json().get("results", [])[:limit]
        news = []
        for item in results:
            news.append({
                "title": item.get("title", ""),
                "url": item.get("url", ""),
                "source": item.get("source", {}).get("title", ""),
                "published": item.get("published_at", ""),
                "votes": {
                    "positive": item.get("votes", {}).get("positive", 0),
                    "negative": item.get("votes", {}).get("negative", 0),
                    "important": item.get("votes", {}).get("important", 0),
                },
            })
        return news
    except Exception as e:
        return [{"error": str(e)}]


def get_crypto_news_multi(symbol: str = "bitcoin", limit: int = 20) -> list[dict]:
    """Noticias crypto combinando CryptoPanic + CoinDesk RSS + CoinTelegraph RSS, sin API key."""
    base = symbol.split("/")[0].upper() if "/" in symbol else symbol.upper()
    keywords = _COIN_KEYWORDS.get(base, [base.lower()])

    combined = []
    try:
        combined.extend(get_crypto_news(symbol, limit))
    except Exception as e:
        combined.append({"error": str(e), "source": "CryptoPanic"})

    for feed_name, feed_url in _CRYPTO_RSS_FEEDS:
        try:
            r = httpx.get(feed_url, headers=_HEADERS, timeout=_TIMEOUT, follow_redirects=True)
            for item in _parse_rss(r.text, limit=50):
                title_lower = item["title"].lower()
                if any(kw in title_lower for kw in keywords):
                    item["source"] = item.get("source") or feed_name
                    combined.append(item)
        except Exception as e:
            combined.append({"error": str(e), "source": feed_name})

    seen_titles = set()
    deduped = []
    for item in combined:
        if "error" in item:
            continue
        key = item.get("title", "").strip().lower()
        if key and key not in seen_titles:
            seen_titles.add(key)
            deduped.append(item)

    def _sort_key(item: dict) -> datetime:
        try:
            return datetime.fromisoformat(item.get("published", "").replace("Z", "+00:00"))
        except Exception:
            return datetime.min

    deduped.sort(key=_sort_key, reverse=True)
    return deduped[:limit] if deduped else combined[:limit]


def get_coingecko_sentiment(coin_id: str = "bitcoin") -> dict:
    """CoinGecko datos de sentimiento comunidad — gratis."""
    coin_id_map = {
        "BTC": "bitcoin", "ETH": "ethereum", "SOL": "solana",
        "BNB": "binancecoin", "XRP": "ripple", "ADA": "cardano",
    }
    base = coin_id.split("/")[0].upper() if "/" in coin_id else coin_id.upper()
    cg_id = coin_id_map.get(base, base.lower())

    try:
        url = f"https://api.coingecko.com/api/v3/coins/{cg_id}?localization=false&tickers=false&market_data=true&community_data=true&developer_data=false"
        r = httpx.get(url, timeout=_TIMEOUT)
        d = r.json()
        market = d.get("market_data", {})
        community = d.get("community_data", {})
        sentiment_up = d.get("sentiment_votes_up_percentage", 0) or 0
        sentiment_down = d.get("sentiment_votes_down_percentage", 0) or 0
        return {
            "name": d.get("name"),
            "symbol": d.get("symbol", "").upper(),
            "sentiment_up_pct": round(sentiment_up, 1),
            "sentiment_down_pct": round(sentiment_down, 1),
            "market_cap_rank": d.get("market_cap_rank"),
            "price_change_7d": round(market.get("price_change_percentage_7d", 0) or 0, 2),
            "price_change_30d": round(market.get("price_change_percentage_30d", 0) or 0, 2),
            "ath_change_pct": round(market.get("ath_change_percentage", {}).get("usd", 0) or 0, 2),
            "twitter_followers": community.get("twitter_followers", 0),
            "reddit_subscribers": community.get("reddit_subscribers", 0),
            "reddit_active_48h": community.get("reddit_accounts_active_48h", 0),
        }
    except Exception as e:
        return {"error": str(e)}


def get_reddit_sentiment(symbol: str = "bitcoin") -> dict:
    """Reddit API pública — posts recientes de subreddits crypto."""
    sub_map = {
        "BTC": "Bitcoin", "ETH": "ethereum", "SOL": "solana",
        "BNB": "BNBChain", "XRP": "XRP", "ADA": "cardano",
    }
    base = symbol.split("/")[0].upper() if "/" in symbol else symbol.upper()
    subreddit = sub_map.get(base, "CryptoCurrency")

    try:
        headers = {"User-Agent": "FinancialAgent/1.0"}
        url = f"https://www.reddit.com/r/{subreddit}/hot.json?limit=25"
        r = httpx.get(url, headers=headers, timeout=_TIMEOUT)
        posts = r.json()["data"]["children"]

        titles = []
        scores = []
        for p in posts:
            d = p["data"]
            titles.append(d.get("title", ""))
            scores.append(d.get("score", 0))

        avg_score = sum(scores) / len(scores) if scores else 0
        return {
            "subreddit": subreddit,
            "posts_analyzed": len(titles),
            "avg_upvotes": round(avg_score, 0),
            "top_posts": titles[:8],
            "total_upvotes": sum(scores),
        }
    except Exception as e:
        return {"error": str(e), "subreddit": subreddit}


def get_global_market() -> dict:
    """CoinGecko métricas globales del mercado crypto."""
    try:
        r = httpx.get("https://api.coingecko.com/api/v3/global", timeout=_TIMEOUT)
        d = r.json()["data"]
        return {
            "total_market_cap_usd": d["total_market_cap"].get("usd", 0),
            "total_volume_24h": d["total_volume"].get("usd", 0),
            "btc_dominance": round(d["market_cap_percentage"].get("btc", 0), 2),
            "eth_dominance": round(d["market_cap_percentage"].get("eth", 0), 2),
            "market_cap_change_24h": round(d.get("market_cap_change_percentage_24h_usd", 0), 2),
            "active_cryptos": d.get("active_cryptocurrencies", 0),
        }
    except Exception as e:
        return {"error": str(e)}


def get_trending_coins() -> list[dict]:
    """CoinGecko monedas en tendencia ahora mismo."""
    try:
        r = httpx.get("https://api.coingecko.com/api/v3/search/trending", timeout=_TIMEOUT)
        coins = r.json().get("coins", [])
        return [
            {
                "name": c["item"]["name"],
                "symbol": c["item"]["symbol"],
                "market_cap_rank": c["item"].get("market_cap_rank"),
                "score": c["item"].get("score"),
            }
            for c in coins[:7]
        ]
    except Exception as e:
        return [{"error": str(e)}]
