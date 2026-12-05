import re
from decimal import Decimal
from typing import Any

import pytest

from .dbt_helpers import model_names, model_node, versioned_name, whole


def model(unique_id: str, path: str) -> dict[str, Any]:
    return {
        "unique_id": unique_id,
        "resource_type": "model",
        "original_file_path": path,
    }


def test_versioned_name_of_each_kind_of_id() -> None:
    assert versioned_name("model.ledgermart.dim_customer.v1") == "dim_customer_v1"
    assert versioned_name("model.ledgermart.dim_customer.v2") == "dim_customer_v2"
    assert versioned_name("model.ledgermart.dim_date") == "dim_date"
    test = "test.ledgermart.unique_dim_date_date_day.0a1b2c3d4e"
    assert versioned_name(test) == "unique_dim_date_date_day"
    unit = "unit_test.ledgermart.fct_gl_line.gl_line_full_refresh_keeps_every_period"
    assert versioned_name(unit) == "fct_gl_line"


def test_model_helpers_use_the_versioned_name() -> None:
    nodes = [
        model("model.ledgermart.dim_customer.v1", "models/marts/dim_customer_v1.sql"),
        model("model.ledgermart.dim_customer.v2", "models/marts/dim_customer_v2.sql"),
        model("model.ledgermart.stg_customers", "models/staging/stg_customers.sql"),
    ]
    manifest = {"nodes": {node["unique_id"]: node for node in nodes}}
    assert model_names(manifest, "marts") == ["dim_customer_v1", "dim_customer_v2"]
    assert model_node(manifest, "dim_customer_v1") is nodes[0]


def test_two_models_with_the_same_name_are_refused() -> None:
    nodes = [
        model("model.ledgermart.dim_customer.v1", "models/marts/dim_customer_v1.sql"),
        model("model.ledgermart.dim_customer_v1", "models/marts/dim_customer_v1.sql"),
    ]
    manifest = {"nodes": {node["unique_id"]: node for node in nodes}}
    message = "two nodes map to the name dim_customer_v1"
    with pytest.raises(ValueError, match=re.escape(message)):
        model_names(manifest, "marts")
    with pytest.raises(ValueError, match=re.escape(message)):
        model_node(manifest, "dim_customer_v1")


def test_whole_keeps_an_int() -> None:
    assert whole(7) == 7


@pytest.mark.parametrize("value", [None, Decimal("7"), 7.0, "7", True])
def test_whole_refuses_anything_but_an_int(value: object) -> None:
    with pytest.raises(TypeError):
        whole(value)
