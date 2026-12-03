# QA verification handoff — client answer-quality batch

**Written for:** whoever (person or Claude) runs the verification on the second
machine, which has the full server-equivalent environment: same chunks, same
`chroma_db`, same `odia_glossary.json` and `synonyms.json`.

This machine does **not** have that environment — Django is not even installed
here, so every fix below was verified against the pure-Python modules in
isolation. That is why the live verification has to happen on yours.

Your job, in one line: **pull, run the tests, run the 15 questions through the
live path, and report which rows are actually fixed.**

---

## 0. What this is about

A client sent back 15 Odia farmer questions whose answers were wrong. They were
triaged into four root-cause clusters and fixed in code. Clusters 1–3 are done
and pushed. Cluster 4 is open. Nothing here has been verified against the live
retrieval + generation path yet — only the *inputs* have.

**Hard constraint, carried through every fix: `odia_glossary.json` and
`synonyms.json` were never modified.** The server's copies of those files differ
from this repo's, so touching them would be an untestable change. Every repair
is code. If a fix below *looks* like it belongs in the glossary, that was
deliberate — see §5.

---

## 1. Pull and run the test suites

```bash
cd ~/paddymitra
git pull --ff-only origin main
git log --oneline -3          # expect: pin ripening, two-word pest names and medium-land
```

Three new suites, all `SimpleTestCase`, no DB, no network:

```bash
python manage.py test queries.test_input_repair_cluster1 \
                      queries.test_intent_scope_cluster2 \
                      queries.test_recall_and_shortfall_cluster3 -v 2
```

**Expected: all pass.** If any fail, stop and report the failure verbatim —
these are pure-function tests, so a failure means a real environment difference
(most likely a glossary or synonym entry on your machine that this repo has not
seen), not flakiness.

Then the full suite:

```bash
python manage.py test queries -v 1
```

**Expected: around 13 pre-existing failures (roughly 8 failures + 5 errors) and
nothing new.** Those 13 are *not* regressions from this work — that was verified
by checking the diff contains zero deletions and that the strings the failing
tests assert on are absent from both this branch and `HEAD`. If the count rises,
that is new information: capture the names of the newly failing tests.

Caveat worth knowing before you read the results: **parts of the existing suite
hit live Google Translate**, so a few tests are genuinely non-deterministic and
network-sensitive. A failure that appears and disappears across runs is that,
not your environment.

---

## 2. Before you run anything live: check the OpenAI key

The project hit `project_spend_limit_exceeded` (HTTP 429) on
`proj_W6NOAbgVn9OKI9gS86I8KRe6`. If that is still true, **no live verification is
possible** — query embeddings and answer generation both go through OpenAI.

```bash
python - <<'PY'
from openai import OpenAI
from django.conf import settings
PY
```

Simpler: just ask one question through the normal path and look for the 429.

What breaks while the cap is hit:

| Use | Model | Failover |
|---|---|---|
| Query embeddings (retrieval) | `text-embedding-3-small` | MiniLM — **do not use, see below** |
| Generation, intent, query expansion | `gpt-4o-mini` via `_chat()` | **none** — raises |
| STT | `whisper-1` | Sarvam is primary ✅ |
| TTS | `tts-1` | Sarvam is primary ✅ |

**Do NOT set `USE_LOCAL_EMBEDDINGS=1` to work around the 429.** The existing
`chroma_db` was built with `text-embedding-3-small` (1536 dimensions);
`all-MiniLM-L6-v2` is 384. Flipping the flag gives you either a dimension error
or — worse — silently garbage retrieval that still produces confident-sounding
answers. The flag is only valid together with a full
`python manage.py build_vector_db rice-knowledge-base`, and that rebuild itself
calls OpenAI unless the flag is set first. `deploy/run_on_server.sh` already
carries this warning.

Fix the cap at the project's limits page instead. It is self-service and needs
no deploy or restart — it is a per-request quota.

---

## 3. The 15 rows: what was wrong, what was done, what to check

Checkpoint 1 (the English the translator produces) has been verified for 13 of
these. **Checkpoint 2 — the actual answers — has not been verified at all.** That
is the work.

For each row: ask the Odia question through the real path (WhatsApp or web, both
end up in the same pipeline), then check the English intermediate *and* the final
Odia answer.

### Cluster 1 — the English was already wrong before retrieval ran

No amount of RAG tuning could have saved these; the question that reached the
documents was a different question.

| Q | Odia, roughly | What the farmer got | Fix | What a correct answer looks like |
|---|---|---|---|---|
| 3164 | "good rice for our Pipili" | "which rice is good for our **babies**" (ପିପିଲି read as ପିଲା) | Pipili and 13 other Odisha place names pinned as place names | A variety recommendation; "Pipili" surviving as a place, never "babies" |
| 3185 | "Rabi bhai, what is the 120-day variety" | "**Rabi Bhai**, what is 120 days variety rice" — the form of address became part of the question | A leading honorific or greeting followed by a pause is stripped before retrieval | Named 120-day varieties. No "Rabi" anywhere |
| 3192 | "after the paddy ripens, clay-coloured gundhi bug is attacking" | "after the rice is **COOKED**, the **SOIL** gundhi bug" | ପାଚିଗଲା → `ripened` and ମାଟିଆ ଗୁଣ୍ଡି ପୋକ → `gundhi bug`, both substituted to English *before* the translator sees them | Gundhi bug control at the grain-filling/ripening stage |
| 3177 | "false smut in Pooja paddy" | "false **POSITIVES**" | STT spellings of false smut pinned; pin now keeps both words | False smut management for Pooja |
| 3172 | "how much manure per acre" | FYM not recognised at all | ଖତ → manure/FYM, with ଜିଆ ଖତ and ଗୋବର ଖତ kept distinct | An FYM rate per acre. **Must not** come back as vermicompost |
| 3188 | "duration of 1017" | "the duration for **1000 satara**" | A case ending on the last word of a spoken composite number no longer hides the second half | The duration of variety 1017 |

