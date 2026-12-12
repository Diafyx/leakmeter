# Security policy

## Supported versions

leakmeter has no release yet. Until 0.1.0 is out, fixes go to the `main` branch only.

After that, only the latest release gets security fixes. Older releases do not get fixes, so please upgrade.

## Reporting a vulnerability

Please do not report security issues in public issues, pull requests or discussions.

Report them privately through GitHub: <https://github.com/Diafyx/leakmeter/security/advisories/new>. Only the maintainers can see the report.

Please include:

- What the issue is and what an attacker could do with it.
- The leakmeter version or commit, your OS, and the Python version.
- Steps or code that show the issue. Use made-up secrets, never real ones.

## What happens next

- We aim to reply within 7 days to confirm we got the report.
- We work on a fix in a private advisory and keep you updated there.
- When the fix is released, we publish the advisory. We credit you unless you ask us not to.

## What counts

leakmeter runs proof engines, and it can compile and run the code you measure. These are in scope:

- Running a user's code without the approval leakmeter promises to ask for.
- A crafted source file, harness or config that makes leakmeter run other commands.
- Engine downloads that are used without passing their checksum check.

A result that is wrong, such as a "proven" count that is too low, is a serious bug but not a secret. Please open a normal [bug report](https://github.com/Diafyx/leakmeter/issues/new/choose).

If you used leakmeter to find a leak in someone else's project, report it to that project, not here.
