# Answer quality with and without redaction

Written by `python eval/answer_quality.py` on 2026-12-26. Model `openai/gpt-oss-20b`, judge `openai/gpt-oss-120b`, temperature 0, 40 tasks from the held-out test split (fake data only). SHOJI detector: rules + ML (urchade/gliner_multi_pii-v1).

| tasks | n | facts kept, plain | facts kept, via SHOJI | empty replies (plain / SHOJI) | placeholders left | judge agreement (mean of 5) | judge 4 or 5 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| all | 40 | 0.89 | 0.99 | 1 / 0 | 0 | 4.83 | 0.95 |
| rewrite | 20 | 0.79 | 0.97 | 1 / 0 | 0 | 4.65 | 0.90 |
| summary | 20 | 1.00 | 1.00 | 0 / 0 | 0 | 5.0 | 1.00 |

`facts kept` is the share of each sample's personal-data values that appear verbatim
in the answer. `placeholders left` counts answers where a `<TYPE_N>` code came back
unrestored (the model changed it). `empty replies` are answers with no text (the model
spent its token budget on reasoning); they score 0 facts. Replies are cached in
`results/cache/`, so a rerun makes no API calls.
