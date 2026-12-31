"""Keep the optional Higress profile compatible with the optimized baseline."""

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROUTER = Path(__file__).resolve().parents[2] / "guides" / "optimized-baseline" / "router"


def load_profile(name: str):
    values = yaml.safe_load((ROUTER / f"{name}.values.yaml").read_text())
    epp = values["router"]["epp"]
    config = yaml.safe_load(epp["pluginsCustomConfig"][epp["pluginsConfigFile"]])
    return epp, config


def test_gateway_key_is_the_only_affinity_source() -> None:
    epp, config = load_profile("higress")
    assert epp["flags"]["allow-experimental-plugins"] is True
    plugins = {p["type"]: p for p in config["plugins"]}
    params = plugins["session-affinity-scorer"]["parameters"]
    assert params["strategy"] == "session_id"
    assert params["sessionIdConfig"]["sources"] == [{"header": "x-smg-routing-key"}]


def test_affinity_preserves_baseline_candidates_and_bounds_load_bias() -> None:
    _, baseline = load_profile("optimized-baseline")
    _, config = load_profile("higress")
    plugins = {p["type"]: p for p in config["plugins"]}
    (profile,) = config["schedulingProfiles"]
    refs = {p["pluginRef"]: p.get("weight", 1) for p in profile["plugins"]}
    assert refs.keys() <= plugins.keys()

    # Preserve the baseline's filters and producers when replacing its profile.
    affinity = "session-affinity-scorer"
    assert set(plugins) - {affinity} == {p["type"] for p in baseline["plugins"]}
    assert [ref for ref in refs if ref != affinity] == [
        p["pluginRef"] for p in baseline["schedulingProfiles"][0]["plugins"]
    ]
    load = "token-load-scorer"
    threshold = plugins[load]["parameters"]["queueThresholdTokens"]
    assert 0 < refs[affinity] < refs[load]
    assert threshold * refs[affinity] / refs[load] == 4096


def test_higress_profile_loads_in_endpoint_picker(tmp_path: Path) -> None:
    binary = shutil.which("epp")
    if not binary:
        pytest.skip("llm-d Router epp binary required for offline config validation")

    epp, _ = load_profile("higress")
    path = tmp_path / epp["pluginsConfigFile"]
    path.write_text(epp["pluginsCustomConfig"][path.name])
    result = subprocess.run(
        [
            binary,
            "--validate-config",
            "--pool-name=optimized-baseline",
            "--tracing=false",
            f"--config-file={path}",
            *[f"--{key}={str(value).lower()}" for key, value in epp["flags"].items()],
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
