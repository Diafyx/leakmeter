# leakmeter v0.1 design

Status: accepted on 13 Dec 2026.

## 1. What it does

leakmeter answers one question about a C function: how many bits of a secret can someone
learn from what the function shows them?

Example: a login that says "no such user" or "wrong password" has 3 possible outcomes, so one
call leaks up to log2(3) = 1.58 bits. With one generic error there are 2 outcomes, so 1 bit.

**Bits leaked = log2(number of different outcomes the secret can cause).**

This is the most that one call can leak when the output depends only on the secret and a fixed
attacker input. Repeated calls can leak more. Every report says so.

## 2. Scope

| In v0.1 | Not in v0.1 |
|---|---|
| C functions | Other languages |
| One call at a time | Many calls, attackers who adapt |
| Several fixed attacker inputs, highest result reported | Proof of the worst attacker input |
| Return value or error code, output text, output length, loop count | Real clock time, cache, power |
| Loops with a known upper bound | Unbounded loops |
| Code whose full source is available, or stubbed | Network, files, threads |

## 3. What we know works

From the tests in `tests/test_cases.py` (CBMC 6.11.0, Ganak 2.10.1, ApproxMC 4.4.2):

- All 17 measured cases gave the expected answer, 16 of them proven.
- All 4 functions that must be refused were refused.
- A 16-digit card mask was too slow for an exact count. ApproxMC estimated 13.36 bits. The true
  value is 13.29.
- The proof that the output depends only on the secret also ran out of time on that case.

Not tested yet: adding loop counters automatically, the MCP server, the Docker image, macOS.

## 4. How a measurement works

1. **Claude reads the function** and picks the secret, the attacker inputs and the observables.
   It shows them to the user, because a wrong choice here makes every later number wrong.
2. **Claude writes a harness**, a small C file that calls the function (section 5).
3. **leakmeter checks that counting will be valid.** CBMC must prove:
   - no memory errors or other undefined behaviour that it checks for
   - every loop finishes within the bound
   - every called function has source code
   - the function returns for every valid secret
   - the same secret always gives the same output
   - at least one secret is valid
4. **CBMC writes the function as a logic formula.** leakmeter marks the formula variables that
   hold the observables.
5. **Ganak counts the outcomes exactly.** If it runs out of time, ApproxMC gives an estimate.
6. **A compiled test program checks the result** by trying every secret, when the secret is 16
   bits or smaller. It runs only after the user agrees (section 8). Each secret runs in a new
   process. If the program crashes, or its count doesn't fit the result, leakmeter refuses.
7. **leakmeter writes the report.**

If a check in step 3 fails, leakmeter gives no number. It says what failed and what to fix.

Step 3 must keep CBMC's standard checks on. With them off, CBMC accepts a call to a function it
has no source for, and a leak through that function is missed. `tests/cases/traps.c` covers this.

CBMC leaves some behaviour out without a warning. A count could then be too low, so leakmeter
checks for each of these itself and refuses the function:

| Left out by CBMC | What leakmeter does |
|---|---|
| secrets that make the code call `exit`, `_Exit`, `abort`, `pthread_exit` or `thrd_exit` | CBMC must prove that the call can't happen |
| secrets that lead to an endless loop such as `while (1);` | it counts as going past the loop bound |
| secrets skipped by `__CPROVER_assume` in the user's code | CBMC must prove that it skips none |
| assembly code | refused if the function can reach it. Empty assembly, which only holds back the compiler, is fine |

For the "same secret, same output" proof, the function runs twice on one secret. All global and
static variables are set again before the second run. So the proof also fails if the output
depends on a variable with no definition, or on a random number that the first run stored.

The count is for the first call after the program starts, and it assumes that memory never runs
out. The safety proof does cover the case where `malloc` fails.

## 5. The harness

A harness includes the user's source file, so it can also reach `static` functions. It defines:

| Name | Meaning |
|---|---|
| `lm_secret_t` | the type that holds the secret |
| `LM_OBS_BYTES` | how many bytes the attacker sees |
| `lm_valid(const lm_secret_t *)` | which secret values are possible |
| `lm_observe(const lm_secret_t *, uint8_t *obs)` | runs the function and fills in what the attacker sees |

All four must be in the harness file itself, so leakmeter can say at once what is missing.
`LM_OBS_BYTES` must be a plain number from 1 to 1024, because the count needs one variable for each
byte. The secret can't be an array type, but it can be a struct that holds an array.

