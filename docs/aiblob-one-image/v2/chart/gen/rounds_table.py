"""Print one markdown row per recorded round: app, round, total, eight scores, false beliefs."""
import json
import re
from pathlib import Path

C = ["purpose", "users_and_interaction", "how_to_run", "entry_to_exit", "parts_and_roles", "own_vs_external", "rules", "breaks"]
root = Path(__file__).resolve().parents[1] / "rounds"
for app in ("flask", "aigource", "aiblob"):
    for f in sorted((root / app).glob("r*.score.json"), key=lambda p: int(re.search(r"r(\d+)", p.name).group(1))):
        s = json.loads(f.read_text())
        print(f"| {app} | {f.name.split('.')[0]} | {s['total']} | {' '.join(str(s['scores'][c]['score']) for c in C)} | {len(s['false_beliefs'])} |")
