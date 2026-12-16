"""Topic ideas and post metadata (title, description, hashtags) for reels.

Topics are evergreen, factual subjects, never invented "trends". Ollama proposes candidates when it is available;
otherwise a small curated offline list is used. Every topic used is recorded so it is not repeated. Generated
scripts can still contain mistakes, so publishing stays behind manual approval by default (the review step).
"""

from __future__ import annotations

import re
import time
import unicodedata
import uuid

from .config import Settings
from .db import session
from .providers import ProviderError

CATEGORIES = {
    "cambodian_history": ("Cambodian history", "ប្រវត្តិសាស្ត្រកម្ពុជា"),
    "world_history": ("World history", "ប្រវត្តិសាស្ត្រពិភពលោក"),
    "education": ("Education", "ការអប់រំ"),
    "facts": ("Interesting facts", "ការពិតគួរឲ្យចាប់អារម្មណ៍"),
    "technology": ("Technology", "បច្ចេកវិទ្យា"),
    "travel": ("Travel", "ទេសចរណ៍"),
    "motivation": ("Motivation", "ការលើកទឹកចិត្ត"),
    "nature": ("Nature", "ធម្មជាតិ"),
    "science": ("Science", "វិទ្យាសាស្ត្រ"),
    "storytelling": ("Storytelling", "ការនិទានរឿង"),
    "original_story": ("Original short story", "រឿងខ្លីនិពន្ធថ្មី"),
    "custom": ("Custom", "ផ្ទាល់ខ្លួន"),
}

# Offline fallback: well-documented, evergreen subjects (no dates or statistics that could go stale).
OFFLINE = {
    "original_story": {"en": ["A fisherman finds a letter in a bottle", "The last lamp in the village", "A girl who repairs broken umbrellas"],
                       "km": ["អ្នកនេសាទរកឃើញសំបុត្រក្នុងដប", "ចង្កៀងចុងក្រោយក្នុងភូមិ", "ក្មេងស្រីជួសជុលឆ័ត្រ"]},
    "cambodian_history": {
        "en": ["How Angkor Wat was built", "Who was King Jayavarman VII", "The Bayon temple and its stone faces",
               "Funan: the early kingdom of the Mekong delta", "Why Angkor Thom had a moat and walls",
               "The barays: Angkor's giant water reservoirs", "Banteay Srei, the citadel of women",
               "Preah Vihear temple on the Dangrek cliffs", "The Khmer script and its origins", "Sambor Prei Kuk, the pre-Angkor capital"],
        "km": ["របៀបសាងសង់ប្រាសាទអង្គរវត្ត", "ព្រះបាទជ័យវរ្ម័នទី៧ ជានរណា", "ប្រាសាទបាយ័ន និងព្រះភក្ត្រថ្ម",
               "នគរហ្វូណន នៅតំបន់ដីសណ្តទន្លេមេគង្គ", "ហេតុអ្វីអង្គរធំមានគូទឹក និងកំពែង", "បារាយណ៍ អាងទឹកយក្សនៃសម័យអង្គរ",
               "ប្រាសាទបន្ទាយស្រី", "ប្រាសាទព្រះវិហារលើជួរភ្នំដងរែក", "ប្រភពនៃអក្សរខ្មែរ", "សំបូរព្រៃគុក រាជធានីមុនសម័យអង្គរ"],
    },
    "world_history": {
        "en": ["How the Great Pyramid of Giza was built", "The Silk Road and what travelled on it", "Why the Roman Empire split in two",
               "The invention of the printing press", "The voyage of Magellan's fleet"],
        "km": ["របៀបសាងសង់ពីរ៉ាមីតហ្គីហ្សា", "ផ្លូវសូត្រ និងទំនិញដែលធ្វើដំណើរលើវា", "ហេតុអ្វីចក្រភពរ៉ូមបែកជាពីរ",
               "ការបង្កើតម៉ាស៊ីនបោះពុម្ព", "ដំណើររបស់កងនាវាម៉ាហ្សែឡង់"],
    },
    "education": {"en": ["The Feynman technique for learning anything", "How spaced repetition helps memory", "How to take better notes"],
                  "km": ["បច្ចេកទេស Feynman សម្រាប់រៀនអ្វីៗ", "ការរំលឹកឡើងវិញតាមចន្លោះពេល ជួយការចងចាំយ៉ាងដូចម្តេច", "របៀបកត់ត្រាឲ្យកាន់តែល្អ"]},
    "facts": {"en": ["Why the sky is blue", "How bees make honey", "Why octopuses have three hearts"],
              "km": ["ហេតុអ្វីមេឃមានពណ៌ខៀវ", "របៀបដែលឃ្មុំធ្វើទឹកឃ្មុំ", "ហេតុអ្វីមឹកយក្សមានបេះដូងបី"]},
    "technology": {"en": ["How the internet sends data in packets", "What a CPU actually does", "How GPS finds your location"],
                   "km": ["អ៊ីនធឺណិតបញ្ជូនទិន្នន័យជាកញ្ចប់យ៉ាងដូចម្តេច", "CPU ធ្វើការងារអ្វីពិតប្រាកដ", "GPS រកទីតាំងរបស់អ្នកយ៉ាងដូចម្តេច"]},
    "travel": {"en": ["A day around the Tonle Sap lake", "Kep and its crab market", "The Cardamom Mountains"],
               "km": ["មួយថ្ងៃជុំវិញបឹងទន្លេសាប", "កែប និងផ្សារក្តាម", "ជួរភ្នំក្រវាញ"]},
    "motivation": {"en": ["Small habits that compound over time", "Why consistency beats motivation", "Learning from failure"],
                   "km": ["ទម្លាប់តូចៗដែលកើនឡើងតាមពេលវេលា", "ហេតុអ្វីភាពជាប់លាប់សំខាន់ជាងការលើកទឹកចិត្ត", "រៀនពីការបរាជ័យ"]},
    "nature": {"en": ["The Mekong giant catfish", "Why the Tonle Sap river reverses its flow", "How mangrove forests protect coasts"],
               "km": ["ត្រីរាជ ទន្លេមេគង្គ", "ហេតុអ្វីទន្លេសាបហូរបញ្ច្រាស", "ព្រៃកោងកាងការពារឆ្នេរយ៉ាងដូចម្តេច"]},
    "science": {"en": ["How vaccines train the immune system", "What causes the seasons", "How photosynthesis works"],
                "km": ["វ៉ាក់សាំងបង្វឹកប្រព័ន្ធភាពស៊ាំយ៉ាងដូចម្តេច", "អ្វីបណ្តាលឲ្យមានរដូវ", "រស្មីសំយោគដំណើរការយ៉ាងដូចម្តេច"]},
    "storytelling": {"en": ["The legend of Preah Thong and Neang Neak", "The story of Mount Neang Kangrei"],
                     "km": ["រឿងព្រះថោង នាងនាគ", "រឿងភ្នំនាងកង្រី"]},
}


