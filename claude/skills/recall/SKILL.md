---
name: recall
description: Find earlier project decisions, corrections, rejected alternatives and recorded reasons in the frozen project history.
---

After orientation, use the project shell to run `recall TERM [TERM ...]` when a question depends on earlier work. All terms must occur in a passage or its path. Try an identifier or a distinctive synonym when a longer query has no hits. To page through a broad query, use `recall --page-size 10 --offset 0 TERM` and follow the reported offset.

Each match includes the source path, line range, available date and role. Open the source around the citation, check later records for corrections and cite the evidence supporting your answer. A document timestamp dates the file revision. A search with no hits cannot establish that an event never happened.
