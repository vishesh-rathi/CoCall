"""The import contracts list modules by hand, so a new one could escape them unnoticed."""

import tomllib
from pathlib import Path

import pytest

_BACKEND = Path(__file__).parent.parent
_BROAD = 10
"""A contract naming this many modules means every one of `app`'s, but for those it is about."""
_CONFIG = tomllib.loads((_BACKEND / "pyproject.toml").read_text())
_CONTRACTS = [
    contract
    for contract in _CONFIG["tool"]["importlinter"]["contracts"]
    if len(contract.get("source_modules", [])) + len(contract.get("forbidden_modules", [])) > _BROAD
]
_COMPOSITION = {"app.main", "app.providers"}
"""They choose and wire everything, so most contracts leave them out."""
_ALLOWED = {
    "Domain modules never reach the API layer": {"app.core"},
    "privacy depends on nothing else in app but core": {"app.core"},
    "The shared vocabulary depends on nothing": {"app.core"},
    "Only the llm module talks to the OpenAI SDK": {"app.llm"},
    "Only the llm module talks to the Langfuse SDK": {"app.llm"},
    "Only the aws module talks to the AWS SDK": {"app.aws"},
    "Only the sarvam module opens websockets to a vendor": {"app.sarvam"},
    "Only the clerk module reads session tokens": {"app.clerk"},
}


def _modules() -> set[str]:
    return {
        f"app.{path.stem}"
        for path in (_BACKEND / "app").iterdir()
        if (path / "__init__.py").exists() or (path.suffix == ".py" and path.stem != "__init__")
    }


@pytest.mark.parametrize("contract", _CONTRACTS, ids=[c["name"] for c in _CONTRACTS])
def test_every_module_is_held_to_each_broad_contract(contract: dict[str, list[str]]) -> None:
    named = {
        ".".join(module.split(".")[:2])
        for module in contract["source_modules"] + contract["forbidden_modules"]
    }

    missing = _modules() - named - _COMPOSITION - _ALLOWED.get(str(contract["name"]), set())

    assert not missing, "Add them to the contract in pyproject.toml, or allow them here"