def norm(text: str) -> str:
    t = unicodedata.normalize("NFC", text).lower()
    t = re.sub(r"[^\wក-៿]+", " ", t)
    return " ".join(t.split())


def used(settings: Settings, limit: int = 500) -> set[str]:
    with session(settings) as c:
        return {r["norm"] for r in c.execute("SELECT norm FROM content_topics ORDER BY created_at DESC LIMIT ?", (limit,))}


def record(settings: Settings, topic: str, *, category: str, lang: str, source: str, job_id: str | None = None) -> None:
    with session(settings) as c:
        c.execute("INSERT INTO content_topics (id, category, lang, topic, norm, source, job_id, created_at) VALUES (?,?,?,?,?,?,?,?)",
                  (uuid.uuid4().hex, category, lang, topic, norm(topic), source, job_id, time.time()))


def history(settings: Settings, limit: int = 100) -> list[dict]:
    with session(settings) as c:
        return [dict(r) for r in c.execute("SELECT * FROM content_topics ORDER BY created_at DESC LIMIT ?", (limit,))]


def _similar(a: str, b: str) -> bool:
    wa, wb = set(a.split()), set(b.split())
    if not wa or not wb:
        return a == b
    return a == b or len(wa & wb) / min(len(wa), len(wb)) >= 0.8


def suggest(settings: Settings, category: str, lang: str = "en", *, custom: list[str] | None = None, n: int = 5,
            use_llm: bool = True, planned: list[str] | None = None) -> dict:
    """Up to ``n`` topics not used before. ``planned``: topics of the same plan, in any language (the text AI must choose other subjects). Returns {topics, source, note}."""
    seen = used(settings)
    fresh = lambda xs: [x for x in xs if not any(_similar(norm(x), s) for s in seen)]  # noqa: E731
    if category == "custom":
        out = fresh(custom or [])
        return {"topics": out[:n], "source": "your list", "note": "" if out else "Every topic in your list was already used"}
    note = ""
    if use_llm:
        try:
            raw, who = _llm(settings, category, lang, n * 2, sorted(seen)[:40], planned or [])
            out = fresh(raw)
            if out:
                return {"topics": out[:n], "source": who,
                        "note": "AI suggestions: check the facts in the generated script before approving the post."}
            note = "The AI only suggested topics that were already used; using the offline list."
        except ProviderError as e:
            note = f"Text AI unavailable ({e}); using the offline list."
    out = fresh(OFFLINE.get(category, {}).get(lang, []))
    if not out:
        note = (note + " " if note else "") + "All offline topics in this category were used; add your own topics."
    return {"topics": out[:n], "source": "offline list", "note": note.strip()}


