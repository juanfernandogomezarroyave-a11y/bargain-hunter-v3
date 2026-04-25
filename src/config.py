"""
Config loader centralizado.

Uso:
    from src.config import load_config, get_profile_weights

    cfg = load_config()
    weights = get_profile_weights(cfg)
"""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger(__name__)

# Raíz del proyecto (2 niveles arriba de este archivo: src/config.py → project_root)
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.yaml"


@lru_cache(maxsize=1)
def load_config(config_path: str | Path | None = None) -> dict[str, Any]:
    """Carga config.yaml con cache (solo se lee 1 vez por ejecución).

    Args:
        config_path: Ruta opcional al archivo. Si es None usa config.yaml en raíz.

    Returns:
        Dict con toda la configuración parseada.

    Raises:
        FileNotFoundError: Si no existe el archivo.
        ValueError: Si la config no pasa validación.
    """
    path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH

    if not path.exists():
        raise FileNotFoundError(
            f"Config no encontrada en {path}. "
            f"Asegúrate de ejecutar desde la raíz del proyecto."
        )

    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    _validate_config(cfg)
    logger.info(f"Config cargada desde {path} (perfil activo: {cfg['active_profile']})")
    return cfg


def _validate_config(cfg: dict[str, Any]) -> None:
    """Valida que la config tenga la estructura mínima requerida."""
    required_keys = ["universe", "active_profile", "profiles", "thresholds", "classification"]
    for key in required_keys:
        if key not in cfg:
            raise ValueError(f"Config inválida: falta clave '{key}'")

    active = cfg["active_profile"]
    if active not in cfg["profiles"]:
        raise ValueError(
            f"active_profile='{active}' no está definido en 'profiles'. "
            f"Perfiles disponibles: {list(cfg['profiles'].keys())}"
        )

    # Validar que los pesos de cada perfil sumen 100
    for profile_name, profile in cfg["profiles"].items():
        weights = profile.get("weights", {})
        total = sum(weights.values())
        if abs(total - 100) > 0.01:
            raise ValueError(
                f"Perfil '{profile_name}': pesos suman {total}, deberían sumar 100"
            )


def get_profile_weights(cfg: dict[str, Any] | None = None) -> dict[str, int]:
    """Retorna los pesos del perfil activo."""
    if cfg is None:
        cfg = load_config()
    active = cfg["active_profile"]
    return cfg["profiles"][active]["weights"]


def get_threshold(indicator: str, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Retorna los umbrales de un indicador específico."""
    if cfg is None:
        cfg = load_config()
    if indicator not in cfg["thresholds"]:
        raise KeyError(f"Indicador '{indicator}' no tiene umbrales definidos en config")
    return cfg["thresholds"][indicator]


def get_classification(score: float, cfg: dict[str, Any] | None = None) -> dict[str, str]:
    """Dado un score 0-100 retorna su clasificación (label + action)."""
    if cfg is None:
        cfg = load_config()

    # Ordenar por min_score descendente y tomar el primero que cumpla
    sorted_classes = sorted(
        cfg["classification"].items(),
        key=lambda kv: kv[1]["min_score"],
        reverse=True,
    )
    for _class_key, class_def in sorted_classes:
        if score >= class_def["min_score"]:
            return class_def
    return sorted_classes[-1][1]  # fallback al peor
