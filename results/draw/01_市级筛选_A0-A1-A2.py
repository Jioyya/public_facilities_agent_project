from pathlib import Path
import sys
BASE=Path(__file__).resolve().parent
sys.path.insert(0,str(BASE))
from _run_results import main
if __name__=="__main__":main('01_市级筛选_A0-A1-A2')
