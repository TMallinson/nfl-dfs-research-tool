from __future__ import annotations

import pytest

from dfs.core.paths import WAREHOUSE


@pytest.mark.skipif(not WAREHOUSE.exists(), reason="needs the warehouse")
def test_slate_pool_row_order_is_deterministic():
    """Row order feeds the sims, the candidates and the field-cache key: it must not depend on the process (#65)."""
    from dfs.field.pool import slate_pool

    a, _ = slate_pool(2026, 14, "historical")
    b, _ = slate_pool(2026, 14, "historical")
    ids = a["player_id"].to_list()
    assert ids == sorted(ids)
    assert a.equals(b)