# A Latin acronym (CPU, GPS, DNA) is fine inside a Khmer topic; other foreign words or scripts are not.
_ACRONYM = re.compile(r"\b[A-Z0-9]{2,6}\b")


def khmer_topic_ok(text: str) -> bool:
    """A usable Khmer topic: Khmer script (acronyms allowed), no other scripts, no spelling-rule errors."""
    from .providers.script import foreign_letters
    from .textcheck import is_khmer, proofread

    t = text.strip()
    if not t or not is_khmer(t) or foreign_letters(_ACRONYM.sub("", t)):
        return False
    return not any(i.get("severity") == "error" for i in proofread(t, "km").get("issues", []))


def _llm(settings: Settings, category: str, lang: str, n: int, avoid: list[str], planned: list[str] | None = None) -> tuple[list[str], str]:
    """English topics from the AI; for Khmer they are translated line by line and checked (the 3B local model writes
    garbled Khmer when asked to write it directly)."""
    from . import channels
    from .providers import llm, ollama, script

    cat = CATEGORIES.get(category, (category, category))[0]
    prompt = (f"Suggest {n} different short video topics in the category '{cat}'. Each must be a specific, well-documented, "
              f"evergreen subject that can be explained accurately in 30-60 seconds. Do not invent trends, news, statistics "
              f"or dates. Write each topic in English, at most 12 words. Avoid these already-used topics: {'; '.join(avoid)}")
    if category == "original_story":
        prompt = (f"Invent {n} different ideas for original fictional short stories that can be told in 30-60 seconds, set in everyday Cambodian life. "
                  f"No real people, brands or existing stories. Write each idea in English, at most 12 words. Avoid: {'; '.join(avoid)}")
    if planned:
        prompt += (" These are already planned for the same days, some in Khmer. Choose a different main place, person or event than each of them, "
                   f"not another angle on it: {'; '.join(planned[:20])}.")
    prompt += channels.prompt(settings)
    schema = {"type": "object", "properties": {"topics": {"type": "array", "items": {"type": "string"}}}, "required": ["topics"]}
    d = ollama.generate_json(settings, prompt, schema, temperature=0.8)
    topics = [str(t).strip()[:200] for t in d.get("topics", []) if str(t).strip()]
    who = llm.label(str(d.get("_llm", "ollama")))
    if lang != "km" or not topics:
        return topics, who
    km = script.translate_lines(settings, topics, "km")
    good = [k.strip()[:200] for en, k in zip(topics, km, strict=False) if khmer_topic_ok(k) and script.khmer_translation_ok(en, k)]
    if not good:
        raise ProviderError("the AI's Khmer topic translations failed the Khmer script check")
    return good, who + " (written in English, translated to Khmer)"


# ------------------------------------------------------------------ post metadata
def _tags(words: list[str], lang: str, extra: list[str]) -> str:
    base = ["#reels", "#shorts"] + (["#Cambodia", "#Khmer"] if lang == "km" else [])
    tags = []
    for w in words + extra:
        w = re.sub(r"[^\wក-៿]", "", w)
        if len(w) >= 4 and f"#{w}" not in tags:
            tags.append(f"#{w}")
    return " ".join((tags[:5] + base)[:8])


def metadata(settings: Settings, topic: str, script: str, lang: str = "en", use_llm: bool = True) -> dict:
    """Title, description and hashtags for a post. Uses the text AI (Gemini / Ollama) when available, else a template."""
    if use_llm:
        try:
            from . import channels
            from .providers import llm, ollama

            language = "Khmer (Khmer script)" if lang == "km" else "English"
            schema = {"type": "object", "properties": {"title": {"type": "string"}, "description": {"type": "string"},
                                                       "hashtags": {"type": "array", "items": {"type": "string"}}},
                      "required": ["title", "description", "hashtags"]}
            d = ollama.generate_json(ollama.km_settings(settings) if lang == "km" else settings, (
                f"Write social media post metadata in {language} for a short vertical video. Topic: {topic}\nScript: {script[:1500]}\n"
                "title: at most 90 characters, no clickbait, no false claims. description: 1-3 sentences summarising only what "
                "the script says. hashtags: 3-6 relevant hashtags." + channels.prompt(settings)), schema, temperature=0.5)
            tags = " ".join("#" + re.sub(r"[^\wក-៿]", "", str(h).lstrip("#")) for h in d.get("hashtags", [])[:8]
                            if str(h).strip("# "))
            return {"title": str(d.get("title", topic))[:100], "description": str(d.get("description", ""))[:2000],
                    "hashtags": tags, "source": llm.label(str(d.get("_llm", "ollama")))}
        except ProviderError:
            pass
    first = re.split(r"(?<=[.!?។])\s*", script.strip(), maxsplit=1)[0] if script else ""
    return {"title": topic[:100], "description": (first or topic)[:2000],
            "hashtags": _tags(re.findall(r"[A-Za-z]{4,}", topic)[:4], lang, []), "source": "template"}