The secret can't contain a `_Bool`, because CBMC also tries the values 2 to 255 for it and counts
too much. Use `unsigned char` and accept only 0 and 1 in `lm_valid`.

The harness can be in a folder with any name. Its own file name can't contain `"`, `??` or a line
break, because C can't include such a file.

Harnesses live in the user's repo under `.leakmeter/`, so they can be reviewed like other code.
`.leakmeter/leakmeter.toml` lists each target: harness, loop bound, attacker inputs, optional limit.

**Loop count.** leakmeter never edits the user's files. It makes a temporary copy and adds a
counter to each loop body, using a real C parser. Loops made with `goto` are not counted, and the
report says so. The count is a stand-in for time. It comes from the source code, so a compiler
could still turn constant-time source into code that is not constant-time.

## 6. Labels

| Label | When |
|---|---|
| **proven** | Ganak gave an exact count with `--prob 0`, and every check in step 3 passed |
| **estimated** | ApproxMC was used, or the "same secret, same output" proof ran out of time |
| **refused** | A check failed. No number is given |

- "Proven" covers the function for the attacker inputs tried, with the stated value ranges and
  loop bound. It trusts CBMC, Ganak and the harness.
- An estimate always shows its range and confidence. leakmeter aims for 99% confidence over the
  whole report, so with k attacker inputs each estimate uses a delta of 0.01 / k.
- If the "same secret, same output" proof ran out of time, something else may cause some of the
  outcomes. The secret alone may then cause fewer, so the range starts at 1.
- If any attacker input is refused, the whole measurement is refused.
- If an engine gives an incomplete answer, or both counters run out of time, that is an error.
  There is no number.

## 7. The parts

```
leakmeter/
  .claude-plugin/marketplace.json     the repo is its own plugin marketplace
  plugins/leakmeter/                  the plugin users install
    .claude-plugin/plugin.json
    .mcp.json                         starts the server
    skills/measure/SKILL.md           /leakmeter:measure
    skills/compare/SKILL.md           /leakmeter:compare
  src/leakmeter/                      the Python package on PyPI
    engines.py                        find, download and run CBMC, Ganak, ApproxMC
    harness.py                        build the check, count and test programs
    ticks.py                          add loop counters to a copy of the source
    measure.py                        the steps in section 4
    report.py                         text and JSON reports
    server.py                         MCP server
    cli.py                            the leakmeter command
  tests/
  docker/Dockerfile
  docs/
```

All logic is in the Python package. The server and the command line are thin layers over it, so
Claude, CI and a person at a terminal all get the same answer.

### MCP tools

| Tool | Input | Output |
|---|---|---|
| `setup_status` | none | which engines were found, versions, how to get the rest |
| `measure` | harness, loop bound, attacker inputs, time limit | bits, count, label, checks, assumptions, log path |
| `compare` | two harnesses, before and after | both results and the change in bits |
| `examples` | harness, how many | secrets that give different outcomes, replayed on the real code |

### Command line

`leakmeter setup`, `leakmeter measure`, `leakmeter compare`, `leakmeter check` (for CI) and
`leakmeter serve` (starts the MCP server).

`leakmeter measure` ends with exit code 0 if it measured, 1 on an error, 2 if the command line is
wrong and 3 if it refused. Its JSON always has the same keys. A key without a value is `null`, and
there is no number unless the exit code is 0. `--allow-run` can't be shortened, so nobody agrees
to run code by accident.

### Starting the server

The plugin starts the MCP server with `uvx`, which fetches the exact leakmeter version from PyPI
and runs it. Users need `uv` installed. If it is missing, the server can't start, so the README
and the skills must say how to install it. This route is not tested yet.

### Engines

leakmeter looks for engines in this order:

1. a path the user set
2. engines already installed
3. copies it downloaded earlier, with the user's agreement
4. the Docker image

Only the exact versions leakmeter was tested with are accepted. Ganak and ApproxMC print the commit
they were built from instead of a version, so they are recognised by the commit of their release.
An unusable engine on the system path is skipped. An unusable path set by the user is an error.

Downloads come from each project's GitHub releases. The version and SHA-256 are fixed in our code.
Only the one program leakmeter needs is taken out of each file, and it is kept only if it runs.
They are kept in `LEAKMETER_HOME`, or in `~/.local/share/leakmeter` if that is not set. The plugin
sets `LEAKMETER_HOME` to `${CLAUDE_PLUGIN_DATA}`, which survives plugin updates.

