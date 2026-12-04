"""Capstone A: a personal Qantas Points reward-seat finder.

Architecture (see chapter 14 for the full walkthrough):

    watchlist.toml / plain-English question
            |                    |
            |            parse.py (LLM -> validated SearchRequest)
            v                    v
       sources/ (seats.aero partner API, or a JSON fixture offline)
            |
       store.py (SQLite: response cache, API call budget, "already alerted")
            |
       rank.py (deterministic filtering + sorting)
            |
     notify.py (terminal / phone push)        agent.py (conversational front end)

Deterministic code does the repetitive work (polling, caching, filtering,
de-duplicating); the LLM is used only where judgement or language is needed.
That split is the most important design lesson of the capstone.
"""
