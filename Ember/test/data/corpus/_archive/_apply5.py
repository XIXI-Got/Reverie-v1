# -*- coding: utf-8 -*-
import json
from pathlib import Path
f = Path("test/corpus/M3_pilot.json")
text = f.read_text(encoding="utf-8")
pairs = [
    ("一直做学术的话，大概会写很多这种五条。躲开的话，可能少写，可我又不知道自己会不会惦记。",
     "要是以后一直做学术，大概会经常像这样把卡住的地方写成几条说明。要是离开学术，可能写得少，可我又不知道自己会不会还是想写。"),
    ("五条和总图这两件都落地了。有点困了，明早再聊呀。",
     "那五条说明写完了，总图也发出去了，这两件事都做完了。有点困了，明早再聊呀。"),
    ("这样只看分组，我越来越能停得住了。",
     "像这样只帮她看分组有没有对，不帮她做别的，我越来越能管住自己了。"),
    ("比上次像人话。我没有再严，只说能看，他松了口气。",
     "比上次写得像正常人说的话了。我没有再凶她，只说这次能看了，他松了口气。"),
    ("说「能看」就够了，他这口气一松，说明上次那下是真戳到了。严一次再松一次，比一直绷着有用。",
     "说「能看」就够了，他这口气一松，说明上次那下是真戳到了。偶尔认真管一下，比天天绷着脸有用。"),
]
miss=[]
for o,n in pairs:
    if o not in text: miss.append(o[:16])
    text=text.replace(o,n)
f.write_text(text, encoding="utf-8")
json.loads(text)
print("applied", len(pairs), "missing:", miss)
