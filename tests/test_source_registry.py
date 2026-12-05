"""Every source's series ids have a registry yaml (a missing one fails the source silently)."""
from pipelines.core import registry
from pipelines.run import discover


def test_every_source_series_is_registered():
    specs = registry.all_series()
    missing = {name: [s for s in src.series_ids if s not in specs]
               for name, src in discover().items()}
    assert not {k: v for k, v in missing.items() if v}
