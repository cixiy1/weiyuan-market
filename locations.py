from pathlib import Path
import sys,os
FROZEN=getattr(sys,'frozen',False)
APP=Path(sys.executable).resolve().parents[2] if FROZEN else Path(__file__).resolve().parent/'未元行情.app'
ROOT=APP.parent
if FROZEN and not (ROOT/'runtime').is_dir():
    ROOT=Path.home()/'Library'/'Application Support'/'未元行情'
if '--self-check' in sys.argv:
    ROOT=Path(os.environ['VEIGHNA_TEST_HOME']).resolve()
