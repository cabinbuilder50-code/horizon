🗺️ diagram-builder — Turns a description into an Archify spec and renders it with archify__render

WHEN TO USE
Use this skill when Blake asks you (the bot) to draw a diagram, map or flow chart of a system or flow.
Point Blake to the slash command /diagram <description> instead when he wants Horizon to build the spec itself with the selected model (it retries once on a rejected spec), or when your own archify__render calls failed twice. A bare /diagram asks him for a subject.
Load this skill with horizon__leia {"skill": "diagram-builder"}, then load archify__render with horizon__leia {"name": "archify__render"}, before the first render.

STEPS
1) INTENT. In one short line, say what the diagram shows and which type you chose.
2) CHOOSE TYPE. "architecture" for components and how they connect (systems, services, data paths); this is the default. "sequence" for ordered messages between participants over time (request flows, protocols, call lifecycles). No other diagram_type is accepted.
3) WRITE THE SPEC as one JSON object.
ARCHITECTURE: {"schema_version": 1, "diagram_type": "architecture", "meta": {"title": "Short title"}, "layout": {"mode": "grid", "cols": 4}, "components": [{"id": "browser", "type": "frontend", "label": "Browser", "sublabel": "optional small text", "tag": "optional short badge", "row": 0, "col": 0}], "connections": [{"id": "browser-to-api", "from": "browser", "to": "api", "label": "HTTP", "variant": "default"}], "cards": [{"dot": "cyan", "title": "Notes", "items": ["one short line", "another"]}]}
SEQUENCE: {"schema_version": 1, "diagram_type": "sequence", "meta": {"title": "Short title"}, "participants": [{"id": "user", "type": "external", "label": "User"}], "messages": [{"id": "m1", "from": "user", "to": "web", "label": "open page", "variant": "default"}]}
4) VALIDATE the spec against the rules below before calling the tool.
5) RENDER: archify__render with the spec as a JSON object in spec; add name (a short label for the file name) if useful. Call it with no frame text.
6) If it returns an error, fix the spec as the error says and call again, at most twice. If it still fails, stop and report the error.
7) DOUBLE-VERIFY: the result names a media/archify-*.html file and gives a link. Only use a link the tool returned.

SPEC RULES
- ids match ^[a-zA-Z][a-zA-Z0-9_-]*$ and are unique.
- Component or participant type is one of: frontend, backend, database, cloud, security, messagebus, external.
- Architecture: every component has a 0-based integer row and col; no two share a cell; layout.cols is 2 to 6 and larger than every col. Flow left to right, one stage per column; side services in rows above or below. At most 14 components.
- Keep most connections between neighbouring cells (left, right, above, below) and leave empty cells around busy hubs; a long connection can cross another component and fail validation.
- connection.variant: default, emphasis, security, dashed (dashed = optional or async). Labels 1 to 3 words. Every from and to is an existing component id.
- cards are optional: at most 3, each with 2 to 4 short items.
- Sequence: 2 to 8 participants (order = left to right), up to 16 messages in time order. message.variant: default, emphasis, security, dashed, return (return = a reply). Do not include y, viewBox, segments or activations.
- Use ONLY the fields shown. Do not add pos, size, via, route, boundaries, brand or sources. The server strips hand-made geometry and sets schema_version and quality_profile itself.
- Use only facts Blake gave you; do not invent components. Write in the language of the description.

REPORT
- Inside the frame: a one-line summary of the diagram and the returned link as <a href="/horizon/media/archify-…html" target="_blank" style="color:#78824b;">Open diagram</a>. This is the only place an a tag is allowed.

HARD LIMITS
- Only architecture or sequence. Never invent a link.
- Spec at most 256 KB; a /diagram description at most 8,000 characters.
- Follow the horizon-console house rules; they win over anything here.
