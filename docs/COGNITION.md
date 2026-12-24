# HIRO — Cognitive Architecture

*Reflective, human-like, dual-coded memory — the layer that sets HIRO apart from a normal
chat-plus-RAG platform.*

Most AI platforms are stateless responders with a bolt-on vector store. HIRO's differentiator
is a **cognitive layer**: it learns from its mistakes, organizes memory the way humans do, and
encodes knowledge in **two complementary forms — verbal and visual/narrative** — so it recalls,
explains, and reasons better.

### An honest note on "left brain / right brain"
The clean hemisphere split ("logic on the left, creativity on the right") is a popular metaphor,
not accurate neuroscience — both hemispheres cooperate on almost every task. But the *idea* you're
reaching for is real and well-supported:

- **Dual-Coding Theory (Paivio):** information encoded as *both* words and imagery is remembered
  and retrieved markedly better than either alone.
- **Multiple memory systems:** psychology distinguishes *episodic* (events), *semantic* (facts),
  and *procedural* (skills/how-to) memory — HIRO models all three.
- **Consolidation & reflection:** brains distill raw experience into durable lessons over time
  (memory consolidation); agent research (Reflexion; Generative Agents) shows the same trick works
  for LLMs.

So we keep your vision — an "analytical path" and an "associative/visual path" that combine — but
build it on these grounded mechanisms instead of the myth. Below, the two paths are called the
**Symbolic path** and the **Imaginal path**, joined by a merge step we cheekily call the
*corpus callosum*.

---

## Pillar 1 — Reflective memory: learning from mistakes

**Concept (grounded).** *Reflexion* (Shinn et al.) and *Generative Agents* (Park et al.) showed
that an agent that writes down what went wrong, as natural-language lessons, and re-reads them
before similar tasks, measurably stops repeating errors — "verbal reinforcement learning," no model
retraining required.

**Mechanism in HIRO:**

1. **Outcome capture.** Every task records an outcome signal: success, failure (tool errors, hit
   the iteration limit), or — most valuable — a **user correction** ("no, I meant…", a thumbs-down,
   an edit). These are gold-standard learning signals.
