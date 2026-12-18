# Latency added by the proxy

Written by `python eval/latency.py` on 2026-12-18: 300
held-out prompts, each sent once non-streaming and once streaming, one at a time,
to a mock upstream on localhost that answers instantly. Milliseconds.

| setup | p50 | p95 | overhead p50 | first token p50 | first token p95 | SHOJI redaction p50 | p95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| direct | 0.3 | 0.3 | - | 0.3 | 0.3 | - | - |
| proxy, pass-through | 0.7 | 0.8 | +0.4 | 0.8 | 0.9 | - | - |
| proxy, rules | 0.8 | 0.9 | +0.5 | 0.8 | 1.0 | 0.04 | 0.05 |
| proxy, rules + ML | 59.8 | 86.3 | +59.5 | 60.2 | 78.0 | 58.65 | 79.07 |

Overhead = the setup's p50 minus the direct p50. The mock echoes the prompt, so
every placeholder the proxy issues comes back and is restored; streamed replies
arrive in 16-character chunks. `SHOJI redaction` is detection plus redaction of
the request, from SHOJI's own request records. A real provider adds its own time
(often 300 ms or more) on top, which these numbers leave out.

Machine: arm64 Darwin, Python 3.12.5.
