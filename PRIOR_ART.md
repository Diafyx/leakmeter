# Prior art

Checked on 12 Dec 2026, before the project started. It will be checked again before v0.1.0.

## Claim

leakmeter is the first Claude plugin we could find that measures how many bits of a secret a
function leaks. It is not the first tool to measure leaked bits.

## Where we looked

Web search, GitHub repo and code search (including inside `SKILL.md` and `plugin.json` files),
the official MCP registry, PyPI and npm. These places don't cover private work or every repo, so
"none found" does not prove that none exists.

## Research this builds on

- ApproxFlow (VMCAI 2018), which counts outcomes with CBMC and ApproxMC:
  http://www.cs.toronto.edu/~meel/Papers/vmcai18.pdf
- Heusser and Malacaria, measuring information leaks with CBMC: https://arxiv.org/abs/1007.0918
- McFIL (USENIX Security 2023): https://arxiv.org/abs/2306.05633
- leakiEst and LeakWatch, research tools that estimate leakage

## Nearest agent skills

| Project | What it does | Difference |
|---|---|---|
| https://github.com/regenscheid/crypto-analysis-skills | Guidance for proving that code does not leak through timing | Yes or no answer, no count of bits |
| https://github.com/rainoftime/pl-skills | Guidance on information flow analysis | No engine, no count of bits |
