"""Unit tests for configuration, content registries, tech DAG, and reachability (§2, §11, §24.10)."""

from __future__ import annotations

import copy

import pytest

from genesis.config import ConfigValidationError, load_bundle, validate_content_graph


def test_load_bundle_validates_cleanly() -> None:
    bundle = load_bundle()
    assert bundle.simulation.founders == 20
    assert bundle.simulation.map_width == 128
    assert bundle.ai.mode == "offline"
    assert bundle.ai.paid_provider_allowed is False
    assert "fusion_energy" in bundle.content.technologies
    assert "closed_loop_habitats" in bundle.content.technologies
    assert len(bundle.config_hash) == 64


def test_cyclic_tech_dag_fails_validation() -> None:
    bundle = load_bundle()
    techs = copy.deepcopy(bundle.content.technologies)
    techs["crop_rotation"] = techs["crop_rotation"].model_copy(update={"prerequisites": ["irrigation"]})
    with pytest.raises(ConfigValidationError, match="Cyclic prerequisite"):
        validate_content_graph(
            bundle.content.resources,
            bundle.content.buildings,
            bundle.content.recipes,
            techs,
            {"food", "water", "seed", "wood", "stone", "iron_ore", "gold_ore", "gold", "basic_tool", "fuel"},
        )


def test_unreachable_recipe_fails_validation() -> None:
    bundle = load_bundle()
    res = copy.deepcopy(bundle.content.resources)
    res["unobtanium"] = res["iron"].model_copy(update={"id": "unobtanium", "name": "Unobtanium"})
    recs = copy.deepcopy(bundle.content.recipes)
    recs["bad_recipe"] = recs["craft_basic_tool"].model_copy(
        update={"id": "bad_recipe", "inputs": {"unobtanium": 1}}
    )
    with pytest.raises(ConfigValidationError, match="Unreachable recipes"):
        validate_content_graph(
            res,
            bundle.content.buildings,
            recs,
            bundle.content.technologies,
            {"food", "water", "seed", "wood", "stone", "iron_ore", "gold_ore", "gold", "basic_tool", "fuel"},
        )
