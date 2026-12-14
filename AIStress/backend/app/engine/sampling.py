"""Deterministic, stratified, group-preserving item sampling."""

from __future__ import annotations

import random
from typing import Any

__all__ = ["select_items"]


def _external_id(item: dict[str, Any]) -> str:
    value = item.get("external_id", item.get("id"))
    return str(value)


def _metadata(item: dict[str, Any]) -> dict[str, Any]:
    meta = item.get("metadata", item.get("meta"))
    return meta if isinstance(meta, dict) else {}


def _key(value: Any) -> str:
    return repr(value)


def select_items(
    items: list[dict[str, Any]],
    n: int,
    *,
    stratify_by: list[str] | None,
    group_by: str | None,
    seed: int,
) -> list[str]:
    """Pick about ``n`` items and return their external ids in file order.

    - Items sharing ``metadata[group_by]`` are selected or dropped together.
    - Strata (combinations of ``metadata[k]`` for ``k`` in ``stratify_by``) get a
      share of ``n`` proportional to their size; units are drawn in turn from the
      stratum furthest below its quota.
    - Never returns more than ``n`` ids unless a single group alone is bigger than
      ``n`` (then exactly that group is returned).
    - Same inputs and seed always give the same output.
    """
    if n <= 0 or not items:
        return []
    if len(items) <= n:
        return [_external_id(item) for item in items]

    rng = random.Random(seed)
    stratify_by = list(stratify_by or [])

    # Build units (groups) in first-appearance order.
    units: list[list[int]] = []
    unit_by_group: dict[str, int] = {}
    for index, item in enumerate(items):
        meta = _metadata(item)
        if group_by and group_by in meta and meta[group_by] is not None:
            group_key = _key(meta[group_by])
            if group_key in unit_by_group:
                units[unit_by_group[group_key]].append(index)
                continue
            unit_by_group[group_key] = len(units)
        units.append([index])

    # Assign each unit to a stratum (from its first item).
    strata: dict[str, list[int]] = {}
    for unit_index, unit in enumerate(units):
        meta = _metadata(items[unit[0]])
        stratum = _key(tuple(meta.get(key) for key in stratify_by))
        strata.setdefault(stratum, []).append(unit_index)

    total = len(items)
    stratum_keys = sorted(strata)
    rng.shuffle(stratum_keys)
    pools: dict[str, list[int]] = {}
    quotas: dict[str, float] = {}
    for stratum in stratum_keys:
        pool = list(strata[stratum])
        rng.shuffle(pool)
        pools[stratum] = pool
        quotas[stratum] = n * sum(len(units[u]) for u in pool) / total

    taken: dict[str, int] = {stratum: 0 for stratum in stratum_keys}
    chosen: list[int] = []
    remaining = n
    while remaining > 0:
        best: str | None = None
        best_deficit = 0.0
        for stratum in stratum_keys:
            pool = pools[stratum]
            # Skip units that no longer fit; keep them for nothing else.
            while pool and len(units[pool[0]]) > remaining:
                fitting = next((i for i, u in enumerate(pool) if len(units[u]) <= remaining), None)
                if fitting is None:
                    pool.clear()
                else:
                    pool.insert(0, pool.pop(fitting))
            if not pool:
                continue
            deficit = (quotas[stratum] - taken[stratum]) / max(quotas[stratum], 1e-9)
            if best is None or deficit > best_deficit:
                best, best_deficit = stratum, deficit
        if best is None:
            break
        unit_index = pools[best].pop(0)
        size = len(units[unit_index])
        chosen.append(unit_index)
        taken[best] += size
        remaining -= size

    if not chosen:
        # Every group is larger than n: return the first group of the shuffled order.
        first_stratum = stratum_keys[0]
        chosen = [strata[first_stratum][rng.randrange(len(strata[first_stratum]))]]

    selected = sorted(index for unit_index in chosen for index in units[unit_index])
    return [_external_id(items[index]) for index in selected]
