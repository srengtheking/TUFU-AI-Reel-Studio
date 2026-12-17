# Khmer quality

How the studio writes, checks and corrects Khmer, and what was measured on 2026-12-16 and 2026-12-17. No model here has been judged
by a native reader yet. The numbers say which faults are found, not that the text reads like a Cambodian wrote it.

## What happens with a Khmer script

1. **Write.** Gemini (free key) writes it. There is no silent change to the local model: when Gemini is unavailable the job says so and waits.
   `KHMER_LOCAL_FALLBACK=true` allows the local model again.
2. **Screen.** An answer with another alphabet inside (Thai, Telugu), or with many syllables no Khmer dictionary knows, is thrown away and the next model is asked.
3. **Check.** Rules (letters, repeats, unfinished sentences), a Khmer word list from ICU, the proofreader, and a *second* AI model that judges meaning and grammar.
4. **Correct once**, then check again. A correction that makes it worse is dropped.
5. **Owner.** A text that still fails is held. A text that passes still says "checked by AI, not by a native reader".

Films take one step more: their English dialogue was translated word for word, so each line is first rewritten the way a Cambodian would say it, with the
speaker and the scene in view. Faults that remain are listed per scene.

Switching these checks off is not possible for the Master Agent: it never approves Khmer that failed or was not checked.

## Benchmark

`python scripts/bench_khmer_quality.py --writer <model> --judge <model>` runs 43 tasks in 12 categories (`benchmarks/khmer_quality.json`). chrF compares
translations with human ones (FLEURS sentences, CC BY 4.0). The judge is never the writer.

| | gemini-3.1-flash-lite | gemini-3.5-flash-lite | gemma3:4b (local) |
|---|---|---|---|
| Texts with an error found by rules | **1 of 33** | 6 of 33 | 25 of 33 |
| Unknown syllables | **0.15 %** | 1.36 % | 5.28 % |
| Texts with an error found by the judge | **3 of 33** | 9 of 33 | 29 of 33 |
| Translation to Khmer / from Khmer (chrF) | 51.7 / 64.3 | 53.3 / 63.3 | 31.4 / 54.5 |
| Facts right | **8 of 8** | 6 of 8 | 1 of 8 |
| Seconds per text | 3.3 | 9.0 | 10.3 |

The larger Gemini and Gemma models on the free key were overloaded during the tests (errors or time-outs), so there is no result for them.

**Who checks the checker.** 14 human sentences and the same 14 with planted nonsense:

| | Nonsense found | Good sentences wrongly refused |
|---|---|---|
| gemini-3.1-flash-lite as judge | 14 of 14 | 1 |
| gemini-3.5-flash-lite as judge | 14 of 14 | 0 |
| Rules and word list alone | 3 of 14 | 1 |

Both are needed: the AI judge once gave an answer written completely in Thai 5 out of 5, which the rules refuse at once.

## Before and after

Film line, English: *"I can feel the history in my hands, Master. It will not be forgotten."*

- Before: ខ្ញុំអាចមានអារម្មណ៍ពីប្រវត្តិសាស្ត្រនៅក្នុងដៃរបស់ខ្ញុំ លោកគ្រូ។ វាជានឹងមិនត្រូវបានគេបំភ្លេចចោលឡើយ។
- After: ខ្ញុំអាចមានអារម្មណ៍ពីអតីតកាលនៅក្នុងដៃខ្ញុំ លោកតា។ ខ្ញុំនឹងមិនឱ្យវាបាត់បង់ទៅណាឡើយ។

"វាជានឹង" is not Khmer grammar, and a young woman calls the old man លោកតា, not លោកគ្រូ.

## Facts

Every statement is compared with Wikipedia. "Supported" or "contradicted" counts only when the quoted sentence really stands in the article; everything else is
"not found", which means unproven, not false. Opinions and fiction are not fact-checked. A contradicted or unproven statement is corrected once, then the
script waits for the owner.

Live test with 11 known statements (true, false, unprovable, opinion, fiction; English and Khmer): 11 of 11 judged correctly.

`WIKIMEDIA_CONTACT` **is needed in Docker**. Tested on 2026-12-17 with the same code: from a container Wikipedia refused the studio without it (HTTP 403), from
Windows it answered. Put an email address or website in `.env`; it is sent to Wikipedia with every request. Requests are also limited: after "too many requests"
the fact check waits up to a minute and goes on.

## The owner's corrections

A corrected script can be approved as an example (Planner, or Language → Library). The original, the correction, the reason and the category are kept, and an approved
text is never overwritten. Up to a few matching examples are shown to the model in later prompts. This does **not** retrain any model.

To judge the benchmark yourself, fill in `data/bench/khmer-quality/results/owner_review.csv` (good / usable / wrong per text).

## Privacy and cost

The free Gemini key costs nothing, but Google may use what is sent to improve its products. Topics, scripts, frames of generated clips and public stock pictures are sent.
Your own uploads are not sent for the picture check (`VISUAL_REVIEW=off` stops it completely). Do not put private information in a topic.

## Local models

`gemma3:4b` is the best installed one and is not good enough for Khmer. Candidates, not downloaded and **not proven for Khmer**:

| Model | Download | Licence | Fits 4 GB VRAM / 16 GB RAM |
|---|---|---|---|
| Gemma 4 E4B (Q4) | 5.2 GB | Apache-2.0 | Partly on the CPU |
| Gemma 4 12B (Q4) | 7.0 GB | Apache-2.0 | Mostly on the CPU, slow |
| SEA-LION v4/v5 | various | MIT | Khmer is not in its language list |
| Aya, NLLB | various | Non-commercial | Not allowed for this use |