| System | v0.1 plan |
|---|---|
| Linux x86-64 | native, tested in CI. CBMC needs glibc 2.38 or newer, for example Ubuntu 24.04 |
| Windows | through WSL or Docker |
| macOS | Docker. CBMC's GitHub release has no macOS file, so native needs more work |

## 8. Safety

- **Ask before running user code.** The server asks the user directly through an MCP prompt, so
  Claude can't approve it on the user's behalf. It asks once per function, and again if the
  harness changes. If the client can't show the prompt, the test run is skipped and the report
  says so.
- **Limits.** The test program is stopped when its time is up. Each process gets 1 GiB of memory,
  can't write data to files, and sees no environment variables. What it prints is thrown away.
  This is not a full sandbox. The Docker route runs with no network.
- **When the test run says nothing.** If the user doesn't agree, the secret is larger than 16 bits
  or the time is up, the result stays and says why the code was not checked this way.
- **Made-up secrets only.** leakmeter never reads real credentials.
- **No shell strings.** Engines start with argument lists, so odd file names can't run commands.
- **Nothing is sent out** by leakmeter, apart from engine downloads the user agreed to.

## 9. Reports

The first line is for any developer. Details follow for experts. This is the plan for the plugin.
`leakmeter measure` prints the numbers and the assumptions, without the plain first line.

```
login() tells an attacker whether an account exists.

  Leak        1.58 bits per call (3 outcomes), proven
  After fix   1.00 bits per call (2 outcomes), proven

  Attacker inputs tried   1 (a different input could leak more)
  Secret                  account exists (yes or no), 8-bit password
  Attacker sees           error code
  Loop bound              20, proven to be enough
  Checked by running      all 512 secrets, same answer
  Engine logs             .leakmeter/out/login/
```

Claude writes the first line from the example secrets. leakmeter itself writes all the numbers.

## 10. CI

`.leakmeter/baseline.json` stores the last accepted result for each target. `leakmeter check`
measures the pull request and compares it with the baseline on the target branch.

| Result | CI |
|---|---|
| Leak is the same or smaller | pass |
| Leak grew, both counts exact | fail |
| At least one estimate, and the ranges don't overlap upwards | fail |
| At least one estimate, and the ranges overlap | pass with a warning |
| Above the limit set for that target | fail |
| Refused, when it was measured before | fail |

CI has no person to ask, so the test program runs only with the `--allow-run` flag.

## 11. Tests

- 17 functions with a known answer, and 4 that must be refused, are tests in `tests/test_cases.py`.
- Exact counts are compared with trying every secret, wherever the secret is small enough.
- ApproxMC results must fall in their stated range of the known answer.
- Loop counters: the changed copy must give the same outputs as the original.
- One full run through the MCP server, and `claude plugin validate --strict` on the plugin.

## 12. Milestones

| Milestone | Contents | Done when |
|---|---|---|
| M1 Core | package, engines, harness, measure, labels | all 21 known answer cases in `tests/test_cases.py` pass in CI |
| M2 Observables | loop counters, text and length helpers, several attacker inputs, examples | an unedited early-exit compare gives 4.09 bits |
| M3 Plugin | MCP server, skills, user prompt, reports | a new user can install it and measure the login example |
| M4 CI and release | check command, baseline, Docker image, docs, PyPI | v0.1.0 is tagged and installable |

`PRIOR_ART.md` is checked again before the v0.1.0 release.

## 13. Risks

| Risk | What we do |
|---|---|
| Claude picks the wrong secret or observable | show the choice first, keep harnesses in the repo for review |
| Exact counting is too slow on real code | labelled estimates, time limits, advice on shrinking the problem |
| The "same secret, same output" proof is slow with large divisions | open problem. Until solved, such results stay "estimated" |
| Users read "1 bit" as "safe" | reports explain that repeated calls can add up |
| Engine licences | all three are downloaded, not copied into our package. The Docker image must carry their licence texts. CBMC's licence also asks for a credit line in advertising |

## 14. After v0.1

- Likely: exact answers for large outputs, by proving an upper limit and then reaching it with real runs.
- Likely: prove the worst case over all attacker inputs.
- Idea: Rust through Kani, Java through JBMC.
