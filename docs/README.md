# Docs index

What each doc is for. If you change code in the area a doc covers, update the doc in the same PR.

| Doc | Role | Read it when |
|-----|------|--------------|
| [architecture.md](architecture.md) | How the pieces fit: execution paths, key files, subsystems | You're new, or touching how Python/Blockly reach the simulator |
| [constraints.md](constraints.md) | Gotchas that break silently | Before editing the simulator, bridge, or Blockly generators |
| [development.md](development.md) | Run the app, run the tests, CI and deploy | Setting up or debugging CI |
| [extending.md](extending.md) | Recipes for adding an API method or Blockly block | Adding a feature |
| [physics.md](physics.md) | Motion model, wheel geometry, Box2D world | Changing movement or collisions |
| [field.md](field.md) | Field size, coordinates, spawn, heading convention | Anything with positions or angles |
| [hardware-specs.md](hardware-specs.md) | Real SPIKE hardware numbers the simulator models | Writing a docstring or sensor behaviour that claims a hardware fact |
| [myblocks.md](myblocks.md) | My Blocks (custom Scratch procedures) internals | Touching My Blocks or their `.llsp3` round-trip |

`superpowers/` holds dated design specs and implementation plans. They are a historical record of why features were built the way they were, not current documentation, and are not kept up to date. Prefer the docs above, then the code.
