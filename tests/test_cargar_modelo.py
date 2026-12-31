# -*- coding: utf-8 -*-
"""Tests locales de RafaCargarModeloSinDinamica con un ComfyUI de mentira (sin torch ni GPU).
Uso:  python3 tests/test_cargar_modelo.py
"""
import logging
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

# torch, folder_paths y comfy de mentira
torch = types.ModuleType("torch")
torch.float8_e4m3fn = "f8e4"
torch.float8_e5m2 = "f8e5"
sys.modules["torch"] = torch

ARCHIVOS = ["snofsSexNudesAndOther_krea2TurboV14.safetensors", "krea2_raw_fp8_scaled.safetensors"]
folder_paths = types.ModuleType("folder_paths")
folder_paths.get_filename_list = lambda k: list(ARCHIVOS) if k == "diffusion_models" else []
folder_paths.get_full_path_or_raise = lambda k, f: "/modelos/%s/%s" % (k, f)
sys.modules["folder_paths"] = folder_paths

comfy = types.ModuleType("comfy")
comfy.sd = types.ModuleType("comfy.sd")
comfy.memory_management = types.ModuleType("comfy.memory_management")
comfy.memory_management.aimdo_enabled = True
sys.modules["comfy"] = comfy
sys.modules["comfy.sd"] = comfy.sd
sys.modules["comfy.memory_management"] = comfy.memory_management

import rafa_cargar_modelo as rc  # noqa: E402

LLAMADAS = []


class Patcher:
    def __init__(self, dinamico):
        self.dinamico = dinamico

    def is_dynamic(self):
        return self.dinamico


class ModelPatcher(Patcher):
    pass


def carga_nueva(unet_path, model_options={}, disable_dynamic=False):  # como la 0.34 y la 0.49.3
    LLAMADAS.append(("nueva", unet_path, dict(model_options), disable_dynamic))
    return ModelPatcher(dinamico=not disable_dynamic)


def carga_vieja(unet_path, model_options={}):  # una ComfyUI sin carga dinámica
    LLAMADAS.append(("vieja", unet_path, dict(model_options)))
    return ModelPatcher(dinamico=False)


def envoltorio(*args, **kwargs):  # otro custom node que envuelve la función
    return carga_nueva(*args, **kwargs)


class FirmaIlegible:  # no se puede leer su firma y no admite disable_dynamic
    __signature__ = "no es una firma"

    def __call__(self, unet_path, model_options=None):
        LLAMADAS.append(("ilegible", unet_path, dict(model_options or {})))
        return ModelPatcher(dinamico=False)


class Registro(logging.Handler):
    def __init__(self):
        super().__init__()
        self.mensajes = []

    def emit(self, record):
        self.mensajes.append((record.levelname, record.getMessage()))


def cargar(funcion, archivo=ARCHIVOS[0], tipo="default"):
    LLAMADAS.clear()
    comfy.sd.load_diffusion_model = funcion
    reg = Registro()
    logging.getLogger().addHandler(reg)
    logging.getLogger().setLevel(logging.INFO)
    try:
        out = rc.RafaCargarModeloSinDinamica().load_unet(archivo, tipo)
    finally:
        logging.getLogger().removeHandler(reg)
    return out, reg.mensajes


def test_widgets_como_unetloader():
    req = rc.RafaCargarModeloSinDinamica.INPUT_TYPES()["required"]
    assert list(req) == ["unet_name", "weight_dtype"]  # mismo orden que UNETLoader: widgets_values intercambiables
    assert req["unet_name"][0] == ARCHIVOS
    assert req["weight_dtype"][0] == ["default", "fp8_e4m3fn", "fp8_e4m3fn_fast", "fp8_e5m2"]
    assert req["weight_dtype"][1].get("advanced") is True
    assert rc.RafaCargarModeloSinDinamica.RETURN_TYPES == ("MODEL",)


