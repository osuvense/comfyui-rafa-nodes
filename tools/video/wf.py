# -*- coding: utf-8 -*-
"""Genera los workflows definitivos de video en formato API (se cargan en ComfyUI arrastrando el JSON):

  7 Animar con receta (API).json : Cargar imagen con receta -> Prompt de video -> Rapid AIO V10 -> MMAudio -> mp4 con audio
  8 Video largo (API).json       : N tramos encadenados por el ultimo fotograma (Elegir tramo por tramo), CLIP vision
                                   de la imagen original, ultimo fotograma refinado con Krea 2 + LoRAs de la receta,
                                   cosidos quitando el primer fotograma de cada tramo, y audio sobre el total.

El grafo sale de rafa_video_grafos.py (el mismo que usa la app).
Decisiones de Rafa: 07/11 V10, sin NAG, prompt y audio del nodo, video largo por ultimo fotograma;
08/11 (visor_cara) prompts «solo los que se ven» + CLIP original + refinado Krea 0,25 (k5).

  python3 wf.py --dest /workspace/apps/comfy/user/default/workflows [--tramos 3] [--refinar 0.25] [--clip original]
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import rafa_video_grafos as RG  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--dest", default="/workspace/apps/comfy/user/default/workflows")
ap.add_argument("--tramos", type=int, default=3)
ap.add_argument("--clip", default="original", choices=["original", "ultimo"])
ap.add_argument("--frames", type=int, default=81)
ap.add_argument("--refinar", type=float, default=RG.REFINAR_DEFECTO)
ap.add_argument("--imagen", default="example.png")
a = ap.parse_args()


def T(g, nid, cls, titulo, **ins):
    g[str(nid)] = {"class_type": cls, "inputs": ins, "_meta": {"title": titulo}}


def cabecera(g, segmentos):
    T(g, 8, "RafaCargarReceta", "Imagen a animar (sube aquí la imagen generada: trae su receta)", image=a.imagen)
    T(g, 2, "RafaPromptVideo", "Prompt de vídeo: escribe aquí qué quieres que pase (vacío = sigue la acción)",
      movimiento="", perfil_video="wan22_i2v", camara="fija", intensidad="intensa", nsfw="explicit",
      duracion_s=round(a.frames / 24, 2), con_audio=True, segmentos=segmentos, creatividad=0.7, seed=0,
      imagen=["8", 0], receta=["8", 1], perfil_audio="mmaudio", api_key="", modelo_claude="claude-sonnet-4-6", extra="")
    T(g, 3, "ShowText|pysssss", "Razonamiento y avisos del prompt", text=["2", 4])
    T(g, 5, "ShowText|pysssss", "Prompt de vídeo", text=["2", 0])
    T(g, 6, "ShowText|pysssss", "Prompt de audio", text=["2", 2])


def guardar(g, nombre):
    rotos = RG.enlaces_rotos(g)
    assert not rotos, rotos
    p = os.path.join(a.dest, nombre)
    json.dump(g, open(p, "w"), ensure_ascii=False, indent=1)
    return p


os.makedirs(a.dest, exist_ok=True)
g = {}
cabecera(g, 1)
RG.grafo_video(g, ["8", 0], [["2", 0]], ["2", 1], ["2", 2], ["2", 3], ["8", 1], frames=a.frames, refinar=0,
               prefijo="video/animar", titulos_prompt=["Prompt de vídeo"])
p7 = guardar(g, "7 Animar con receta (API).json")

g = {}
cabecera(g, a.tramos)
T(g, 21, "ShowText|pysssss", "Prompts de los tramos", text=["2", 5])
prompts = []
for i in range(1, a.tramos + 1):
    T(g, 29 + i, "RafaElegirTramo", "Tramo %d: su prompt" % i, segmentos=["2", 5], numero=i)
    prompts.append([str(29 + i), 0])
RG.grafo_video(g, ["8", 0], prompts, ["2", 1], ["2", 2], ["2", 3], ["8", 1], frames=a.frames, refinar=a.refinar,
               clip=a.clip, prefijo="video/largo")
p8 = guardar(g, "8 Video largo (API).json")
print("ok", p7, p8, "| clip", a.clip, "| frames", a.frames, "| tramos", a.tramos, "| refinar", a.refinar,
      "| duracion", RG.duracion(a.frames, a.tramos), "s")
