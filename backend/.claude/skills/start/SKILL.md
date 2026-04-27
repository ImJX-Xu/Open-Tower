---
name: start
description: "OpenTower bootstrap: choose a division workflow path"
user-invocable: true
allowed-tools: Read, Glob, Grep
---

# Start

1. Ask the user which division they want to run first: game, finance, or drama.
2. Recommend one discover-phase skill for the chosen division:
   - game: `/game-concept-lab`
   - finance: `/finance-macro-brief`
   - drama: `/drama-ip-positioning`
3. Show CLI equivalents:
   - `opentower skills --department <division>`
   - `opentower workflow --department <division>`
   - `opentower dispatch --department <division> --skill <skill-id> --objective "..."`
