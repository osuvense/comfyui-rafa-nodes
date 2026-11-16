# -*- coding: utf-8 -*-
"""Tests de la app (sin red ni GPU): galeria, receta, preparar video (Claude falso) y grafo de animar.
Uso: python3 tests/test_app.py"""
import json, os, sys, tempfile, types
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, "..")); sys.path.insert(0, HERE)
import test_prompt_studio as base_t
base_t.make_dir()
D = tempfile.mkdtemp(); os.environ["RAFA_SALIDAS"] = D; os.environ["RAFA_RECETAS_DIR"] = tempfile.mkdtemp()
from PIL import Image, PngImagePlugin
import rafa_prompt_studio as rps
os.makedirs(os.path.join(D, "krea"), exist_ok=True)
meta = PngImagePlugin.PngInfo()
meta.add_text("prompt", json.dumps({"3": {"class_type": "RafaPromptStudio", "inputs": {"escena": "Alfa en un sofa", "personaje_1": "alfa", "seed": 1}}}))
Image.new("RGB", (64, 96), (90, 60, 40)).save(os.path.join(D, "krea", "a.png"), pnginfo=meta)
os.makedirs(os.path.join(D, "_diag")); Image.new("RGB", (8, 8)).save(os.path.join(D, "_diag", "x.png"))
from app import servidor as S
OK = 0
def check(c, m):
    global OK
    assert c, m; OK += 1
g = S.galeria()
check([x["rel"] for x in g] == ["krea/a.png"], g)
try:
    S.ruta_segura("../etc/passwd"); check(False, "debia fallar")
except ValueError:
    OK += 1
r = S.receta("krea/a.png"); check(r["escena"] == "Alfa en un sofa" and r["personajes"] == ["alfa"], r)
PV = "The heavy man on the sofa rocks his hips in a steady fast rhythm, belly bouncing, moaning with his mouth open, his body pressing into the cushions, sweat on his skin."
fake = base_t.FakeClient([json.dumps({"accion_vista": "x", "personas": 1, "prompt_video": PV, "negative_extra": "",
                                      "prompt_audio": "male moans, sofa creaking", "negative_audio": "", "razonamiento": "ok"})])
rps.anthropic = types.SimpleNamespace(Anthropic=lambda api_key: fake); os.environ["ANTHROPIC_API_KEY"] = "k"
p = S.preparar_video("krea/a.png")
check(p["prompt_video"].startswith("The heavy man") and p["segmentos"] and p["receta"]["origen"].startswith("studio"), p)
check(fake.calls[0]["messages"][0]["content"][0]["type"] == "image", "la imagen va a Claude")
gr = S.grafo_animar("app_a.png", p, 7, 832, 480)
check(gr["8"]["inputs"]["image"] == "app_a.png" and gr["100"]["inputs"]["text"] == p["prompt_video"], "inyeccion")
check(gr["101"]["inputs"]["width"] == 832 and gr["102"]["inputs"]["seed"] == 7, "tamano y seed")
check(not any(n["class_type"] == "RafaPromptVideo" for n in gr.values()), "sin nodos de Claude en el grafo del pod")
check("60" not in gr and gr["92"]["inputs"]["duration"] == 3.375, "un clip: sin refinado, 81 fotogramas de audio")
bad = [(k, i) for k, n in gr.items() for i, v in n["inputs"].items() if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and v[0] not in gr]
check(not bad, bad)
pl = dict(p, segmentos=["tramo uno", "tramo dos", "tramo tres"])
gl = S.grafo_animar("app_a.png", pl, 7, 480, 832, '{"personajes": [], "loras": []}')
check([gl[k]["inputs"]["text"] for k in ("100", "120", "140")] == pl["segmentos"], "largo: un prompt por tramo")
check(all(gl[k]["inputs"]["clip_vision_output"] == ["13", 0] for k in ("101", "121", "141")), "largo: CLIP de la original")
check(gl["121"]["inputs"]["start_image"] == ["113", 0] and gl["111"]["inputs"]["denoise"] == 0.25, "largo: arranca del refinado Krea")
check(gl["63"]["class_type"] == "RafaLorasReceta" and "133" in gl and "153" not in gl, "largo: refina entre tramos, no tras el ultimo")
check(gl["92"]["inputs"]["duration"] == 10.042 and gl["94"]["inputs"]["filename_prefix"] == "video/largo", "largo: audio y nombre")
check(not [(k, i) for k, n in gl.items() for i, v in n["inputs"].items() if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and v[0] not in gl], "largo: enlaces")
from fastapi.testclient import TestClient
c = TestClient(S.app)
check(c.get("/").status_code == 200 and "Preparar vídeo" in c.get("/").text, "pagina")
check(c.get("/api/galeria").json()[0]["rel"] == "krea/a.png", "api galeria")
check(c.get("/api/imagen", params={"rel": "krea/a.png", "lado": 32}).headers["content-type"] == "image/jpeg", "miniatura")
check(c.get("/api/config").json()["comfy"] is None, "sin pod")
check(c.post("/api/animar", json={"rel": "krea/a.png", "prep": p}).status_code == 400, "animar sin pod = 400")
# pod en caliente
check(S.normalizar_pod("https://51fi942gv85ms2-8888.proxy.runpod.net/lab") == "https://51fi942gv85ms2-5555.proxy.runpod.net", "jupyter -> comfy")
check(S.normalizar_pod("51fi942gv85ms2") == "https://51fi942gv85ms2-5555.proxy.runpod.net", "solo id")
S.POD_PATH = os.path.join(tempfile.mkdtemp(), "_pod.json")
r = S.poner_pod("51fi942gv85ms2", comprobar=False)
check(S.comfy_url() == "https://51fi942gv85ms2-5555.proxy.runpod.net" and c.get("/api/config").json()["comfy"], "pod guardado")
S.poner_pod("", comprobar=False); check(S.comfy_url() == "", "pod quitado")
print(f"OK {OK}")
