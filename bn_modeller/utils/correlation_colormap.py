"""Shared correlation colormap resolution.

The dependency table cells and the correlation heatmap both color
correlations with a matplotlib colormap whose name is stored under the
``depTable/colormap`` settings key (see
:class:`~bn_modeller.utils.settings_service.SettingsService`).

This module imports matplotlib, so it must never be imported from the
eagerly loaded data-layer modules in :mod:`bn_modeller.models` (only the
lazily loaded styled model and widget code may pull it in).
"""

import matplotlib as mpl

CORRELATION_COLORMAP_KEY = "depTable/colormap"
DEFAULT_CORRELATION_COLORMAP = "coolwarm"


def resolve_colormap(name):
    """Resolve a colormap name, falling back to the default when invalid.

    Args:
        name (str): Matplotlib colormap name from user-editable settings.

    Returns:
        matplotlib.colors.Colormap: Resolved colormap object.
    """
    try:
        return mpl.colormaps[name]
    except (KeyError, TypeError, ValueError):
        return mpl.colormaps[DEFAULT_CORRELATION_COLORMAP]
