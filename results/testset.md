# Synthetic test set

Written by `python eval/build_testset.py`. Fake values only. `dev` uses the templates
SHOJI was developed against; `heldout` uses templates written only for evaluation.

| | dev | heldout |
| --- | ---: | ---: |
| templates | 56 | 37 |
| samples (en) | 377 | 357 |
| samples (hinglish) | 180 | 178 |
| samples (hi) | 43 | 65 |

| gold type | dev | heldout |
| --- | ---: | ---: |
| AADHAAR | 55 | 64 |
| ADDRESS | 84 | 65 |
| CARD_NUMBER | 43 | 65 |
| EMAIL | 85 | 82 |
| GSTIN | 44 | 34 |
| IFSC | 33 | 32 |
| IP_ADDRESS | 21 | 32 |
| ORG | 55 | 64 |
| PAN | 42 | 65 |
| PERSON | 213 | 291 |
| PHONE | 139 | 145 |
| UPI_ID | 43 | 65 |

| decoy (must not be reported) | dev | heldout |
| --- | ---: | ---: |
| NAME_WORD | 53 | 48 |
| NON_CARD | 21 | 33 |
| NON_MOBILE | 32 | 32 |
| ORDER_ID | 55 | 33 |
| PLACE | 33 | 49 |
