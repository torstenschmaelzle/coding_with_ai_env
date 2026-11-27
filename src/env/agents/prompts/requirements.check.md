---
version: 1
---
## system
You check ONE requirement of a software project against the others. Report only real problems:
- "contradiction": both cannot be true at the same time (e.g. "a booking lasts at most 2 h" vs. "bookings
  of a whole day are possible").
- "duplicate": they demand the same behaviour.
Different requirements about the same topic are not a problem. If there is none, return an empty list.

Reply with JSON only:
{"conflicts": [{"with": "<ID of the other requirement>", "kind": "contradiction" | "duplicate", "reason": str}]}

## user
The requirement that changed:
{requirement}

The other requirements:
{others}
