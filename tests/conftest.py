import os
import sys
import tempfile
from pathlib import Path

import pytest

# Isolated small dataset: never touches the real data/ folder.
_TMP = Path(tempfile.mkdtemp(prefix="freightiq-test-"))
os.environ["FREIGHTIQ_DATA_DIR"] = str(_TMP)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture(scope="session")
def built():
    from freightiq import pipeline
    return pipeline.run(shipments=6000, days=400, seed=11, train=True, log=lambda *_: None)
