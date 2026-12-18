# Detection: SHOJI vs Presidio

Written by `python eval/compare_presidio.py` on 2026-12-18. Synthetic test
set from `eval/build_testset.py` (1200 samples). The
`heldout` split uses sentence templates written only for evaluation, so it is the
number to quote; `dev` is the split SHOJI was developed against.

## heldout: F1 per type (overlap match)

| | SHOJI rules | SHOJI rules + ML | Presidio (default) | Presidio (India recognizers on) |
| --- | ---: | ---: | ---: | ---: |
| AADHAAR | 1.00 | 0.92 | 0.00 | 0.95 |
| PAN | 1.00 | 1.00 | 0.00 | 0.96 |
| GSTIN | 1.00 | 1.00 | 0.00 | 0.98 |
| IFSC | 1.00 | 1.00 | 0.00 | 0.00 |
| UPI_ID | 1.00 | 1.00 | 0.00 | 0.00 |
| PHONE | 1.00 | 1.00 | 0.85 | 0.87 |
| EMAIL | 1.00 | 1.00 | 1.00 | 1.00 |
| CARD_NUMBER | 1.00 | 1.00 | 0.95 | 0.95 |
| IP_ADDRESS | 1.00 | 1.00 | 1.00 | 1.00 |
| PERSON | 0.00 | 0.84 | 0.61 | 0.61 |
| ADDRESS | 0.00 | 0.53 | 0.40 | 0.40 |
| ORG | 0.00 | 0.85 | 0.00 | 0.21 |
| **ALL** | 0.74 | 0.91 | 0.60 | 0.62 |
| all, exact precision | 1.00 | 0.88 | 0.47 | 0.42 |
| all, exact recall | 0.58 | 0.92 | 0.49 | 0.69 |
| all, exact f1 | 0.74 | 0.90 | 0.48 | 0.52 |
| all, overlap precision | 1.00 | 0.89 | 0.58 | 0.50 |
| all, overlap recall | 0.58 | 0.93 | 0.61 | 0.82 |
| all, overlap f1 | 0.74 | 0.91 | 0.60 | 0.62 |

### heldout: overall F1 by language (overlap)

| | SHOJI rules | SHOJI rules + ML | Presidio (default) | Presidio (India recognizers on) |
| --- | ---: | ---: | ---: | ---: |
| en | 0.71 | 0.95 | 0.72 | 0.75 |
| hinglish | 0.76 | 0.87 | 0.47 | 0.46 |
| hi | 0.80 | 0.77 | 0.27 | 0.58 |

### heldout: type-blind (would it be hidden at all?)

| | SHOJI rules | SHOJI rules + ML | Presidio (default) | Presidio (India recognizers on) |
| --- | ---: | ---: | ---: | ---: |
| hidden, AADHAAR | 1.00 | 1.00 | 0.44 | 1.00 |
| hidden, PAN | 1.00 | 1.00 | 0.06 | 1.00 |
| hidden, GSTIN | 1.00 | 1.00 | 0.00 | 0.97 |
| hidden, IFSC | 1.00 | 1.00 | 0.06 | 0.25 |
| hidden, UPI_ID | 1.00 | 1.00 | 0.46 | 0.48 |
| hidden, PHONE | 1.00 | 1.00 | 1.00 | 1.00 |
| hidden, EMAIL | 1.00 | 1.00 | 1.00 | 1.00 |
| hidden, CARD_NUMBER | 1.00 | 1.00 | 0.95 | 0.94 |
| hidden, IP_ADDRESS | 1.00 | 1.00 | 1.00 | 1.00 |
| hidden, PERSON | 0.00 | 0.93 | 0.89 | 0.95 |
| hidden, ADDRESS | 0.00 | 0.55 | 1.00 | 0.83 |
| hidden, ORG | 0.00 | 1.00 | 0.19 | 0.98 |
| **hidden, ALL** | 0.58 | 0.95 | 0.72 | 0.91 |
| decoys flagged, NAME_WORD | 0.00 | 0.00 | 0.33 | 0.33 |
| decoys flagged, NON_CARD | 0.00 | 0.00 | 1.00 | 0.24 |
| decoys flagged, NON_MOBILE | 0.00 | 0.00 | 1.00 | 0.97 |
| decoys flagged, ORDER_ID | 0.00 | 0.00 | 1.00 | 0.52 |
| decoys flagged, PLACE | 0.00 | 0.27 | 0.94 | 1.00 |
| **decoys flagged, ALL** | 0.00 | 0.07 | 0.82 | 0.62 |

## dev: F1 per type (overlap match)

