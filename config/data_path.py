from pathlib import Path

WORK_DIR = Path.cwd()
SEARCH_DIR = WORK_DIR / "data" / "search"
DATA_DIR = WORK_DIR / "data"
DATA_DIR_RAW = DATA_DIR / "raw"
DEPLOYMENT_DIR = Path(__file__).resolve().parents[1] / "deployment"
