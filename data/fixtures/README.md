# Fixtures

Place frozen observation tensors, legal masks, and expected action indices here.

Suggested starter fixture (bridge push):

- observation at 3 elixir with Cannon affordable
- legal mask with river/deploy constraints applied
- expected demo action: Cannon at column 8, row 19 → flat index `1 + 0*576 + 19*18 + 8 = 351`

Agents: add a pytest that loads the fixture and asserts encode/decode round-trips before changing the action codec.
