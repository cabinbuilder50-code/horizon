# Leia routing test flow

Type: sequence
Source: media/archify-1796904167739-leia-routing-test.json

## Nodes
- Blake (external; id blake)
- Horizon (backend; id horizon)
- Leia (messagebus; id leia)
- skill.md (database; id skill)
- Answer (frontend; id answer)

## Connections
1. Blake → Horizon: ask
2. Horizon → Leia: load skill
3. Leia → skill.md: read file
4. skill.md → Leia: skill text
5. Leia → Horizon: instructions
6. Horizon → Answer: reply
