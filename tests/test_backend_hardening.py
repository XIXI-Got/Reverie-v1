#!/usr/bin/env python3
"""Backend hardening tests."""
import json, os, shutil, sys, tempfile, threading
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
EMBER = ROOT / "Ember"
for p in (EMBER, EMBER/"core", EMBER/"stores", EMBER/"routers"): sys.path.insert(0, str(p))
tmp_root = tempfile.mkdtemp(prefix="reverie_hardening_")
tmp_buckets = os.path.join(tmp_root, "buckets")
tmp_config = os.path.join(tmp_root, "config.ember.yaml")
os.makedirs(tmp_buckets, exist_ok=True)
open(tmp_config,"w",encoding="utf-8").write("buckets_dir: buckets\ndehydration:\n  model: test-model\n  base_url: http://localhost\nembedding:\n  enabled: false\n  model: test-embed\n")
os.environ.update({"REVERIE_BUCKETS_DIR":tmp_buckets,"EMBER_CONFIG":tmp_config,"REVERIE_CONFIG":tmp_config,"REVERIE_API_KEY":"","REVERIE_EMBEDDING_API_KEY":""})
import api
from fastapi.testclient import TestClient
if api.embedding_engine: api.embedding_engine.client=None; api.embedding_engine.enabled=False
passed=failed=0
def check(name,cond,details=""):
 global passed,failed
 if cond: print(f"[PASS] {name}"); passed+=1
 else: print(f"[FAIL] {name}"); print(f"       {details}") if details else None; failed+=1
print("="*64); print("BACKEND HARDENING TESTS"); print(f"Temp vault: {tmp_buckets}"); print("="*64)
setup=TestClient(api.app); check("setup", setup.post("/api/auth/setup",json={"password":"testpass123"}).status_code==200)
anon=TestClient(api.app)
r=anon.post("/api/config",json={"dehydration":{"model":"evil-model"}}); check("POST /api/config no auth 401", r.status_code==401, str(r.status_code))
r=anon.patch("/api/config/embedding-enabled",json={"enabled":False}); check("PATCH embedding no auth 401", r.status_code==401)
r=anon.post("/api/memory-groups/mg_x/style-profile/calibrate",json={}); check("calibrate style no auth 401", r.status_code==401, str(r.status_code))
r=anon.post("/api/memory-groups/mg_x/style-profile/apply",json={"action":"apply"}); check("apply style no auth 401", r.status_code==401, str(r.status_code))
check("GET /api/config no auth 200", anon.get("/api/config").status_code==200)
check("GET /api/status no auth 401", anon.get("/api/status").status_code==401)
check("GET /api/health no auth 200", anon.get("/api/health").status_code==200)
r=anon.get("/api/ready"); check("GET /api/ready no auth 200", r.status_code==200 and r.json().get("success") is True, str(r.status_code))
r=anon.post("/api/maintenance/reset-chains",json={}); check("reset-chains no confirm 401or400", r.status_code in (400,401), str(r.status_code))
login=setup.post("/api/auth/login",json={"password":"testpass123"}); token=(login.json().get("data") or {}).get("token","")
auth0=TestClient(api.app)
r=auth0.post("/api/maintenance/reset-chains",headers={"Authorization":f"Bearer {token}"},json={})
check("reset-chains auth no confirm 400", r.status_code==400, str(r.status_code)+str(r.json()))
r=auth0.post("/api/maintenance/reset-chains",headers={"Authorization":f"Bearer {token}"},json={"confirm":True})
check("reset-chains confirm 200", r.status_code==200 and r.json().get("success") is True, str(r.status_code))
check("GET /api/status with auth 200", auth0.get("/api/status",headers={"Authorization":f"Bearer {token}"}).status_code==200)
import env_config; tmp_env=os.path.join(tmp_root,".env"); real=env_config.project_env_path; env_config.project_env_path=lambda: tmp_env
auth=TestClient(api.app); r=auth.post("/api/config",headers={"Authorization":f"Bearer {token}"},json={"dehydration":{"api_key":"sk-test-llm-secret"},"embedding":{"api_key":"sk-test-embed-secret"}})
env_config.project_env_path=real; check("POST /api/config auth 200", r.status_code==200)
yaml=open(tmp_config,encoding="utf-8").read(); check("yaml no secrets", "sk-test-llm-secret" not in yaml and "sk-test-embed-secret" not in yaml)
env=Path(tmp_env).read_text(encoding="utf-8") if os.path.isfile(tmp_env) else ""
check("env llm key", "REVERIE_API_KEY=sk-test-llm-secret" in env.replace(chr(34),""))
check("env embed key", "REVERIE_EMBEDDING_API_KEY=sk-test-embed-secret" in env.replace(chr(34),""))
from chain_store import ChainStore; from utils import load_config
cfg=load_config(tmp_config); cfg["buckets_dir"]=tmp_buckets; cid="chain_concurrent_test"; cpath=os.path.join(tmp_buckets,"chains",cid+".json"); os.makedirs(os.path.dirname(cpath),exist_ok=True)
write_errors=[]
def writer(w):
 s=ChainStore(cfg)
 for i in range(50):
  c=s.get(cid) or {"id":cid,"title":"c","nodes":[{"index":1,"role":"user","content":"hi"}]}
  c["worker"]=w; c["round"]=i
  try: s.save(c)
  except Exception as e: write_errors.append(repr(e))
ts=[threading.Thread(target=writer,args=(w,)) for w in range(2)]
[t.start() for t in ts]; [t.join() for t in ts]
ok=False
if os.path.isfile(cpath):
 try: d=json.load(open(cpath,encoding="utf-8")); ok=d.get("id")==cid
 except json.JSONDecodeError: pass
check("concurrent chain json", ok, cpath)
check("concurrent chain no write loss", not write_errors, "; ".join(write_errors[:3]))
print("="*64); print(f"Results: {passed} passed, {failed} failed"); print("="*64)
try: shutil.rmtree(tmp_root)
except OSError: pass
sys.exit(1 if failed else 0)
