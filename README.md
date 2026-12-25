# leakmeter

Measure how many bits of a secret a C function leaks. A Claude Code plugin.

A login that answers "no such user" or "wrong password" tells an attacker whether an account exists. leakmeter puts a number on leaks like that:

| Function | Outcomes an attacker can see | Leak per call |
| --- | --- | --- |
| Login with distinct errors | 3 | 1.58 bits |
| Login with one generic error | 2 | 1 bit |
| 16-byte compare that stops at the first wrong byte | 17 | 4.09 bits |
| The same compare in constant time | 2 | 1 bit |

The number is log2 of how many different outcomes the secret can cause. The goal is to count them with proof engines ([CBMC](https://github.com/diffblue/cbmc) and [Ganak](https://github.com/meelgroup/ganak)) where possible, and to label every estimate as an estimate.

## Status

Pre-alpha. There is no release yet, but you can try the command from a clone. The numbers above are checked by the [known answer tests](tests/test_cases.py). The plan for the first release is in the [design](docs/DESIGN.md), and [PRIOR_ART.md](PRIOR_ART.md) lists related work. Work is tracked in the [milestones](https://github.com/Diafyx/leakmeter/milestones).

## Try it

This needs Linux on x86-64 with glibc 2.38 or newer (for example Ubuntu 24.04, also in WSL), `gcc` and [uv](https://docs.astral.sh/uv/). In a clone of this repo, run:

```
uv run leakmeter setup
uv run leakmeter measure examples/login/harness.c
```

`setup` shows which engines are missing and asks before it downloads them. `measure` prints:

```
Leak                   1.58 bits per call (3 outcomes), proven
Harness                examples/login/harness.c
Attacker inputs tried  1, set in the harness
Attacker sees          1 byte
Loop bound             20, proven to be enough
Checked by running     no. Add --allow-run to let leakmeter compile and run this code

- The attacker input is fixed in the harness. A different input could leak more.
- This is for one call, the first after the program starts. Repeated calls can leak more.
- The secrets are the values that lm_valid accepts.
- The attacker sees only what lm_observe writes. Real time, cache and power are not measured.
```

Add `-D GENERIC_ERROR` to measure the version with one generic error. It leaks 1 bit.

To measure your own function, write a harness: a small C file that says what is secret and what an attacker sees. [examples/login/harness.c](examples/login/harness.c) shows every part, and the [design](docs/DESIGN.md#5-the-harness) explains the rules.

| Option | Meaning |
| --- | --- |
| `--loop-bound N` | How far loops are followed, 20 by default. A loop that runs 20 times needs 21. If it is too low, the measurement is refused |
| `-D NAME=VALUE` | Define a C macro. Can be used more than once |
| `--timeout SECONDS` | Time limit for each step, 60 by default. A final estimate gets at least 300 |
| `--allow-run` | Also compile the code and run it for every secret of up to 16 bits, to check the count. Time, memory and files are limited, but this is not a sandbox, so use it only for code you trust |
| `--json` | Print JSON for other programs |

| Exit code | Meaning |
| --- | --- |
| 0 | Measured. The label is `proven` or `estimated` |
| 1 | Error, for example a missing engine or a harness that can't be read. There is no number |
| 2 | The command line is wrong |
| 3 | Refused, because a number could be wrong. The reason is printed |

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). To report a security issue, see [SECURITY.md](SECURITY.md).

## License

leakmeter is licensed under the [Apache License, Version 2.0](LICENSE).
