---
id: atomic-writes
source: POSIX rename(2) semantics
date: 2026-12-11
---
- Atomic writes work by writing to a temp file in the same folder, then renaming it over the target.
- A crash during the rename leaves either the old file or the new file, never a half-written one.
- The temp file must be on the same filesystem as the target, or the rename is not atomic.
