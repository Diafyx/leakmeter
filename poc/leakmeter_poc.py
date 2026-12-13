#!/usr/bin/env python3
"""Proof of concept: count how many different outputs a secret can cause in C code.

Steps for each case:
  1. CBMC proves the count will be valid: no memory errors or other undefined
     behaviour it checks for, loops fully unrolled, output decided by the secret alone.
     If the last proof runs out of time, the report says so.
  2. CBMC writes the function as a SAT formula.
  3. Ganak counts the distinct observable values exactly (--prob 0).
  4. ApproxMC estimates the same count. It is a cross-check, and the fallback
     when Ganak runs out of time.
  5. For secrets of 16 bits or fewer, a compiled program tries every secret.

Bits leaked = log2(count).

Labels: "proven" needs an exact count and every proof in step 1.
Anything else is "estimated".
"""
import math
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CASES = ROOT / "poc" / "cases"
CBMC = ROOT / ".tools/cbmc/usr/bin/cbmc"
GANAK = ROOT / ".tools/ganak/ganak"
APPROXMC = ROOT / ".tools/approxmc/approxmc"
EPSILON, DELTA = 0.8, 0.01
TIMEOUT = 60
# ApproxMC is the last resort, so a slow machine gets more time to finish it.
APPROXMC_TIMEOUT = 300


class Refused(Exception):
    """The result could be wrong, so no number is given."""


class TimedOut(Exception):
    """An engine ran out of time."""


def run(cmd, ok=(0,), timeout=TIMEOUT):
    try:
        p = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise TimedOut(f"{Path(str(cmd[0])).name} ran longer than {timeout} s")
    if p.returncode not in ok:
        raise RuntimeError(f"{Path(str(cmd[0])).name} exit {p.returncode}\n{p.stdout[-1500:]}{p.stderr[-1500:]}")
    return p


def harness(case, body):
    return (f'#include "{CASES / case["file"]}"\n'
            "lm_secret_t nondet_lm_secret(void);\nunsigned char nondet_lm_byte(void);\n"
            "int main(void) {\n"
            "  lm_secret_t s = nondet_lm_secret();\n"
            "  __CPROVER_assume(lm_valid(&s));\n"
            f"{body}  return 0;\n}}\n")


def prove(case, work, body, *flags):
    """Ask CBMC to prove every check in a harness. Refuse the case if one fails."""
    src = work / "check.c"
    src.write_text(harness(case, body))
    p = run([CBMC, src, *case["defs"], "--unwind", case["unwind"], *flags], ok=(0, 10))
    if p.returncode == 10:
        why = sorted({re.sub(r"^\[.*?\] (line \d+ )?", "", l).rsplit(":", 1)[0]
                      for l in p.stdout.splitlines() if l.endswith(": FAILURE")})
        raise Refused("; ".join(why))


def check_valid(case, work):
    """Step 1. Return True if the output is proven to depend on the secret alone."""
    n = case["obs"]
    prove(case, work, f"  unsigned char a[{n}];\n  lm_observe(&s, a);\n", "--unwinding-assertions")
    # Run the function twice on one secret. Both outputs must match.
    body = f"  unsigned char a[{n}], b[{n}];\n  lm_observe(&s, a);\n  lm_observe(&s, b);\n"
    body += "".join(f'  __CPROVER_assert(a[{i}] == b[{i}], "same secret, same output");\n' for i in range(n))
    try:
        prove(case, work, body, "--no-standard-checks")
    except TimedOut:
        return False
    return True


