# Vietnamese multilingual set

SVAF's indexes are mostly English, but a user can ask in Vietnamese. The
multilingual layer is deliberately lightweight:

- `svaf_multilingual.py` maps common Vietnamese question terms to English
  retrieval terms (bank, police, gunshot, music, rocket, astronaut, moon, …)
  and preserves Latin entities such as `Orion` and `Lombank`.
- `svaf_query.query` uses the expanded retrieval query; answers keep the
  original question and cite the English evidence.
- For semantic multilingual retrieval, set `SVAF_VECTOR_MODEL` to a
  multilingual embedding model (for example `intfloat/multilingual-e5-small` or
  `BAAI/bge-m3`).

Fixture: `test/fixtures/vietnamese_qa.json` — 5 questions across the game,
NASA explainer and NASA briefing.

Example:

```text
Ba phần của Orion là gì?          -> Orion three parts
Tên lửa nào đưa phi hành gia lên mặt trăng? -> rocket astronaut moon
Có tiếng súng không?               -> gunshot gunfire gun
Ngân hàng nào bị cướp?             -> bank rob
```

Tested locally with `SVAF_VECTOR=off/hash`: the Vietnamese questions retrieve the
English evidence for Orion's parts, rocket/astronaut/Moon, gunfire and Lombank
robbery.

Limits:

- The glossary is small and domain-tuned; it is not a translation model.
- ASR/OCR of Vietnamese-language audio/text is not yet benchmarked.
- The English `all-MiniLM-L6-v2` model is not multilingual; use a multilingual
  embedding model for broad Vietnamese semantic search.
- Vietnamese labels are not human-verified yet.
