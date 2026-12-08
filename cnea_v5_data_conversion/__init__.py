"""Read-only-source CNEA v5 ADC conversion to resumable floating-point HDF5."""
from .conversion import convert_adc, inspect_source
from .validation import verify_raw
from .kilosort import export_kilosort, probe_geometry

__version__ = '2.0.1'  # Distribution version; converter/checkpoint version is separate.

__all__ = ['convert_adc', 'inspect_source', 'verify_raw', 'export_kilosort', 'probe_geometry', '__version__']