def make_formula(case, work):
    """Step 2. Return (number of variables, clauses, literals of the observable)."""
    n = case["obs"]
    body = f"  unsigned char o[{n}];\n  lm_observe(&s, o);\n"
    for i in range(n):
        body += f"  unsigned char lm_o{i} = nondet_lm_byte();\n  __CPROVER_assume(lm_o{i} == o[{i}]);\n"
    body += '  __CPROVER_assert(0, "end reached");\n'
    src, cnf = work / "count.c", work / "cbmc.cnf"
    src.write_text(harness(case, body))
    run([CBMC, src, *case["defs"], "--unwind", case["unwind"], "--no-standard-checks",
         "--dimacs", "--outfile", cnf], ok=(0, 10))

    header, clauses, maps = None, [], {}
    for line in cnf.read_text().splitlines():
        if line.startswith("p cnf"):
            header = line.split()
        elif line.startswith("c "):
            m = re.match(r"c main::1::lm_o(\d+)!0@1#(\d+) (.+)", line)
            if m:
                i, version = int(m[1]), int(m[2])
                if version >= maps.get(i, (0,))[0]:
                    maps[i] = (version, m[3].split())
        elif line.strip():
            clauses.append(line)
    if header is None or len(clauses) != int(header[3]):
        raise RuntimeError("CBMC wrote an incomplete formula")
    if sorted(maps) != list(range(n)) or any(len(bits) != 8 for _, bits in maps.values()):
        raise RuntimeError("CBMC did not map every observable bit")
    lits = [b for _, bits in maps.values() for b in bits if b not in ("TRUE", "FALSE")]
    return int(header[2]), clauses, sorted({abs(int(b)) for b in lits})


def count(nvars, clauses, show, work):
    """Steps 3 and 4. Return (exact count or None, estimated count)."""
    cnf = work / "projected.cnf"
    cnf.write_text("\n".join(["c t pmc", f"p cnf {nvars} {len(clauses)}", *clauses,
                              "c p show " + " ".join(map(str, show + [0]))]) + "\n")
    exact = None
    try:
        g = run([GANAK, "--mode", "0", "--prob", "0", cnf], ok=(0, 10, 20)).stdout
        m = re.search(r"^c s exact arb int (\d+)", g, re.M)
        if not m:
            raise RuntimeError("no exact count from Ganak:\n" + g[-1500:])
        exact = int(m[1])
    except TimedOut:
        pass
    a = run([APPROXMC, "--epsilon", EPSILON, "--delta", DELTA, cnf],
            ok=(0, 10, 20), timeout=APPROXMC_TIMEOUT).stdout
    e = re.search(r"^s mc (\d+)", a, re.M)
    if not e:
        raise RuntimeError("no estimate from ApproxMC:\n" + a[-1500:])
    return exact, int(e[1])


def brute_force(case, work):
    """Step 5. Try every secret. Returns None if the secret is too large."""
    src, exe = work / "oracle.c", work / "oracle"
    src.write_text(f'#include "{CASES / case["file"]}"\n#include <stdio.h>\n#include <string.h>\n'
                   "int main(void) {\n"
                   "  enum { SIZE = sizeof(lm_secret_t) };\n"
                   "  if (SIZE > 2) return 3;\n"
                   "  for (uint32_t v = 0; v < (SIZE == 1 ? 256u : 65536u); v++) {\n"
                   "    uint8_t raw[SIZE] = {0};\n"
                   "    raw[0] = (uint8_t)v;\n"
                   "    raw[SIZE - 1] |= (uint8_t)(v >> 8);\n"
                   "    lm_secret_t s; memcpy(&s, raw, sizeof s);\n"
                   "    if (!lm_valid(&s)) continue;\n"
                   f"    uint8_t o[{case['obs']}]; lm_observe(&s, o);\n"
                   "    for (unsigned i = 0; i < sizeof o; i++) printf(\"%02x\", o[i]);\n"
                   "    putchar('\\n');\n  }\n  return 0;\n}\n")
    run(["gcc", "-std=c11", "-O1", "-Wall", "-Wextra", "-Werror", *case["defs"], src, "-o", exe])
    p = run([exe], ok=(0, 3))
    return None if p.returncode == 3 else len(set(p.stdout.split()))


