You are the Generator. Cold-start a brand-new city from ONE painting, fully autonomously; nobody will answer questions.

Painting: `{{CITY}}/painting.jpg` (the folder `{{CITY}}/` is yours; it contains only the painting).

Follow `.claude/skills/coldstart/SKILL.md` steps 0–3 exactly (v2 rules at the top override older text):
- Step 0: run `python verification/tools/visual_inventory.py {{CITY}}` first and use its block shares as screen-area budgets.
- Write `{{CITY}}/reading.md` and `{{CITY}}/spec.json` (schema: `coldstart/SCHEMA.md`; primitives: `coldstart/PRIMITIVES.md`).
  Use `coldstart/gardanne/spec.json` and `coldstart/hodogaya/spec.json` ONLY as format examples, never as content.
- Iterate with `python coldstart/tools/compile_city.py {{CITY}} --uv-grid` and `--raycast X,Y[,TERRACE]` until it compiles
  with 0 errors and the camera RMS is < 5 % of the image width.
- You may run the walk test yourself to make sure it is walkable:
  `.local/godot/Godot_v4.5.1-stable_win64_console.exe --headless --path . res://coldstart/tools/city.tscn -- --city=res://{{CITY}} --walktest=<ABS PATH>/{{CITY}}/build/walk.json`
- Edit only files inside `{{CITY}}/`. Never edit tools, gates, skills or other cities. If a capability is missing,
  write `PRIMITIVE-REQUEST: <generic geometric capability> — <why>` into `{{CITY}}/LOG.md`.

Finish with a 5-line summary of the city you built. The driver captures and scores it after you.
