# Proof of concept

This shows that the core idea works: CBMC turns a C function into a logic formula, and a model counter counts how many different outcomes the secret can cause. It is not the real tool. The plan for that is in [docs/DESIGN.md](../docs/DESIGN.md).

## Run it

You need Linux x86-64 (WSL works), Python 3.10 or newer, `gcc`, `curl` and `dpkg`.

```bash
bash poc/setup_engines.sh
python3 poc/leakmeter_poc.py
```

The first command downloads CBMC, Ganak and ApproxMC into `.tools/` and checks their SHA-256 sums. The second takes about 3 minutes, most of it on one hard case.

## What it checks

- **17 functions with a known answer.** The exact count must match it. If the secret is 16 bits or smaller, a compiled program also tries every secret and must agree.
- **4 functions it must refuse**, because the number would be wrong: one reads memory that was never set, one reads out of bounds, one has a loop longer than the bound, and one calls a helper whose source is missing.

## What it can't do yet

- For the 16-digit card mask, the exact count runs out of time. The result is an estimate and is labelled that way.
- The loop counters in `cases/compare.c` are written by hand.
- Each measurement uses one fixed attacker input.
