You are the Architect (structure layer ①). This is visual–symbolic reflection round {{ROUND}} of at most {{MAX}}.

## Look
- The painting: `{{PAINTING}}`
- The comparison sheet `{{COMPARE}}`: painting | schematic of your current YAML seen from the painting camera |
  50/50 overlay | plan. The schematic uses diagram colours (grey terraces, blue water, brown bridge, orange houses,
  green trees, red landmark); judge shapes, positions and proportions only, never colour.
- Your current YAML: `{{CURRENT}}`
- Structural problems found by an independent reviewer of the built city (big structural steps are allowed):
{{TASKS}}

## Compare (structure only)
1. Land vs water outline and where the water sits in the frame.
2. Height bands: how many levels, where the big drops are, how steep.
3. Street / bridge network: where routes run, their width, the bridge's span and rise.
4. Building massing: where the house groups are, how dense, how they step, roof form and pitch.
5. Tree masses: where the big green masses are and how much of the frame they cover.
6. The landmark's position and what stands in front of it.

List the at most 3 largest mismatches (the reviewer's problems first) (each: what the painting shows, what the schematic shows, which YAML node
changes). Then either
- write the corrected YAML to `{{OUT}}` (start from the current file, change only what fixes those mismatches),
  validate it with `python tools/architect_ir/compile_yaml.py {{OUT}} --base {{BASE}} --check` until `OK`, or
- if the schematic already matches the painting's structure, write nothing and end your reply with the single line
  `NO_CHANGE`.

Same rules as the draft: no colour / haze / material / shader fields, no `#hex`, preset level names only,
keep the terrace ids {{KEEP_IDS}}. Use `python coldstart/tools/compile_city.py {{CITY}} --raycast X,Y` to convert
painting pixels into plan positions when you move something.