| | SHOJI rules | SHOJI rules + ML | Presidio (default) | Presidio (India recognizers on) |
| --- | ---: | ---: | ---: | ---: |
| AADHAAR | 1.00 | 1.00 | 0.00 | 0.96 |
| PAN | 1.00 | 1.00 | 0.00 | 1.00 |
| GSTIN | 1.00 | 1.00 | 0.00 | 0.98 |
| IFSC | 1.00 | 1.00 | 0.00 | 0.00 |
| UPI_ID | 1.00 | 1.00 | 0.00 | 0.00 |
| PHONE | 1.00 | 1.00 | 0.88 | 0.89 |
| EMAIL | 1.00 | 1.00 | 1.00 | 1.00 |
| CARD_NUMBER | 1.00 | 1.00 | 0.79 | 0.79 |
| IP_ADDRESS | 1.00 | 1.00 | 1.00 | 1.00 |
| PERSON | 0.00 | 0.78 | 0.51 | 0.51 |
| ADDRESS | 0.00 | 0.73 | 0.47 | 0.47 |
| ORG | 0.00 | 0.83 | 0.00 | 0.22 |
| **ALL** | 0.74 | 0.91 | 0.56 | 0.60 |
| all, exact precision | 1.00 | 0.85 | 0.42 | 0.40 |
| all, exact recall | 0.59 | 0.90 | 0.46 | 0.67 |
| all, exact f1 | 0.74 | 0.88 | 0.44 | 0.50 |
| all, overlap precision | 1.00 | 0.88 | 0.54 | 0.48 |
| all, overlap recall | 0.59 | 0.93 | 0.58 | 0.80 |
| all, overlap f1 | 0.74 | 0.91 | 0.56 | 0.60 |

### dev: overall F1 by language (overlap)

| | SHOJI rules | SHOJI rules + ML | Presidio (default) | Presidio (India recognizers on) |
| --- | ---: | ---: | ---: | ---: |
| en | 0.77 | 0.95 | 0.67 | 0.70 |
| hinglish | 0.73 | 0.84 | 0.38 | 0.41 |
| hi | 0.51 | 0.60 | 0.35 | 0.55 |

### dev: type-blind (would it be hidden at all?)

| | SHOJI rules | SHOJI rules + ML | Presidio (default) | Presidio (India recognizers on) |
| --- | ---: | ---: | ---: | ---: |
| hidden, AADHAAR | 1.00 | 1.00 | 0.69 | 1.00 |
| hidden, PAN | 1.00 | 1.00 | 0.07 | 1.00 |
| hidden, GSTIN | 1.00 | 1.00 | 0.00 | 0.95 |
| hidden, IFSC | 1.00 | 1.00 | 0.09 | 0.15 |
| hidden, UPI_ID | 1.00 | 1.00 | 0.42 | 0.47 |
| hidden, PHONE | 1.00 | 1.00 | 1.00 | 1.00 |
| hidden, EMAIL | 1.00 | 1.00 | 1.00 | 1.00 |
| hidden, CARD_NUMBER | 1.00 | 1.00 | 0.86 | 0.86 |
| hidden, IP_ADDRESS | 1.00 | 1.00 | 1.00 | 1.00 |
| hidden, PERSON | 0.00 | 0.90 | 0.79 | 0.89 |
| hidden, ADDRESS | 0.00 | 0.61 | 1.00 | 0.87 |
| hidden, ORG | 0.00 | 0.96 | 0.11 | 0.98 |
| **hidden, ALL** | 0.59 | 0.93 | 0.70 | 0.89 |
| decoys flagged, NAME_WORD | 0.00 | 0.00 | 0.81 | 0.81 |
| decoys flagged, NON_CARD | 0.00 | 0.00 | 1.00 | 0.38 |
| decoys flagged, NON_MOBILE | 0.00 | 0.00 | 1.00 | 0.81 |
| decoys flagged, ORDER_ID | 0.00 | 0.20 | 1.00 | 0.44 |
| decoys flagged, PLACE | 0.00 | 0.09 | 1.00 | 1.00 |
| **decoys flagged, ALL** | 0.00 | 0.07 | 0.95 | 0.69 |

## Cost

| | SHOJI rules | SHOJI rules + ML | Presidio (default) | Presidio (India recognizers on) |
| --- | ---: | ---: | ---: | ---: |
| score threshold | shipped | shipped | 0.0 | 0.1 |
| ms per text, median | 0.02 | 56.7 | 2.38 | 2.3 |
| ms per text, p95 | 0.03 | 81.08 | 3.39 | 3.1 |
| peak memory, MB | 62 | 2243 | 1090 | 1080 |
| load time, s | 0.3 | 13.2 | 3.7 | 2.8 |

## Notes

- Presidio labels are mapped to SHOJI's; Presidio has no IFSC or UPI recognizer, so
  those rows are SHOJI-only. `LOCATION` is scored as `ADDRESS`: Presidio tags places,
  not whole postal addresses, which is why the overlap match is the headline.
- Presidio thresholds were picked on `dev` from 0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9; SHOJI keeps its shipped defaults.
- The test set is generated by this repo, so it is cleaner and narrower than real
  text. It measures the formats and contexts listed in `results/testset.md`, nothing
  more.
- Machine: Apple M3, Python 3.12.5, presidio-analyzer 2.2.366, spaCy 3.8.21, gliner 0.2.30.
