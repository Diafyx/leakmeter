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

Pre-alpha. There is nothing to install yet. The numbers above come from the [proof of concept](poc/README.md). The plan for the first release is in the [design](docs/DESIGN.md), and [PRIOR_ART.md](PRIOR_ART.md) lists related work. Work is tracked in the [milestones](https://github.com/Diafyx/leakmeter/milestones).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). To report a security issue, see [SECURITY.md](SECURITY.md).

## License

leakmeter is licensed under the [Apache License, Version 2.0](LICENSE).
