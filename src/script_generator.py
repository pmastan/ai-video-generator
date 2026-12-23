"""Automatic script generation module.

Supports two completely free local modes:
1. Optional local LLM via Ollama (when USE_OLLAMA=true and server is reachable).
2. Deterministic, rich built-in offline script generator tuned to target duration
   (30-60s for YouTube Shorts, 5-10 minutes for Long videos).
"""

from __future__ import annotations

import json
import re
from typing import List, Optional

import requests

from .config import AppConfig
from .models import ScriptSection, VideoProfile, VideoRequest, VideoScript


STOPWORDS = {
    "the", "and", "for", "that", "this", "with", "from", "your", "into", "about",
    "what", "when", "where", "which", "while", "how", "why", "who", "are", "was",
    "were", "been", "being", "have", "has", "had", "does", "did", "will", "would",
    "should", "could", "can", "may", "might", "must", "shall", "not", "but", "you",
    "our", "their", "its", "they", "them", "these", "those", "very", "just", "more",
    "most", "some", "many", "much", "such", "than", "then", "also", "only", "over",
    "under", "every", "each", "both", "few", "all", "any", "make", "makes", "made",
    "actually", "really", "simply", "things", "ways", "tips", "facts", "video",
}


def extract_keywords(topic: str, extra: Optional[List[str]] = None, limit: int = 8) -> List[str]:
    """Derive Pexels-friendly visual search queries from a topic string."""
    queries: List[str] = []
    if extra:
        for item in extra:
            cleaned = item.strip()
            if cleaned and cleaned.lower() not in {q.lower() for q in queries}:
                queries.append(cleaned)

    cleaned_topic = re.sub(r"[^a-zA-Z0-9\s]", " ", topic).lower()
    tokens = [t for t in cleaned_topic.split() if len(t) > 2 and t not in STOPWORDS]

    if tokens:
        phrase = " ".join(tokens[:3])
        if phrase not in {q.lower() for q in queries}:
            queries.append(phrase)
        for i in range(len(tokens) - 1):
            pair = f"{tokens[i]} {tokens[i + 1]}"
            if pair not in {q.lower() for q in queries}:
                queries.append(pair)
        for token in tokens:
            if token not in {q.lower() for q in queries}:
                queries.append(token)

    if not queries:
        queries.append("nature landscape")

    return queries[:limit]


def _default_title(request: VideoRequest) -> str:
    if request.title and request.title.strip():
        return request.title.strip()
    topic = request.topic.strip().rstrip(".")
    if request.mode == "short":
        return f"{topic} (Explained Fast)"
    return f"{topic}: Complete Guide & Deep Dive"


def _default_description(request: VideoRequest, title: str, cfg: AppConfig) -> str:
    if request.description and request.description.strip():
        base = request.description.strip()
    elif request.mode == "short":
        base = f"A quick breakdown of {request.topic.strip()} in under a minute."
    else:
        base = (
            f"An in-depth look at {request.topic.strip()}, covering the key concepts, "
            f"real-world examples, common myths, and practical takeaways."
        )
    hashtags = cfg.default_hashtags_short if request.mode == "short" else cfg.default_hashtags_long
    hashtag_line = " ".join(hashtags)
    return f"{title}\n\n{base}\n\n{hashtag_line}{cfg.default_description_footer}".strip()


def _default_tags(request: VideoRequest, keywords: List[str]) -> List[str]:
    tags: List[str] = []
    for item in list(request.tags) + keywords + (["shorts"] if request.mode == "short" else ["documentary", "guide"]):
        cleaned = item.strip().lower()
        if cleaned and cleaned not in tags:
            tags.append(cleaned)
    return tags[:15]


