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
# Sin pod: que no cuente el _pod.json que deje la app en esta máquina (25/12/2026)
S.POD_PATH = os.path.join(tempfile.mkdtemp(), "_pod.json"); os.environ.pop("RAFA_COMFY_URL", None)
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
import rafa_video as rv
PV = (rv.PRIMERA_LINEA_I2V + "\n\nintegrated_multimodal_description: [Shot 1] The heavy man on the sofa rocks his hips in a steady "
      "fast rhythm, belly bouncing, moaning with his mouth open, his body pressing into the cushions, sweat on his skin. "
      "The camera holds a static shot. " + rv.FRASE_ADULTOS + "\noverall_soundscape: Sofa creaking, his moans.\nnon_diegetic_music: N/A")
fake = base_t.FakeClient([json.dumps({"accion_vista": "x", "personas": 1, "prompt_h3": PV, "negative_extra": "",
                                      "guion": "0-10 s: se mueve en el sofá.", "dialogos": [], "razonamiento": "ok"})])
rps.anthropic = types.SimpleNamespace(Anthropic=lambda api_key: fake); os.environ["ANTHROPIC_API_KEY"] = "k"
p = S.preparar_video("krea/a.png")
check("The heavy man" in p["prompt_h3"] and p["prompt_video"] == p["prompt_h3"] and p["fotogramas"] == 243
      and p["receta"]["origen"].startswith("studio"), p)
check(fake.calls[0]["messages"][0]["content"][0]["type"] == "image", "la imagen va a Claude")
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
