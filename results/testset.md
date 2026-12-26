# Synthetic test set

Written by `python eval/build_testset.py`. Fake values only. `dev` uses the templates
SHOJI was developed against; `heldout` uses templates written only for evaluation;
`handwritten` is 36 hand-written sentences in address styles the generator lacks;
`blind` is 30 hand-written sentences of names, organisations and role-word traps,
written before any fine-tuned model existed.

| | dev | heldout | handwritten | blind |
| --- | ---: | ---: | ---: | ---: |
| templates | 56 | 37 | 36 sentences | 30 sentences |
| samples (en) | 377 | 357 | 25 | 16 |
| samples (hinglish) | 180 | 178 | 7 | 9 |
| samples (hi) | 43 | 65 | 4 | 5 |

| gold type | dev | heldout | handwritten | blind |
| --- | ---: | ---: | ---: | ---: |
| AADHAAR | 55 | 64 | 0 | 0 |
| ADDRESS | 84 | 65 | 36 | 0 |
| CARD_NUMBER | 43 | 65 | 0 | 0 |
| EMAIL | 85 | 82 | 0 | 0 |
| GSTIN | 44 | 34 | 0 | 0 |
| IFSC | 33 | 32 | 0 | 0 |
| IP_ADDRESS | 21 | 32 | 0 | 0 |
| ORG | 55 | 64 | 2 | 8 |
| PAN | 42 | 65 | 0 | 0 |
| PERSON | 213 | 291 | 12 | 28 |
| PHONE | 139 | 145 | 2 | 0 |
| UPI_ID | 43 | 65 | 0 | 0 |

| decoy (must not be reported) | dev | heldout | handwritten | blind |
| --- | ---: | ---: | ---: | ---: |
| NAME_WORD | 53 | 48 | 0 | 0 |
| NON_CARD | 21 | 33 | 0 | 0 |
| NON_MOBILE | 32 | 32 | 0 | 0 |
| ORDER_ID | 55 | 33 | 0 | 0 |
| PLACE | 33 | 49 | 0 | 0 |