def _try_ollama(request: VideoRequest, profile: VideoProfile, target_words: int, cfg: AppConfig) -> Optional[VideoScript]:
    """Attempt to generate a structured script using a local Ollama model."""
    if not cfg.use_ollama:
        return None

    system_prompt = (
        "You are a professional YouTube scriptwriter. Respond ONLY with valid JSON matching this schema:\n"
        '{"title": "...", "description": "...", "tags": ["..."], '
        '"sections": [{"heading": "...", "narration": "...", "visual_queries": ["2-3 word stock video query"]}]}\n'
        "Do not include markdown fences, stage directions, emojis, or bracketed cues inside narration."
    )
    user_prompt = (
        f"Write a {request.mode} YouTube video script about: {request.topic}\n"
        f"Target total narration length: approximately {target_words} spoken words.\n"
        f"Format: {profile.width}x{profile.height} ({profile.orientation}).\n"
        f"Tone: {cfg.script_tone}.\n"
        f"Include {'3 to 4' if request.mode == 'short' else '7 to 9'} clear sections.\n"
        f"Preferred visual keywords: {', '.join(request.keywords) if request.keywords else 'derive from topic'}."
    )

    try:
        response = requests.post(
            f"{cfg.ollama_host}/api/generate",
            json={
                "model": cfg.ollama_model,
                "prompt": f"{system_prompt}\n\n{user_prompt}",
                "format": "json",
                "stream": False,
            },
            timeout=90,
        )
        response.raise_for_status()
        payload = response.json()
        raw_text = payload.get("response", "").strip()
        parsed = json.loads(raw_text)
    except Exception:
        return None

    sections_raw = parsed.get("sections", [])
    if not sections_raw:
        return None

    fallback_queries = extract_keywords(request.topic, request.keywords)
    sections: List[ScriptSection] = []
    for idx, item in enumerate(sections_raw):
        narration = str(item.get("narration", "")).strip()
        if not narration:
            continue
        queries = [str(q).strip() for q in item.get("visual_queries", []) if str(q).strip()]
        if not queries:
            queries = [fallback_queries[idx % len(fallback_queries)]]
        sections.append(
            ScriptSection(
                heading=str(item.get("heading", f"Part {idx + 1}")).strip(),
                narration=narration,
                visual_queries=queries,
            )
        )

    if not sections:
        return None

    title = request.title.strip() if request.title else str(parsed.get("title") or _default_title(request)).strip()
    description = (
        request.description.strip()
        if request.description
        else str(parsed.get("description") or _default_description(request, title, cfg)).strip()
    )
    tags = _default_tags(request, [str(t) for t in parsed.get("tags", [])] + fallback_queries)
    return VideoScript(
        topic=request.topic,
        mode=request.mode,
        title=title,
        description=description,
        sections=sections,
        tags=tags,
        source=f"ollama:{cfg.ollama_model}",
    )


def _pad_to_word_budget(sections: List[ScriptSection], target_words: int, topic: str) -> List[ScriptSection]:
    """Ensure built-in scripts stay close to the target narration duration."""
    current_words = sum(len(s.narration.split()) for s in sections)
    if current_words >= int(target_words * 0.9):
        return sections

    expansion_sentences = [
        f"When you look closely at {topic}, consistency beats intensity every single time.",
        "Start by testing one small change for a full week and measure how your results shift.",
        "Most beginners try to solve everything at once, yet steady progress comes from simple repeatable steps.",
        "Notice which patterns repeatedly deliver the biggest impact, and remove the friction around them.",
        "Even a ten-minute daily investment compounds rapidly over a few months of focused effort.",
        "Compare your approach today with where you were thirty days ago so momentum stays visible.",
        "Keep your tools organized and your next action obvious before you even begin the session.",
        "Share your findings with someone learning alongside you, because teaching locks in understanding faster.",
    ]

    # Add sentences evenly to middle body sections (skip hook and closing CTA).
    candidate_indices = list(range(1, max(2, len(sections) - 1)))
    cursor = 0
    while current_words < target_words and candidate_indices:
        sec_idx = candidate_indices[cursor % len(candidate_indices)]
        sentence = expansion_sentences[cursor % len(expansion_sentences)]
        sections[sec_idx].narration = f"{sections[sec_idx].narration} {sentence}".strip()
        current_words += len(sentence.split())
        cursor += 1
        if cursor > 60:
            break
    return sections


