# ratchet

A checkpointed, resumable CLI coding agent. It reads and edits code, runs your tests, and keeps going until they pass;
if the process dies mid-task, `ratchet resume` picks up from the last checkpoint instead of starting over.

```bash
pip install .
ratchet run "the tests fail, fix the bug" --repo path/to/repo
```