def test_sin_carga_dinamica_cuando_se_puede():
    (modelo,), msgs = cargar(carga_nueva)
    assert LLAMADAS == [("nueva", "/modelos/diffusion_models/" + ARCHIVOS[0], {}, True)]
    assert modelo.is_dynamic() is False
    assert any(n == "INFO" and "sin la carga dinámica" in m and "ModelPatcher" in m for n, m in msgs), msgs


def test_comfy_sin_el_parametro_carga_normal():
    (modelo,), msgs = cargar(carga_vieja, ARCHIVOS[1])
    assert LLAMADAS == [("vieja", "/modelos/diffusion_models/" + ARCHIVOS[1], {})]
    assert not any(n == "WARNING" for n, m in msgs), msgs


def test_envoltorio_con_kwargs_pasa_el_parametro():
    (modelo,), msgs = cargar(envoltorio)
    assert LLAMADAS[0][3] is True and modelo.is_dynamic() is False


def test_firma_ilegible_reintenta_sin_el_parametro():
    assert rc.acepta_disable_dynamic(FirmaIlegible()) is None
    (modelo,), msgs = cargar(FirmaIlegible())
    assert LLAMADAS == [("ilegible", "/modelos/diffusion_models/" + ARCHIVOS[0], {})]


def test_otro_typeerror_no_se_tapa():
    def rota(unet_path, model_options={}, disable_dynamic=False):
        raise TypeError("fallo de verdad al leer el archivo")
    try:
        cargar(rota)
        assert False, "tenía que propagar el TypeError"
    except TypeError as e:
        assert "fallo de verdad" in str(e)


def test_aviso_si_sigue_dinamico():
    def ignora(unet_path, model_options={}, disable_dynamic=False):  # acepta el parámetro pero no lo cumple
        return Patcher(dinamico=True)
    (modelo,), msgs = cargar(ignora)
    assert any(n == "WARNING" and "SIGUE con la carga dinámica" in m for n, m in msgs), msgs


def test_tipos_de_peso_como_unetloader():
    assert rc.opciones_modelo("default") == {}
    assert rc.opciones_modelo("fp8_e4m3fn") == {"dtype": "f8e4"}
    assert rc.opciones_modelo("fp8_e4m3fn_fast") == {"dtype": "f8e4", "fp8_optimizations": True}
    assert rc.opciones_modelo("fp8_e5m2") == {"dtype": "f8e5"}
    cargar(carga_nueva, ARCHIVOS[0], "fp8_e4m3fn_fast")
    assert LLAMADAS[0][2] == {"dtype": "f8e4", "fp8_optimizations": True} and LLAMADAS[0][3] is True


def test_registro_sin_carga_dinamica_activa():
    comfy.memory_management.aimdo_enabled = False
    try:
        (modelo,), msgs = cargar(carga_nueva)
        assert LLAMADAS[0][3] is True  # se pide igual: sin carga dinámica es lo mismo que la carga normal
        assert any("arrancó sin carga dinámica" in m for n, m in msgs), msgs
    finally:
        comfy.memory_management.aimdo_enabled = True


def test_registrado_en_el_paquete():
    assert "RafaCargarModeloSinDinamica" in rc.NODE_CLASS_MAPPINGS
    assert rc.NODE_DISPLAY_NAME_MAPPINGS["RafaCargarModeloSinDinamica"] == "Cargar modelo sin carga dinámica (Rafa)"
    init = open(os.path.join(HERE, "..", "__init__.py"), encoding="utf-8").read()
    assert "from .rafa_cargar_modelo import NODE_CLASS_MAPPINGS" in init
    assert "**CARGAR_MODELO_MAPPINGS" in init and "**CARGAR_MODELO_DISPLAY" in init


if __name__ == "__main__":
    for nombre, f in sorted(globals().items()):
        if nombre.startswith("test_") and callable(f):
            f()
            print("ok", nombre)