def _trim_to_word_budget(sections: List[ScriptSection], max_words: int) -> List[ScriptSection]:
    """Gently trim trailing sentences if a short script exceeds the target length."""
    current_words = sum(len(s.narration.split()) for s in sections)
    if current_words <= max_words:
        return sections

    for sec in reversed(sections[:-1]):
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", sec.narration) if s.strip()]
        while len(sentences) > 1 and current_words > max_words:
            removed = sentences.pop()
            current_words -= len(removed.split())
        sec.narration = " ".join(sentences)
        if current_words <= max_words:
            break
    return sections


def _generate_short_builtin(
    request: VideoRequest,
    keywords: List[str],
    target_words: int,
    cfg: AppConfig,
) -> List[ScriptSection]:
    topic = request.topic.strip().rstrip(".")
    def q(idx: int) -> List[str]:
        return [keywords[idx % len(keywords)], keywords[(idx + 1) % len(keywords)]]

    sections = [
        ScriptSection(
            heading="Hook",
            narration=(
                f"Most people overlook the real reason {topic} matters so much. "
                f"Here is the quick breakdown in under a minute."
            ),
            visual_queries=q(0),
        ),
        ScriptSection(
            heading="Core Idea",
            narration=(
                f"First, understand the foundation behind {topic}. "
                f"When you strip away the noise, everything comes down to clear focus and repeatable action. "
                f"Even small adjustments create noticeable momentum faster than you expect."
            ),
            visual_queries=q(1),
        ),
        ScriptSection(
            heading="Practical Takeaway",
            narration=(
                f"Next, turn that insight into one simple step you can try today. "
                f"Keep it measurable, stay consistent for seven days, and track what improves. "
                f"That feedback loop is what turns a good idea into lasting results."
            ),
            visual_queries=q(2),
        ),
        ScriptSection(
            heading="Call to Action",
            narration=f"Now you know how to approach {topic} smarter. {cfg.short_cta}",
            visual_queries=q(3),
        ),
    ]
    sections = _pad_to_word_budget(sections, target_words, topic)
    sections = _trim_to_word_budget(sections, int(target_words * 1.15))
    return sections