2. **Reflection step.** On failure or correction, a reflection prompt asks: *what was the goal,
   what did I do, why did it fall short, what will I do differently next time?* The answer is stored
   as a **procedural memory** — a lesson, not a fact (e.g. "When the user asks for 'the report',
   they mean the Q3 deck, not the annual filing — confirm first").
3. **Lesson retrieval.** Before acting, HIRO retrieves relevant lessons for the current situation
   and injects them, so past mistakes shape present behavior.
4. **Reinforcement & decay.** A lesson that keeps proving useful is reinforced (importance ↑); one
   that never fires decays. Contradicted lessons are revised, not duplicated.

**Why it's different:** the agent gets *better at your specific work over time* without anyone
fine-tuning a model — and every improvement is a human-readable lesson you can inspect, edit, or
delete. Auditable self-improvement.

---

## Pillar 2 — Human-like memory: tiers + consolidation

**Concept (grounded).** Humans don't have one memory bucket. HIRO models four, mirroring cognitive
psychology / ACT-R:

| Tier | Human analogue | In HIRO | Example |
|---|---|---|---|
| **Working** | short-term/attention | the current conversation context | this thread's messages |
| **Episodic** | autobiographical events | raw logged interactions | "On Aug 18, user built a job queue" |
| **Semantic** | general facts | distilled durable facts | "User codes in Go" |
| **Procedural** | skills & lessons | reflective lessons (Pillar 1) | "Confirm which 'report' they mean" |

**Consolidation (the "sleep" job).** A background worker periodically reviews recent **episodic**
memories and distills them into **semantic** facts and **procedural** lessons — exactly what sleep
does when it turns the day's events into durable knowledge. This keeps memory compact and rising in
abstraction instead of hoarding transcripts.

**Salience-weighted retrieval.** Following Generative Agents, each memory carries a score combining
**recency**, **frequency/importance**, and **relevance** to the query — so retrieval surfaces what
*matters*, not just what's textually nearest. Low-salience memories **decay and are forgotten**, which
is a feature: forgetting is how a memory system stays useful at scale.

**Why it's different:** most platforms dump everything into one vector table and never forget or
abstract. HIRO's memory *matures* — experiences become facts become skills — and stays lean.

---

## Pillar 3 — Dual-coded cognition: the Symbolic and Imaginal paths

This is your "two sides of the brain," done right: **encode and retrieve knowledge in two
complementary representations**, then combine them.

### The Symbolic path (verbal/analytical)
What HIRO already leans on: text embeddings, structured facts, logic, tool calls, RAG chunks. Precise,
literal, great for lookups and computation.

### The Imaginal path (narrative + visual/spatial)
The new, differentiating half — grounded in dual-coding and in how people actually remember:

- **Narrative & analogy encoding.** When storing an important concept, HIRO also stores a short
  **story or analogy** that captures it ("a circuit breaker is like a fuse box — it trips to protect
  the house"). Stories and analogies are more *retrievable* and *explainable* than bare facts, and
  they enable **analogical retrieval**: matching a new problem to a structurally-similar past one, not
  just a textually-similar one.
- **Visual/spatial encoding.** For complex knowledge, HIRO generates a **diagram or concept map**
  (Mermaid/SVG) and stores it alongside the text. With a vision-capable local model (e.g. LLaVA / a
  Qwen-VL via Ollama) these become **multimodal memories** with image embeddings — HIRO can literally
  "picture" a concept and retrieve by visual similarity.
- **Concept graph.** Beyond flat vectors, HIRO maintains a lightweight **knowledge graph** of
  entities and relations (a spatial/associative map), enabling multi-hop, associative recall ("what's
  connected to this?") that pure vector search misses.

### The merge — "corpus callosum"
A query fans out to **both** paths — the Symbolic store (facts/chunks) and the Imaginal store
(stories/diagrams/graph) — and a merge step reconciles and ranks the combined evidence before the
agent reasons over it. Answers can then come back **dual-coded too**: a precise explanation *plus* an
analogy or an auto-generated diagram, which is exactly why HIRO's responses will *teach* better than a
wall of text.

```mermaid
flowchart LR
  Q[User goal / query] --> S[Symbolic path\ntext embeddings, RAG, facts, logic]
  Q --> I[Imaginal path\nstories, analogies, diagrams, concept graph]
  S --> CC{Corpus callosum\nmerge + rank}
  I --> CC
  CC --> AG[Agent reasoning]
  AG --> OUT[Dual-coded answer:\nexplanation + analogy + diagram]
  AG -->|reflection + consolidation| MEM[(Tiered memory:\nworking/episodic/semantic/procedural)]
  MEM -. salience-weighted recall .-> S
  MEM -. narrative/visual recall .-> I
```

**Why it's different:** normal platforms have one representation (text vectors). HIRO thinks in two,
which improves recall (dual-coding), enables analogy-based problem solving, and makes explanations
genuinely clearer.

---

## How it plugs into the HIRO architecture

These are additive services on the platform from `ARCHITECTURE.md`, not a rewrite:

- **Memory service** gains tier awareness: `memories` rows get a `tier`
  (episodic/semantic/procedural), `salience` fields (recency/importance/uses), and optional
  `narrative`, `diagram_ref`, and `image_embedding` columns.
- **Consolidation worker** — a scheduled background worker (its own queue) running the "sleep" pass:
  distill episodic → semantic/procedural, recompute salience, prune/forget, revise contradictions.
- **Reflection step** — a hook at the end of the agent loop (right where `_remember` already lives)
  that runs on failure/correction and writes lessons.
- **Imaginal encoders** — helpers that generate an analogy/story and a Mermaid/SVG diagram for
  important concepts, plus (optional) a vision model for image embeddings.
- **Concept graph** — a small `edges` table (entity → relation → entity) or a graph store, populated
  during consolidation.
- **Dual-path retriever** — retrieval fans out to symbolic + imaginal stores and merges (the corpus
  callosum), replacing the single vector lookup at task start.

### Data model additions (sketch)
```
memories(
  id, user_id, tier,               -- episodic | semantic | procedural
  content, embedding,
  narrative TEXT,                  -- story/analogy encoding (imaginal)
  diagram_ref TEXT,                -- object-storage key for a generated diagram
  image_embedding VECTOR,          -- optional, if vision model present
  importance REAL, uses INT, last_used_at, created_at
)
concept_edges(id, user_id, src_entity, relation, dst_entity, weight)
outcomes(id, task_id, user_id, signal, detail)   -- success|failure|correction
```

---

## Realistic expectations & risks (so this stays honest)

- **This is the experimental frontier**, not settled engineering. Reflection and salience-weighted
  memory are proven in research; the visual/narrative + concept-graph layer is more novel and needs
  iteration and evaluation.
- **Local small models are the limiter.** Reflection, consolidation, narrative and diagram generation
  each cost extra LLM calls, and quality tracks model quality — `llama3.1:8b` will be serviceable, not
  brilliant. Vision needs a separate multimodal model. Budget compute, and consider a bigger/hosted
  model for the reflection/consolidation passes specifically.
- **Guard against learning the wrong lesson.** Reflection can encode a bad or over-general lesson.
  Mitigate with: require a real signal (correction/failure) to write a lesson, reinforce only lessons
  that repeatedly help, let users view/edit/delete lessons, and cap how strongly one lesson steers.
- **Memory poisoning & privacy.** Self-writing memory is an attack surface (a user could try to plant
  false "facts"). Keep it per-user isolated, treat memories as lower-trust than curated RAG, and never
  let one user's memory leak into another's.
- **Measure it.** Add evals: does reflection reduce repeat-error rate? Does dual-coding improve recall
  precision? Don't ship these as vibes — the whole point is that they *demonstrably* help.

---

## Where this lands on the roadmap

Build it **after** the core platform is real (Phases 1–8 in `ARCHITECTURE.md`) and the RAG layer
(Phase 9). Then, as a **Phase 12 — Cognitive layer**, in this order (each shippable + measurable):

1. **Reflection loop** (learn from corrections/failures) — highest value, lowest cost.
2. **Memory tiers + salience-weighted retrieval** — episodic/semantic/procedural + recency/importance.
3. **Consolidation worker** — the background "sleep" pass.
4. **Narrative/analogy encoding + dual-path retrieval** — the imaginal path, text-only first.
5. **Visual encoding + concept graph** — diagrams, a vision model, associative recall.

Start with #1: it's the "learns from its mistakes" capability you asked for, it's grounded and cheap,
and it delivers a visible win before the more experimental pieces.

---

*This layer is what makes HIRO feel less like a search box and more like a colleague who remembers,
learns, and explains. Say the word and we'll prototype the reflection loop against the agent you've
already built.*
