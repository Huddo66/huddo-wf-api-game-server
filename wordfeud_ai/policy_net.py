"""Fresh Hybrid CNN + MLP policy network trained from scratch for Wordfeud."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional, Union

import torch
import torch.nn as nn

from .features import N_BOARD_CHANNELS, N_FEATURES, SCORE_FEATURE_INDEX
from .rules import BOARD_SIZE, TOTAL_TILES

CHECKPOINT_METADATA: Dict[str, Any] = {
    "game": "wordfeud_en_sowpods",
    "board": f"wordfeud_standard_{BOARD_SIZE}x{BOARD_SIZE}",
    "total_tiles": TOTAL_TILES,
    "trained_from_scratch": True,
}


class WordfeudPolicyNet(nn.Module):
    """Hybrid CNN + MLP move evaluator (~225k parameters).

    Predicts the discounted n-step score differential (divided by 100)
    resulting from playing a candidate Wordfeud move.

    When `score_anchor=True` (default for new models), the network predicts
    the strategic residual (leave quality, board defense, endgame control)
    added on top of `move.score / 100`. Legacy checkpoints without this flag
    in metadata load with `score_anchor=False` for full backwards compatibility.
    """

    def __init__(
        self,
        n_board_channels: int = N_BOARD_CHANNELS,
        n_features: int = N_FEATURES,
        score_anchor: bool = True,
    ) -> None:
        super().__init__()
        self.n_board_channels = int(n_board_channels)
        self.n_features = int(n_features)
        self.score_anchor = bool(score_anchor)
        self.cnn = nn.Sequential(
            nn.Conv2d(n_board_channels, 32, kernel_size=3, padding=1),
            nn.BatchNorm2d(32),
            nn.ReLU(),
            nn.Conv2d(32, 64, kernel_size=3, padding=1),
            nn.BatchNorm2d(64),
            nn.ReLU(),
            nn.AdaptiveAvgPool2d((4, 4)),
            nn.Flatten(),
            nn.Linear(64 * 4 * 4, 128),
            nn.ReLU(),
        )
        self.mlp = nn.Sequential(
            nn.Linear(n_features, 128),
            nn.ReLU(),
            nn.Linear(128, 128),
            nn.ReLU(),
        )
        self.fusion = nn.Sequential(
            nn.Linear(256, 128),
            nn.ReLU(),
            nn.Linear(128, 64),
            nn.ReLU(),
        )
        self.score_head = nn.Linear(64, 1)
        if self.score_anchor:
            nn.init.normal_(self.score_head.weight, mean=0.0, std=0.01)
            nn.init.zeros_(self.score_head.bias)

    def forward(
        self, board_tensor: torch.Tensor, feature_vec: torch.Tensor
    ) -> torch.Tensor:
        board_emb = self.cnn(board_tensor)
        feat_emb = self.mlp(feature_vec)
        trunk = self.fusion(torch.cat([board_emb, feat_emb], dim=1))
        out = self.score_head(trunk)
        if self.score_anchor:
            out = out + feature_vec[:, SCORE_FEATURE_INDEX : SCORE_FEATURE_INDEX + 1]
        return out

    def parameter_count(self) -> int:
        return sum(p.numel() for p in self.parameters())


def save_checkpoint(
    path: Union[str, Path],
    model: WordfeudPolicyNet,
    optimizer: Optional[torch.optim.Optimizer] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> None:
    """Save a Wordfeud-native checkpoint with domain metadata."""
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    metadata = dict(CHECKPOINT_METADATA)
    metadata["score_anchor"] = bool(model.score_anchor)
    metadata["n_features"] = int(model.n_features)
    payload: Dict[str, Any] = {
        "metadata": metadata,
        "model": model.state_dict(),
    }
    if optimizer is not None:
        payload["optimizer"] = optimizer.state_dict()
    if extra:
        payload["extra"] = extra
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    torch.save(payload, tmp)
    tmp.replace(dest)


def load_checkpoint(
    path: Union[str, Path],
    device: str = "cpu",
) -> TupleModelAndMeta:
    """Load a Wordfeud-native checkpoint, rejecting non-Wordfeud weights."""
    ckpt = torch.load(path, map_location=device, weights_only=False)
    if not isinstance(ckpt, dict) or "metadata" not in ckpt:
        raise ValueError(
            "Refusing to load checkpoint without Wordfeud metadata "
            "(Scrabble-trained weights must not be reused)."
        )
    meta = ckpt["metadata"]
    if meta.get("game") != CHECKPOINT_METADATA["game"]:
        raise ValueError(
            f"Incompatible checkpoint game={meta.get('game')!r}; "
            f"expected {CHECKPOINT_METADATA['game']!r}."
        )
    score_anchor = bool(meta.get("score_anchor", False))
    n_features = int(meta.get("n_features", 64))
    model = WordfeudPolicyNet(n_features=n_features, score_anchor=score_anchor).to(device)
    model.load_state_dict(ckpt["model"])
    return model, ckpt


TupleModelAndMeta = tuple[WordfeudPolicyNet, Dict[str, Any]]