def _generate_long_builtin(
    request: VideoRequest,
    keywords: List[str],
    target_words: int,
    cfg: AppConfig,
) -> List[ScriptSection]:
    topic = request.topic.strip().rstrip(".")
    kw = keywords

    def q(idx: int) -> List[str]:
        return [kw[idx % len(kw)], kw[(idx + 1) % len(kw)]]

    sections = [
        ScriptSection(
            heading="Introduction",
            narration=(
                f"Welcome back. Today we are taking a complete look at {topic}. "
                f"Whether you are encountering this subject for the first time or trying to deepen what you already know, "
                f"this guide breaks down the essentials into clear, practical chapters. "
                f"By the end of this video, you will understand how the core pieces fit together, why common mistakes happen, "
                f"and exactly what to focus on first."
            ),
            visual_queries=q(0),
        ),
        ScriptSection(
            heading="Why It Matters Right Now",
            narration=(
                f"To appreciate {topic}, it helps to step back and look at the bigger picture. "
                f"Most advice online jumps straight to surface-level tips without explaining the underlying cause. "
                f"When you understand why something works, you can adapt it to new situations instead of relying on guesswork. "
                f"That single shift separates short-term experiments from reliable long-term results. "
                f"Across industries and everyday routines alike, the same principle keeps showing up: "
                f"clarity about fundamentals saves time, reduces stress, and compounds quietly in the background."
            ),
            visual_queries=q(1),
        ),
        ScriptSection(
            heading="The Core Framework",
            narration=(
                f"Let us break {topic} into three foundational pillars. "
                f"The first pillar is awareness: observing what is actually happening before trying to optimize it. "
                f"Write down what works, what drains energy, and where delays repeatedly show up. "
                f"The second pillar is structure: building a simple system so the right choice requires less willpower. "
                f"The third pillar is feedback: reviewing outcomes on a regular schedule so you can refine your approach. "
                f"When all three pillars work together, progress stops feeling accidental and starts becoming predictable."
            ),
            visual_queries=q(2),
        ),
        ScriptSection(
            heading="Common Mistakes to Avoid",
            narration=(
                f"Now let us talk about the traps that trip up most people exploring {topic}. "
                f"Mistake number one is trying to overhaul everything on day one. Dramatic changes look exciting at first, "
                f"but they rarely survive a busy week. "
                f"Mistake number two is measuring too many things at once instead of tracking one or two meaningful signals. "
                f"Mistake number three is quitting during the quiet middle phase, right before compounding results become obvious. "
                f"Avoiding these three mistakes immediately puts you ahead of the curve."
            ),
            visual_queries=q(3),
        ),
        ScriptSection(
            heading="Real-World Application",
            narration=(
                f"So how does {topic} look in practice? Imagine applying the framework for just thirty days. "
                f"During week one, keep the bar intentionally low so you establish the habit and gather baseline observations. "
                f"During week two, identify the single biggest bottleneck and remove one layer of friction around it. "
                f"During week three, refine your rhythm based on real evidence rather than assumptions. "
                f"By week four, the process feels natural, and you have concrete results showing what deserves even more focus."
            ),
            visual_queries=q(4),
        ),
        ScriptSection(
            heading="Key Strategies for Consistency",
            narration=(
                f"Long-term success with {topic} depends less on rare bursts of motivation and more on smart environment design. "
                f"Pair new actions with routines you already do every day, such as morning coffee or wrapping up your desk. "
                f"Keep checkpoints short and specific so it is easy to start even on low-energy days. "
                f"Protect a dedicated block on your calendar before distractions claim it. "
                f"Whenever you slip, reset on the very next session without waiting for Monday or a new month."
            ),
            visual_queries=q(5),
        ),
        ScriptSection(
            heading="Quick Recap and Next Steps",
            narration=(
                f"Let us quickly recap everything we covered about {topic}. "
                f"Start with the fundamentals rather than chasing shortcuts. "
                f"Use the three-pillar framework of awareness, structure, and feedback. "
                f"Avoid overloading yourself on day one, keep your metrics simple, and stay patient through the middle phase. "
                f"Pick one small action from this video and put it into practice within the next twenty-four hours."
            ),
            visual_queries=q(6),
        ),
        ScriptSection(
            heading="Closing",
            narration=f"Thank you for watching this deep dive on {topic}. {cfg.long_cta}",
            visual_queries=q(7),
        ),
    ]
    sections = _pad_to_word_budget(sections, target_words, topic)
    return sections


def generate_script(request: VideoRequest, cfg: AppConfig) -> VideoScript:
    """Generate a script aligned to the requested format and target duration."""
    profile = cfg.profiles[request.mode]
    target_duration = request.duration_seconds or profile.default_duration
    target_duration = max(profile.min_duration, min(profile.max_duration, int(target_duration)))
    target_words = max(60, int((target_duration / 60.0) * profile.words_per_minute))

    keywords = extract_keywords(request.topic, request.keywords, limit=10)

    if cfg.script_provider in {"auto", "ollama"}:
        ollama_script = _try_ollama(request, profile, target_words, cfg)
        if ollama_script is not None:
            return ollama_script

    title = _default_title(request)
    description = _default_description(request, title, cfg)
    tags = _default_tags(request, keywords)

    if request.mode == "short":
        sections = _generate_short_builtin(request, keywords, target_words, cfg)
    else:
        sections = _generate_long_builtin(request, keywords, target_words, cfg)

    return VideoScript(
        topic=request.topic,
        mode=request.mode,
        title=title,
        description=description,
        sections=sections,
        tags=tags,
        source="builtin",
    )
