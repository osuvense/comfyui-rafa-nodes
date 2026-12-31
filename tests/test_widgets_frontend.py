# -*- coding: utf-8 -*-
"""El frontend de ComfyUI (1.49, migrateWidgetsValues) da por antiguo un workflow cuando el
número de valores guardados coincide con una «máscara» de entradas (widgets + forceInput, y
dos posiciones para las que declaran control_after_generate). Si coincide, borra los valores
que caen en las posiciones de las forceInput y todo se corre un puesto (03/12/2026: Ideas
mandó «nueva» como modelo de Claude). Este test calcula las dos cifras para cada nodo del repo
que tenga forceInput y exige que no coincidan.
Uso:  python3 tests/test_widgets_frontend.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import tempfile
import types

import test_prompt_studio as base_t
base_t.make_dir()
# folder_paths de mentira: algunos INPUT_TYPES listan archivos de ComfyUI
sys.modules.setdefault("folder_paths", types.SimpleNamespace(
    get_input_directory=lambda: tempfile.mkdtemp(), filter_files_content_types=lambda f, t: f,
    get_filename_list=lambda k: [], get_output_directory=lambda: tempfile.mkdtemp()))

import rafa_ideas, rafa_prompt_studio, rafa_prompt_studio_freefuse, rafa_video, rafa_resolution, rafa_cargar_modelo  # noqa: E402
import rafa_swap_pintado  # noqa: E402

WIDGET_TYPES = {"INT", "FLOAT", "STRING", "BOOLEAN"}


def cifras(input_types):
    defs = list((input_types.get("required") or {}).items()) + list((input_types.get("optional") or {}).items())
    mascara, valores, forzadas = 0, 0, 0
    for nombre, spec in defs:
        tipo = spec[0]
        opts = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
        es_widget = (isinstance(tipo, list) or tipo in WIDGET_TYPES) and not opts.get("forceInput")
        if opts.get("forceInput"):
            forzadas += 1
            mascara += 2 if opts.get("control_after_generate") else 1
            continue
        if not es_widget:
            continue
        mascara += 2 if opts.get("control_after_generate") else 1
        valores += 1
        if tipo == "INT" and (opts.get("control_after_generate") or nombre in ("seed", "noise_seed")):
            valores += 1  # el widget de control que añade el frontend
    return mascara, valores, forzadas


def test_ningun_nodo_dispara_la_migracion():
    malos = []
    for mod in (rafa_ideas, rafa_prompt_studio, rafa_prompt_studio_freefuse, rafa_video, rafa_resolution, rafa_cargar_modelo,
                rafa_swap_pintado):
        for nombre, cls in mod.NODE_CLASS_MAPPINGS.items():
            m, v, f = cifras(cls.INPUT_TYPES())
            if f and m == v:
                malos.append(f"{nombre} (máscara {m} = valores {v})")
    assert not malos, "El frontend se comerá un valor al cargar: " + ", ".join(malos)


if __name__ == "__main__":
    test_ningun_nodo_dispara_la_migracion()
    print("ok test_ningun_nodo_dispara_la_migracion")
