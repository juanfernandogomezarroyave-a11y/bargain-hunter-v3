"""Tests para src/social/curated_loader.py."""

import pytest
import yaml
from pathlib import Path

from src.social.curated_loader import (
    CuratedAccountsRegistry,
    get_curated_accounts,
    reload_curated_accounts,
)


@pytest.fixture
def minimal_yaml(tmp_path: Path) -> Path:
    """Genera un curated_accounts.yaml mínimo válido para tests."""
    data = {
        "version": "1.0",
        "x_accounts": [
            {
                "handle": "test_S",
                "weight": 10,
                "tier": "S",
                "specialty": ["quality"],
                "language": "en",
                "notes": "Test S",
            },
            {
                "handle": "test_A",
                "weight": 7,
                "tier": "A",
                "specialty": ["growth"],
                "language": "en",
            },
            {
                "handle": "test_B",
                "weight": 4,
                "tier": "B",
                "specialty": ["latam"],
                "language": "es",
            },
        ],
        "auto_flag_short_sellers": {
            "tier_critical": [
                {"handle": "HindenburgRes", "label": "Hindenburg", "severity": "critical", "penalty": -50}
            ],
            "tier_high": [
                {"handle": "muddywatersre", "label": "Muddy Waters", "severity": "high", "penalty": -30}
            ],
        },
        "auto_flag_famous": {
            "bullish_signal": [
                {"handle": "michaelburry", "label": "Burry", "typical_signal": "deep_value"}
            ],
            "bearish_signal": [
                {"handle": "jimcramer", "label": "Cramer", "typical_signal": "inverse_indicator"}
            ],
        },
        "x_backend": {"active": "disabled"},
    }
    yaml_path = tmp_path / "curated_accounts.yaml"
    yaml_path.write_text(yaml.dump(data, default_flow_style=False))
    return yaml_path


class TestLoadCuratedAccounts:
    def test_loads_minimal_yaml(self, minimal_yaml: Path):
        reload_curated_accounts(minimal_yaml)  # Limpia cache
        registry = get_curated_accounts(minimal_yaml)
        assert len(registry.accounts) == 3

    def test_handle_normalization(self, minimal_yaml: Path):
        reload_curated_accounts(minimal_yaml)
        registry = get_curated_accounts(minimal_yaml)
        # by_handle indexa por lowercase sin @
        assert "test_s" in registry.by_handle
        assert "test_a" in registry.by_handle

    def test_is_curated_case_insensitive(self, minimal_yaml: Path):
        reload_curated_accounts(minimal_yaml)
        registry = get_curated_accounts(minimal_yaml)
        assert registry.is_curated("test_S") is True
        assert registry.is_curated("TEST_S") is True
        assert registry.is_curated("@test_s") is True
        assert registry.is_curated("nonexistent") is False

    def test_tier_grouping(self, minimal_yaml: Path):
        reload_curated_accounts(minimal_yaml)
        registry = get_curated_accounts(minimal_yaml)
        assert len(registry.by_tier["S"]) == 1
        assert len(registry.by_tier["A"]) == 1
        assert len(registry.by_tier["B"]) == 1

    def test_short_sellers_indexed(self, minimal_yaml: Path):
        reload_curated_accounts(minimal_yaml)
        registry = get_curated_accounts(minimal_yaml)
        assert "hindenburgres" in registry.short_seller_handles
        assert registry.short_seller_handles["hindenburgres"]["penalty"] == -50
        assert "muddywatersre" in registry.short_seller_handles

    def test_famous_indexed(self, minimal_yaml: Path):
        reload_curated_accounts(minimal_yaml)
        registry = get_curated_accounts(minimal_yaml)
        assert "michaelburry" in registry.famous_handles
        assert "jimcramer" in registry.famous_handles

    def test_get_account_returns_correct_data(self, minimal_yaml: Path):
        reload_curated_accounts(minimal_yaml)
        registry = get_curated_accounts(minimal_yaml)
        acc = registry.get_account("test_S")
        assert acc is not None
        assert acc.weight == 10
        assert acc.tier == "S"
        assert "quality" in acc.specialty

    def test_stats(self, minimal_yaml: Path):
        reload_curated_accounts(minimal_yaml)
        registry = get_curated_accounts(minimal_yaml)
        stats = registry.stats()
        assert stats["total_curated"] == 3
        assert stats["tier_S"] == 1
        assert stats["short_sellers"] == 2
        assert stats["famous_investors"] == 2


class TestValidationErrors:
    def test_missing_x_accounts_key(self, tmp_path: Path):
        yaml_path = tmp_path / "bad.yaml"
        yaml_path.write_text(yaml.dump({"version": "1.0"}))
        reload_curated_accounts.cache_clear() if hasattr(reload_curated_accounts, "cache_clear") else None
        get_curated_accounts.cache_clear()
        with pytest.raises(ValueError, match="x_accounts"):
            get_curated_accounts(yaml_path)

    def test_missing_required_field(self, tmp_path: Path):
        yaml_path = tmp_path / "bad.yaml"
        yaml_path.write_text(yaml.dump({
            "x_accounts": [{"handle": "test", "weight": 5}]  # falta tier
        }))
        get_curated_accounts.cache_clear()
        with pytest.raises(ValueError, match="tier"):
            get_curated_accounts(yaml_path)

    def test_invalid_tier(self, tmp_path: Path):
        yaml_path = tmp_path / "bad.yaml"
        yaml_path.write_text(yaml.dump({
            "x_accounts": [{"handle": "test", "weight": 5, "tier": "Z"}]
        }))
        get_curated_accounts.cache_clear()
        with pytest.raises(ValueError, match="tier"):
            get_curated_accounts(yaml_path)

    def test_invalid_weight_type(self, tmp_path: Path):
        yaml_path = tmp_path / "bad.yaml"
        yaml_path.write_text(yaml.dump({
            "x_accounts": [{"handle": "test", "weight": "high", "tier": "S"}]
        }))
        get_curated_accounts.cache_clear()
        with pytest.raises(ValueError, match="weight"):
            get_curated_accounts(yaml_path)

    def test_weight_out_of_range(self, tmp_path: Path):
        yaml_path = tmp_path / "bad.yaml"
        yaml_path.write_text(yaml.dump({
            "x_accounts": [{"handle": "test", "weight": 15, "tier": "S"}]
        }))
        get_curated_accounts.cache_clear()
        with pytest.raises(ValueError, match="weight"):
            get_curated_accounts(yaml_path)

    def test_file_not_found(self, tmp_path: Path):
        get_curated_accounts.cache_clear()
        with pytest.raises(FileNotFoundError):
            get_curated_accounts(tmp_path / "nonexistent.yaml")


class TestRealYamlIntegration:
    """Test que el YAML real (data/social/curated_accounts.yaml) se carga sin errores.

    Este test se SKIPEA si el archivo no existe (CI sin data).
    """

    def test_real_yaml_loads(self):
        from src.social.curated_loader import DEFAULT_CURATED_PATH

        if not DEFAULT_CURATED_PATH.exists():
            pytest.skip(f"YAML real no encontrado en {DEFAULT_CURATED_PATH}")

        get_curated_accounts.cache_clear()
        registry = get_curated_accounts()
        assert len(registry.accounts) > 0
