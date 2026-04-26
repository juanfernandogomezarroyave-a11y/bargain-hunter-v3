"""
Loader de curated_accounts.yaml.

Carga, valida y expone la lista curada de cuentas de X. Cache en memoria
para evitar releer el archivo en cada llamada.

Uso:
    from src.social.curated_loader import get_curated_accounts

    accounts = get_curated_accounts()
    if "oguzerkan" in accounts.by_handle:
        weight = accounts.by_handle["oguzerkan"].weight
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from src.social.models import CuratedAccount

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_CURATED_PATH = PROJECT_ROOT / "data" / "social" / "curated_accounts.yaml"


@dataclass
class CuratedAccountsRegistry:
    """Registro completo de cuentas curadas + auto-flags + scoring config."""
    accounts: list[CuratedAccount]
    famous_bullish: list[dict[str, Any]] = field(default_factory=list)
    famous_bearish: list[dict[str, Any]] = field(default_factory=list)
    famous_thematic: list[dict[str, Any]] = field(default_factory=list)
    short_sellers_critical: list[dict[str, Any]] = field(default_factory=list)
    short_sellers_high: list[dict[str, Any]] = field(default_factory=list)
    short_sellers_medium: list[dict[str, Any]] = field(default_factory=list)
    scoring_config: dict[str, Any] = field(default_factory=dict)
    x_backend: str = "disabled"
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def by_handle(self) -> dict[str, CuratedAccount]:
        """Index por handle normalizado (lowercase, sin @)."""
        return {acc.handle_lower: acc for acc in self.accounts}

    @property
    def by_tier(self) -> dict[str, list[CuratedAccount]]:
        """Agrupar por tier (S, A, B)."""
        groups: dict[str, list[CuratedAccount]] = {"S": [], "A": [], "B": []}
        for acc in self.accounts:
            groups.setdefault(acc.tier, []).append(acc)
        return groups

    @property
    def short_seller_handles(self) -> dict[str, dict[str, Any]]:
        """Todos los short sellers indexados por handle (lowercase) con su penalty."""
        result = {}
        for sellers in [
            self.short_sellers_critical,
            self.short_sellers_high,
            self.short_sellers_medium,
        ]:
            for s in sellers:
                handle = s["handle"].lower().lstrip("@")
                result[handle] = s
        return result

    @property
    def famous_handles(self) -> dict[str, dict[str, Any]]:
        """Todos los inversores famosos indexados por handle (lowercase)."""
        result = {}
        for fams in [self.famous_bullish, self.famous_bearish, self.famous_thematic]:
            for f in fams:
                handle = f["handle"].lower().lstrip("@")
                result[handle] = f
        return result

    def is_curated(self, handle: str) -> bool:
        """¿Este handle está en la lista curada?"""
        return handle.lower().lstrip("@") in self.by_handle

    def get_account(self, handle: str) -> CuratedAccount | None:
        """Obtener cuenta curada por handle (case-insensitive)."""
        return self.by_handle.get(handle.lower().lstrip("@"))

    def stats(self) -> dict[str, int]:
        """Resumen para mostrar en --validate-credentials."""
        return {
            "total_curated": len(self.accounts),
            "tier_S": len(self.by_tier.get("S", [])),
            "tier_A": len(self.by_tier.get("A", [])),
            "tier_B": len(self.by_tier.get("B", [])),
            "short_sellers": len(self.short_seller_handles),
            "famous_investors": len(self.famous_handles),
        }


def _validate_yaml_structure(data: dict[str, Any]) -> None:
    """Valida que el YAML tenga las claves mínimas requeridas."""
    required_top = ["x_accounts"]
    for key in required_top:
        if key not in data:
            raise ValueError(f"curated_accounts.yaml inválido: falta clave '{key}'")

    valid_tiers = {"S", "A", "B"}
    for i, acc in enumerate(data["x_accounts"]):
        for required_field in ["handle", "weight", "tier"]:
            if required_field not in acc:
                raise ValueError(
                    f"x_accounts[{i}]: falta campo requerido '{required_field}' "
                    f"en handle={acc.get('handle', '?')}"
                )
        if acc["tier"] not in valid_tiers:
            raise ValueError(
                f"x_accounts[{i}] handle={acc['handle']}: tier='{acc['tier']}' "
                f"inválido. Valores permitidos: {valid_tiers}"
            )
        if not isinstance(acc["weight"], int) or not 1 <= acc["weight"] <= 10:
            raise ValueError(
                f"x_accounts[{i}] handle={acc['handle']}: weight debe ser int 1-10, "
                f"recibido {acc['weight']}"
            )


@lru_cache(maxsize=1)
def get_curated_accounts(
    path: str | Path | None = None,
) -> CuratedAccountsRegistry:
    """Carga el registro de cuentas curadas (con cache).

    Args:
        path: ruta al YAML. Default: data/social/curated_accounts.yaml

    Returns:
        CuratedAccountsRegistry con todas las cuentas + auto-flags.

    Raises:
        FileNotFoundError: si el archivo no existe.
        ValueError: si el YAML no pasa validación de estructura.
    """
    yaml_path = Path(path) if path else DEFAULT_CURATED_PATH

    if not yaml_path.exists():
        raise FileNotFoundError(
            f"curated_accounts.yaml no encontrado en {yaml_path}. "
            f"Crear desde la plantilla en /mnt/user-data/outputs/curated_accounts.yaml"
        )

    with open(yaml_path, encoding="utf-8") as f:
        data = yaml.safe_load(f)

    _validate_yaml_structure(data)

    accounts = [
        CuratedAccount(
            handle=acc["handle"],
            weight=acc["weight"],
            tier=acc["tier"],
            specialty=acc.get("specialty", []),
            language=acc.get("language", "unknown"),
            notes=acc.get("notes", ""),
        )
        for acc in data["x_accounts"]
    ]

    auto_flag_famous = data.get("auto_flag_famous", {})
    auto_flag_shorts = data.get("auto_flag_short_sellers", {})

    registry = CuratedAccountsRegistry(
        accounts=accounts,
        famous_bullish=auto_flag_famous.get("bullish_signal", []),
        famous_bearish=auto_flag_famous.get("bearish_signal", []),
        famous_thematic=auto_flag_famous.get("growth_thematic", []),
        short_sellers_critical=auto_flag_shorts.get("tier_critical", []),
        short_sellers_high=auto_flag_shorts.get("tier_high", []),
        short_sellers_medium=auto_flag_shorts.get("tier_medium", []),
        scoring_config=data.get("scoring", {}),
        x_backend=data.get("x_backend", {}).get("active", "disabled"),
        raw=data,
    )

    logger.info(
        f"curated_accounts cargado: {len(accounts)} cuentas "
        f"({len(registry.by_tier.get('S', []))} S, "
        f"{len(registry.by_tier.get('A', []))} A, "
        f"{len(registry.by_tier.get('B', []))} B), "
        f"{len(registry.short_seller_handles)} short sellers, "
        f"backend X = {registry.x_backend}"
    )
    return registry


def reload_curated_accounts(path: str | Path | None = None) -> CuratedAccountsRegistry:
    """Forzar reload (limpia cache). Útil después de editar el YAML."""
    get_curated_accounts.cache_clear()
    return get_curated_accounts(path)
