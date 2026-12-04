"""Capstone B: an Adelaide property finder.

Pipeline (chapter 15):

  criteria.toml
      |
  collect   sources/ (Domain developer API, or a CSV you export yourself)   [deterministic]
      |
  parse     price.py turns "Offers over $650k" into numbers                  [deterministic]
      |
  filter    hard rules: budget, beds, type, distance                         [deterministic]
      |
  judge     one cheap-model call PER LISTING, in parallel, for fuzzy          [LLM, parallel]
            must-haves ("north-facing backyard", "no major renovation")
      |
  score     weighted, explainable score                                      [deterministic]
      |
  report    markdown shortlist (+ optional LLM-written overview)             [deterministic + LLM]

This is a WORKFLOW (fixed steps, LLM calls at the fuzzy points), not an
autonomous agent. Workflows are cheaper, faster, testable and predictable;
reach for a free-roaming agent only when the steps can't be known in advance.
"""
