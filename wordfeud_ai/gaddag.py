"""Minimizable GADDAG data structure for Wordfeud SOWPODS move generation.

Implements Steven A. Gordon (1994), "A Faster Scrabble Move Generation
Algorithm", Software—Practice and Experience 24(2): 219–232, with bottom-up
DAG minimization so the full SOWPODS dictionary (~267k words) compiles into
a compact, fast-loading shared-node graph.
"""

from __future__ import annotations

import os
import pickle
from pathlib import Path
from typing import Dict, Iterable, Optional, Tuple, Union

CONCAT: str = "+"


class GADDAGNode:
    """A node in the GADDAG graph."""

    __slots__ = ("edges", "terminal")

    def __init__(self) -> None:
        self.edges: Dict[str, GADDAGNode] = {}
        self.terminal: bool = False


class GADDAG:
    """GADDAG dictionary for bidirectional anchor-based move generation."""

    def __init__(self) -> None:
        self.root: GADDAGNode = GADDAGNode()
        self._word_count: int = 0
        self._minimized: bool = False

    def insert(self, word: str) -> bool:
        """Insert a single 2..15-letter alphabetic word into the GADDAG."""
        if self._minimized:
            raise RuntimeError("Cannot insert into an already-minimized GADDAG.")
        word = word.strip().upper()
        n = len(word)
        if n < 2 or n > 15 or not word.isalpha():
            return False

        for k in range(n):
            node = self.root
            # Reversed prefix: w[k], w[k-1], ..., w[0]
            for j in range(k, -1, -1):
                ch = word[j]
                nxt = node.edges.get(ch)
                if nxt is None:
                    nxt = GADDAGNode()
                    node.edges[ch] = nxt
                node = nxt

            # Concatenation arc '+'
            nxt = node.edges.get(CONCAT)
            if nxt is None:
                nxt = GADDAGNode()
                node.edges[CONCAT] = nxt
            node = nxt

            # Forward suffix: w[k+1], ..., w[n-1]
            for j in range(k + 1, n):
                ch = word[j]
                nxt = node.edges.get(ch)
                if nxt is None:
                    nxt = GADDAGNode()
                    node.edges[ch] = nxt
                node = nxt

            node.terminal = True

        self._word_count += 1
        return True

    def build_from_words(self, words: Iterable[str], minimize: bool = True) -> int:
        """Insert an iterable of words (deduplicated) and optionally minimize."""
        seen = set()
        count = 0
        for raw in words:
            w = raw.strip().upper()
            if 2 <= len(w) <= 15 and w.isalpha() and w not in seen:
                seen.add(w)
                self.insert(w)
                count += 1
        if minimize:
            self.minimize()
        return count

    def build_from_file(
        self, filepath: Union[str, Path], minimize: bool = True
    ) -> int:
        """Load one-word-per-line dictionary and build the GADDAG."""
        with open(filepath, "r", encoding="utf-8") as fh:
            return self.build_from_words(fh, minimize=minimize)

    def minimize(self) -> int:
        """Collapse identical subtrees bottom-up into a minimal DAG.

        Returns the number of unique nodes remaining.
        """
        if self._minimized:
            return self.node_count()

        canonical: Dict[Tuple[bool, Tuple[Tuple[str, int], ...]], GADDAGNode] = {}
        memo: Dict[int, GADDAGNode] = {}

        def _dedup(node: GADDAGNode) -> GADDAGNode:
            nid = id(node)
            cached = memo.get(nid)
            if cached is not None:
                return cached

            if node.edges:
                new_edges: Dict[str, GADDAGNode] = {}
                for ch in sorted(node.edges):
                    new_edges[ch] = _dedup(node.edges[ch])
                node.edges = new_edges
                sig = (
                    node.terminal,
                    tuple((ch, id(child)) for ch, child in new_edges.items()),
                )
            else:
                sig = (node.terminal, ())

            canon = canonical.get(sig)
            if canon is None:
                canonical[sig] = node
                canon = node

            memo[nid] = canon
            return canon

        self.root = _dedup(self.root)
        self._minimized = True
        return len(canonical)

    def node_count(self) -> int:
        """Count unique reachable nodes in the GADDAG."""
        visited = set()
        stack = [self.root]
        while stack:
            node = stack.pop()
            nid = id(node)
            if nid in visited:
                continue
            visited.add(nid)
            stack.extend(node.edges.values())
        return len(visited)

    def contains(self, word: str) -> bool:
        """Return True iff `word` is present in the GADDAG."""
        word = word.strip().upper()
        if len(word) < 2:
            return False
        node = self.root.edges.get(word[0])
        if node is None:
            return False
        node = node.edges.get(CONCAT)
        if node is None:
            return False
        for ch in word[1:]:
            node = node.edges.get(ch)
            if node is None:
                return False
        return node.terminal

    def get_node(self, path: str) -> Optional[GADDAGNode]:
        node = self.root
        for ch in path:
            key = ch if ch == CONCAT else ch.upper()
            node = node.edges.get(key)
            if node is None:
                return None
        return node

    def save(self, filepath: Union[str, Path]) -> None:
        path = Path(filepath)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        with open(tmp, "wb") as fh:
            pickle.dump(self, fh, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, path)

    @staticmethod
    def load(filepath: Union[str, Path]) -> GADDAG:
        with open(filepath, "rb") as fh:
            return pickle.load(fh)

    @property
    def word_count(self) -> int:
        return self._word_count

    @property
    def is_minimized(self) -> bool:
        return self._minimized

    def __repr__(self) -> str:
        return f"GADDAG(words={self._word_count:,}, minimized={self._minimized})"
