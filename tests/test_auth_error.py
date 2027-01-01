"""An upstream authentication failure must not disclose a configured value."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.pvpc_next.aiopvpc.pvpc_data import BadApiTokenAuthError, PVPCData


async def test_unauthorized_does_not_repeat_input(caplog):
    """Use a synthetic marker and a response stub with no transport."""
    marker = "synthetic-unauthorized-input"
    session = MagicMock()
    session.get.return_value.__aenter__.return_value = SimpleNamespace(status=401)
    state = SimpleNamespace(
        _session=session,
        _user_agents=["test"],
        _api_token=marker,
        _data_source="esios",
        using_private_api=True,
    )
    with pytest.raises(BadApiTokenAuthError) as error:
        await PVPCData._api_get_data(state, "demo", "public-resource")
    assert marker not in str(error.value)
    assert marker not in caplog.text