### Cluster 2 — the question shape was misread

| Q | Problem | Fix | What to check |
|---|---|---|---|
| — | "Which fertiliser should I choose between X and Y" was answered as a full application schedule | New `SCOPE_SELECTION`, triggered only by choosing-words | A comparison, not a schedule |
| 3157 | Asked for a urea substitute, got urea | Urea-substitution questions expand to ammonium sulphate / alternative nitrogen sources | **Possible content gap** — if the corpus holds no urea alternative, no code fix helps. Check the documents before filing this as a code bug |
| 3161 | **Cluster 4, open** — the Odia answer drifted into Rhizobium bio-fertiliser | none yet | Reproduce and capture the English intermediate + full Odia answer |
| 3158 | **Cluster 4, open** — long rambling question | none yet | Same: capture both |

The scope gate is the part most likely to cause collateral damage, so one
negative case is pinned deliberately: **"What fertiliser should I apply in DSR?"
must stay `SCOPE_DEFAULT`** and return the full schedule. A farmer was once given
only the basal dose for that question. `test_answer_scope.py:95` guards it — if
that test fails, the scope gate has over-fired and the fix is worse than the bug.

### Cluster 3 — answerable questions refused as "no information available"

| Q | Problem | Fix | What to check |
|---|---|---|---|
| 3175 | "which rice for our shallow **field**" refused — every lowland phrase required the word "land" | Farmer phrasings (shallow field, low field, low-lying) now reach `land_type=lowland`, and retrieval is given the documents' own word | Lowland varieties returned. Note: the English does **not** need to contain "lowland" — the facet detector does the work |
| 3167 | "how many **grams** per acre" answered in kilograms | The unit the farmer asked in is converted beside the document figure | Grams, converted — with the quantity itself unchanged |
| 3173 | Bare refusal, discarding what the documents do say about vermicompost | Partial-answer policy: keep the real material, name the gap in one clause | **Possible content gap** — check whether a vermicompost rate exists in the corpus at all |

Also fixed, not from the client list: ମଧ୍ୟମ ... ଜମି ("medium **land**") was reaching
the pipeline as "medium-maturing variety" — a land question answered as a
duration question. `synonyms.py` already had the right entry, but synonym loading
merges `synonyms.json` **over** the built-in seed per canonical term, so a
server-side entry filing the phrase under the duration class compiles at equal
length and the tie decides the answer. The phrase is now pinned upstream of
`canonicalise()`, out of reach of the data file. **The bare duration phrase
(ମଧ୍ୟମ କିସମ, no ଜମି) is deliberately still handled by `canonicalise()`** — check
both, since conflating them again is the obvious way to break this.

---

## 4. Report back in this shape

For each of the 15: the Odia question, the English intermediate, the final Odia
answer, and one of **FIXED / STILL WRONG / CONTENT GAP**.

"Content gap" means the code did its job and the corpus has nothing to say. That
is a different ticket — do not patch it in code.

Include the English intermediate even for rows that pass. It is the only way to
tell a fix that worked from a fix that was bypassed and got lucky.

---

## 5. The structural finding, which matters more than any single row

**Google Translate is the primary translation engine. The LLM is only a
fallback. Google never reads the translation prompt.**

Every prompt-based translation rule in `pipeline.py` is therefore dead code on
the normal path. That includes blocks that are clearly load-bearing and were
written to fix real reported bugs:

- "CROP CONDITION VERBS ARE THE POINT OF THE QUESTION" (lodging, drying, rotting)
- "VARIETY NAMES ARE PROPER NOUNS" (Kalachampa must not become "black champa")
- "A NUMBER IS NOT PART OF A VARIETY NAME WHEN A UNIT FOLLOWS IT"

Q3192 is the proof: the rule forbidding "cooked" was in the prompt, had been
there, and never fired once.

**The rule this gives you: anything that must be true of the English has to be
deterministic — a substitution or a pin — not a prompt instruction.** That is
why the fixes above are where they are.

Auditing those prompt blocks and converting the load-bearing ones to pins is its
own task. It is not started, and it should not be bundled into this
verification.

---

## 6. Open items

1. **Cluster 4** — Q3161 and Q3158. Not started; needs the live capture from §3.
2. **Checkpoint 2** — this whole document. Blocked on the OpenAI cap.
3. **Audit the prompt-only translation rules** — §5. Separate task.
4. **`_chat()` has no failover.** Gemini is already configured and already
   working for translation and fluency (`GEMINI_API_KEY`,
   `gemini-3.5-flash-lite`, `_gemini_text()`), but `_chat()` goes straight to
   OpenAI and raises. One billing cap takes the whole service down. Adding a
   Gemini fallback would have made this outage degraded-but-serving. Contained
   change, with two real caveats: `json_mode` and the `seed` /
   `temperature=0` determinism contract both need mapping onto the Gemini API,
   and answers will differ slightly between providers.
5. **Verify corpus content** for the urea substitute (Q3157) and the
   vermicompost rate (Q3173) before treating either as a code bug.
6. **Later, not now:** the vocabulary added in code (place names, pest names,
   land phrases) arguably belongs in the runtime-editable glossary layer, which
   is admin-editable at `/glossary/` and `/synonyms/` with no deploy. Moving it
   there is the better long-term shape — but do it **after** this verification,
   not before, or you will be testing two changes at once.
