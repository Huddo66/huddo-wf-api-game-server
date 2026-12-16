# Wordfeud International English HTTP Analysis Engine — Starter Bundle

This bundle contains the trained Wordfeud International English (SOWPODS, 15x15 standard board, 104 tiles) engine ready to wrap in a FastAPI HTTP service in a new Replit project.

## Contents
- `wordfeud_ai/` — Complete Python inference engine (GADDAG move generator, 72-feature CNN+MLP policy net, Common-Random-Numbers Monte Carlo rollout search, and exact 4-ply alpha-beta empty-bag endgame solver).
- `data/gaddag_sowpods.pkl` — Minimized 267,751-word SOWPODS GADDAG (18 MB uncompressed).
- `models/v4_champion.pt` — Champion trained checkpoint (`v4_mc_endgame/best_model.pt`: 65% win rate, 510.9 avg score, +47.9 avg margin vs. Greedy on unseen games).

## Python Dependencies
- `torch` (CPU wheel is sufficient)
- `numpy`
- `fastapi`
- `uvicorn`

## Quick Inference Example
```python
from pathlib import Path
from wordfeud_ai.gaddag import GADDAG
from wordfeud_ai.policy_net import load_checkpoint
from wordfeud_ai.agents import PolicyAgent
from wordfeud_ai.rollout import RolloutAgent
from wordfeud_ai.endgame import solve_endgame

gaddag = GADDAG.load(Path("data/gaddag_sowpods.pkl"))
model, meta = load_checkpoint(Path("models/v4_champion.pt"))
model.eval()
```

## Recommended HTTP Endpoints
1. `GET /health` — confirms GADDAG and champion model are loaded in memory.
2. `POST /analyze/position` — accepts board tiles, player rack, scores, bag remaining, and optional `rollouts` (`0` = fast 1-pass neural + exact endgame, `4` = MC rollout + exact endgame). Returns top-N moves with word, coordinates, direction, raw score, leave tiles, and expected equity.
3. `POST /analyze/game` — accepts Wordfeud API `game` + `move_history` JSON (see `wordfeud_ai/wordfeud_export.py` for the exact Wordfeud coordinate & packed-tile schema). Replays every turn, ranks the engine's top moves, and returns turn-by-turn equity loss, best move vs. played move, and endgame analysis.
