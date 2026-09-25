# -*- coding: utf-8 -*-
from pathlib import Path
HERE = Path("test/corpus")
months = ["M1","M2","M3","M4","M5","M6","M7","M8","M9","M10","M11","M12"]
total = 0
for m in months:
    p = HERE / f"{m}_pilot.json"
    t = p.read_text(encoding="utf-8")
    n = t.count("好哒")
    t = t.replace("好哒", "好呀")
    p.write_text(t, encoding="utf-8")
    total += n
    print(f"{m}: {n}")
print("total replaced:", total)
