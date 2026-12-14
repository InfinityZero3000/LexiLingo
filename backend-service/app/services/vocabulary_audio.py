"""Dictionary API adapter. Only store attributable HTTPS links, never arbitrary media."""

from __future__ import annotations

import html
import json
import re
from urllib.parse import quote

import httpx
from sqlalchemy import select

from app.models.vocabulary import PartOfSpeech, VocabularyItem

BASE = "https://api.dictionaryapi.dev/api/v2/entries/en/"
AUDIO = re.compile(
    r"https://api\.dictionaryapi\.dev/media/pronunciations/en/[A-Za-z0-9_'%.-]+\.mp3"
)
TERM = re.compile(r"[a-z]+(?:[' -][a-z]+)*")


def parse_entry(word: str, payload: object, pos: str = "") -> dict:
    """Match the headword and sense before using pronunciation or a definition."""
    for entry in payload if isinstance(payload, list) else ():
        if not isinstance(entry, dict) or entry.get("word", "").casefold() != word:
            continue
        result = {}
        for meaning in entry.get("meanings") or []:
            part = meaning.get("partOfSpeech")
            if part not in {p.value for p in PartOfSpeech} or (pos and pos != part):
                continue
            definition = next(
                (
                    d.get("definition")
                    for d in meaning.get("definitions", [])
                    if isinstance(d.get("definition"), str) and d["definition"].strip()
                ),
                None,
            )
            if definition and len(definition) <= 1000:
                result.update(
                    definition=definition.strip(),
                    pos=part,
                    dictionary_source=BASE + quote(word, safe=""),
                    dictionary_license=(entry.get("license") or {}).get("url", ""),
                )
                break
        if pos and not result:
            continue
        for phonetic in entry.get("phonetics") or []:
            ipa = phonetic.get("text")
            if isinstance(ipa, str) and 0 < len(ipa) <= 100:
                result.setdefault("pronunciation", ipa)
            url = phonetic.get("audio") or ""
            source = phonetic.get("sourceUrl") or ""
            license_info = phonetic.get("license") or {}
            license_url = license_info.get("url") or ""
            if (
                len(url) <= 500
                and AUDIO.fullmatch(url)
                and source.startswith("https://commons.wikimedia.org/")
                and license_url.startswith("https://creativecommons.org/")
                and isinstance(license_info.get("name"), str)
                and 0 < len(license_info["name"]) <= 80
                and max(len(source), len(license_url)) <= 500
            ):
                result.update(
                    audio_url=url,
                    audio_credit=dict(
                        source=source, license=license_info["name"], license_url=license_url
                    ),
                )
                if isinstance(ipa, str) and 0 < len(ipa) <= 100:
                    result["pronunciation"] = ipa
                if "-us." in url:
                    break
        if result:
            return result
    return {}


async def prefer_commons(client, data):
    """Resolve the Commons file and author without following third-party URLs."""
    credit = data.get("audio_credit", {})
    match = re.fullmatch(
        r"https://commons[.]wikimedia[.]org/w/index[.]php[?]curid=([0-9]+)",
        credit.get("source", ""),
    )
    if not match:
        return data
    page = match[1]
    url = (
        "https://commons.wikimedia.org/w/api.php?action=query&pageids="
        + page
        + "&prop=imageinfo&iiprop=url%7Cextmetadata&format=json"
    )
    try:
        async with client.stream(
            "GET",
            url,
            timeout=8,
            follow_redirects=False,
            headers={"User-Agent": "LexiLingo/1.0 (https://github.com/InfinityZero3000/LexiLingo)"},
        ) as resp:
            resp.raise_for_status()
            body = bytearray()
            async for chunk in resp.aiter_bytes():
                body.extend(chunk)
                if len(body) > 256000:
                    return data
        info = json.loads(body)["query"]["pages"][page]["imageinfo"][0]
        file = re.fullmatch(
            r"https://upload[.]wikimedia[.]org/wikipedia/commons/([0-9a-f]/[0-9a-f]{2})/([A-Za-z0-9_.-]+[.]ogg)",
            info["url"].split("?")[0],
        )
        metadata = info["extmetadata"]
        artist = html.unescape(re.sub("<[^>]*>", "", metadata["Artist"]["value"])).strip()
        if file and 0 < len(artist) <= 180 and len(file[2]) <= 180:
            mp3 = f"https://upload.wikimedia.org/wikipedia/commons/transcoded/{file[1]}/{file[2]}/{file[2]}.mp3"
            return {**data, "audio_url": mp3, "audio_credit": {**credit, "artist": artist}}
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError, IndexError):
        pass
    return data


async def lookup(client: httpx.AsyncClient, word: str, pos: str = "") -> dict:
    if len(word) > 80 or not TERM.fullmatch(word):
        return {}
    async with client.stream(
        "GET", BASE + quote(word, safe=""), timeout=8, follow_redirects=False
    ) as response:
        if response.status_code == 404:
            return {}
        response.raise_for_status()
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body.extend(chunk)
            if len(body) > 512_000:
                return {}
        try:
            return await prefer_commons(client, parse_entry(word, json.loads(body), pos))
        except (ValueError, TypeError, KeyError, AttributeError):
            return {}


def fill_media(item: VocabularyItem, data: dict) -> None:
    if not item.pronunciation and data.get("pronunciation"):
        item.pronunciation = data["pronunciation"]
    if not item.audio_url and data.get("audio_url"):
        item.audio_url = data["audio_url"]
        item.translation = {**(item.translation or {}), "audio_credit": data["audio_credit"]}


async def save_media(db, item_id, word: str, pos: str, data: dict) -> bool:
    item = await db.scalar(
        select(VocabularyItem)
        .where(
            VocabularyItem.id == item_id,
            VocabularyItem.word == word,
            VocabularyItem.part_of_speech == PartOfSpeech(pos),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if item is None:
        return False
    fill_media(item, data)
    changed = db.is_modified(item)
    await db.commit()
    return changed