def measure(case):
    with tempfile.TemporaryDirectory(dir=ROOT / ".tools") as tmp:
        work = Path(tmp)
        sure = check_valid(case, work)
        exact, approx = count(*make_formula(case, work), work)
        return exact, approx, brute_force(case, work), sure


def case(name, file, want, *defs, obs=1, unwind=20):
    return dict(name=name, file=file, want=want, defs=[f"-D{d}" for d in defs], obs=obs, unwind=unwind)


SMALL_MASK = ("DIGITS=4", "SHOWN=2", "LIMIT=10000")
MEASURE = [
    case("secret == 42", "basic.c", 2, "LM_FN=is_42"),
    case("secret & 0x0F", "basic.c", 16, "LM_FN=low_4"),
    case("return secret", "basic.c", 256, "LM_FN=identity"),
    case("return 0", "basic.c", 1, "LM_FN=constant"),
    case("login, distinct errors", "login.c", 3),
    case("login, one generic error", "login.c", 2, "GENERIC_ERROR"),
    case("compare 2 bytes, early exit", "compare.c", 3, "N=2", obs=2),
    case("compare 2 bytes, constant time", "compare.c", 2, "N=2", "CONSTANT_TIME", obs=2),
    case("compare 16 bytes, early exit", "compare.c", 17, obs=2),
    case("compare 16 bytes, constant time", "compare.c", 2, "CONSTANT_TIME", obs=2),
    case("mask 4 digits, show 2", "mask.c", 100, *SMALL_MASK, obs=4),
    case("mask 16 digits, show 4", "mask.c", 10000, obs=16),
    case("hidden number, length shows", "length.c", 3),
]
ATTACKER = [case(f"query, attacker sends {m}", "basic.c", w, "LM_FN=query", f"LM_PUB={m}")
            for m, w in (("0x00", 1), ("0x01", 2), ("0x0F", 16), ("0xFF", 256))]
TRAPS = [
    case("reads unset memory", "traps.c", None, "LM_FN=uninitialised"),
    case("reads out of bounds", "traps.c", None, "LM_FN=out_of_bounds"),
    case("loop bound too low", "traps.c", None, "LM_FN=long_loop"),
    case("helper source is missing", "traps.c", None, "LM_FN=missing_helper"),
]


def main():
    bad = 0
    low, high = 1 / (1 + EPSILON), 1 + EPSILON
    print(f"{'case':<34}{'want':>6}{'exact':>7}{'brute':>7}{'approx':>8}{'bits':>8}{'sec':>7}  label")
    for c in MEASURE + ATTACKER:
        start = time.time()
        try:
            exact, approx, brute, sure = measure(c)
        except (Refused, TimedOut, RuntimeError) as e:
            bad += 1
            print(f"{c['name']:<34}{c['want']:>6}  FAIL: {e}")
            continue
        good = (exact in (None, c["want"]) and brute in (None, c["want"])
                and c["want"] * low <= approx <= c["want"] * high)
        bad += not good
        label = "proven" if exact is not None and sure else "estimated"
        if exact is None:
            label += f", {1 - DELTA:.0%} sure of {math.log2(approx * low):.2f} to {math.log2(approx * high):.2f} bits"
        if not sure:
            label += "; 'depends only on the secret' NOT proven (out of time)"
        print(f"{c['name']:<34}{c['want']:>6}{exact or '-':>7}{brute or '-':>7}{approx:>8}"
              f"{math.log2(exact or approx):>8.2f}{time.time() - start:>7.1f}  {label}{'' if good else '  FAIL'}")
    print("\nFunctions that must be refused:")
    for c in TRAPS:
        try:
            print(f"{c['name']:<34}FAIL: gave {measure(c)[0]}")
            bad += 1
        except Refused as e:
            print(f"{c['name']:<34}refused, ok: {e}")
        except (TimedOut, RuntimeError) as e:
            print(f"{c['name']:<34}FAIL: {e}")
            bad += 1
    print(f"\n{'ALL PASSED' if not bad else f'{bad} FAILED'}")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
