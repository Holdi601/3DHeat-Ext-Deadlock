import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import os

# No release check while testing.
os.environ["HEAT3D_NO_UPDATE"] = "1"
