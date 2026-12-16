---
name: systematic-debugging
description: "4-phase root cause debugging: understand bugs before fixing."
version: 1.0.0
---

# Systematic Debugging

Core principle: find root cause before fixing. Symptom fixes mask bugs.

## Phases

1. **Reproduce**: exact command/steps, full error text. No repro, no fix.
2. **Isolate**: smallest failing case. Read the code path, check recent changes.
3. **Hypothesis**: one specific cause. Test it with the smallest check.
4. **Fix + verify**: minimal fix, re-run repro, run related tests.

## Pitfalls

- Changing code before reproducing = guessing.
- Multiple changes at once = unknown which fixed it.
