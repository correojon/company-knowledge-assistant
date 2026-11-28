# ADR-001: Default local model

- **Status:** Accepted
- **Date:** 2026-11-28
- **Feature:** 001 walking skeleton (FR-019)

## Context

The assistant runs on a local model by default (`LLM_PROVIDER=ollama`). That model has to run on a laptop with 8 GB of RAM, so we only considered instruction-tuned models of 4B parameters or fewer.

Grounded answers will cite the passages they use as numbered markers such as `[2]`. A default model that leaves out these markers, or cites sources that don't exist, would break that feature.

To compare models, we ran `backend/scripts/citation_spike.py`. It asks each model 5 fixed questions, and gives it 3 numbered source passages with each one. A reply passes if it contains at least one `[n]` marker and every marker refers to source 1, 2 or 3. Replies were generated at temperature 0.

The test ran on 2026-11-28 with Ollama 0.40.18, which served the models on the host.

## Results

| Prompt | llama3.2:3b | qwen2.5:3b | phi4-mini |
|---|---|---|---|
| 1 | yes | yes | yes |
| 2 | yes | yes | yes |
| 3 | yes | yes | yes |
| 4 | yes | yes | yes |
| 5 | yes | yes | yes |
| **Compliant** | 5/5 | 5/5 | 5/5 |

Download sizes: `llama3.2:3b` 2.0 GB, `qwen2.5:3b` 1.9 GB, `phi4-mini` 2.5 GB.

## Decision

Keep `llama3.2:3b` as the default `OLLAMA_MODEL`.

All three models passed every prompt, so citation format didn't separate them. When results tie, we keep the baseline: it is already the default throughout the code, configuration and docs, so no other files change.

## Consequences

- `Settings`, `.env.example` and `compose.ollama.yml` keep `llama3.2:3b`. Changing model is still only a matter of setting `OLLAMA_MODEL`.
- This test was too easy to tell the models apart. It only checks that the markers are well-formed and point to sources that exist. It doesn't check that each cited source actually supports the claim, and it uses only 5 short, clean questions. A 5/5 score means a model follows the format. It doesn't show the model is better at grounded answers.
- The model choice should be revisited in the evaluation feature, which compares configurations on real retrieved passages and judges whether answers are correct and their citations accurate. A model that does better there should replace this default in a new ADR.

## Alternatives

- **`qwen2.5:3b`** scored 5/5 and is slightly smaller (1.9 GB). We didn't choose it, because switching would bring no gain we can measure yet.
- **`phi4-mini`** (3.8B) scored 5/5. It is the largest download of the three (2.5 GB), for no measured gain.
- **A stricter test now:** for example, more or harder questions, or checking that the cited source matches the claim. We didn't do this in the walking skeleton, because citation quality only matters once retrieval exists. It belongs to the evaluation work.
