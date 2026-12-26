---
title: SHOJI privacy firewall
emoji: 🛡️
colorFrom: blue
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
short_description: Redacts Indian personal data before it reaches an LLM
---

# SHOJI: privacy firewall for LLM apps (public demo)

A live demo of [SHOJI](https://github.com/Navodit-AI/SHOJI): it finds personal data in a
prompt (Aadhaar, PAN, GSTIN, IFSC, UPI IDs, Indian phone numbers, emails, cards, names,
addresses and organisations), replaces it with placeholders before anything is sent to an
LLM, and puts the real values back in the reply.

**Never paste real personal data here.** This is a shared server. Only the built-in
synthetic samples are sent to the LLM, rate-limited. To use SHOJI as a proxy for your own
app, run it locally: see the GitHub README.
