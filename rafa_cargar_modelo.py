# -*- coding: utf-8 -*-
"""
Cargar modelo sin carga dinámica (Rafa) — RafaCargarModeloSinDinamica (31/12/2026)

El «Load Diffusion Model» (UNETLoader) de siempre, con los mismos widgets y en el mismo orden, pero el
modelo se carga sin la carga dinámica de memoria de ComfyUI (dynamic VRAM, comfy-aimdo): con el
ModelPatcher clásico, como con --disable-dynamic-vram, solo para este modelo. Los demás modelos del mismo
pod (MiniMax H3 en la plantilla de vídeo) siguen con la carga dinámica, y no hay que reiniciar ComfyUI.

Para qué: FreeFuse en la ComfyUI 0.49.3 de las plantillas de vídeo. Medido el 31/12/2026 en una RTX 5090
(pod dj16gpz9a0w1i8) con la última imagen de Rafa (3 personajes, 1024×1360): con UNETLoader, 20 s por
paso y la GPU al 6 %; con este nodo, 0,97 s por paso (la imagen entera, 12 s con el modelo ya cargado) y
la misma escena que la original. Krea 2 sin FreeFuse va igual con los dos (0,3 s por paso) y H3 no
cambia (1,65 s por paso antes y después). La causa exacta dentro de la ruta dinámica de la 0.49.3 no está
aislada: no basta con que FreeFuse deje sus LoRAs en la CPU, porque la 0.34.0 también arranca con la carga
dinámica y allí FreeFuse va bien.

Cómo: el parámetro oficial `disable_dynamic` de `comfy.sd.load_diffusion_model`, el mismo camino que usa
ComfyUI cuando un nodo suyo necesita un modelo sin carga dinámica (TorchCompileModel, el multi-GPU y los
hooks del muestreador). Si la ComfyUI no lo admite, carga igual que UNETLoader. Tras cargar comprueba con
`is_dynamic()` lo que ha pasado de verdad y lo dice en el registro (aviso si el modelo sigue dinámico).

Sin dependencias al importar (torch, folder_paths y comfy se importan al usarlo): así se prueba sin ComfyUI.
"""
import inspect
import logging

TIPOS_PESO = ["default", "fp8_e4m3fn", "fp8_e4m3fn_fast", "fp8_e5m2"]

AYUDA = (
    "Como «Load Diffusion Model», pero este modelo se carga sin la carga dinámica de memoria de ComfyUI "
    "(como --disable-dynamic-vram, solo para él). Para FreeFuse en un pod de la plantilla de vídeo "
    "(ComfyUI 0.49.3): de 20 s a 1 s por paso. H3 y los demás modelos siguen con la carga dinámica."
)


def opciones_modelo(weight_dtype):
    """Las mismas model_options que UNETLoader para cada weight_dtype."""
    import torch

    opciones = {}
    if weight_dtype == "fp8_e4m3fn":
        opciones["dtype"] = torch.float8_e4m3fn
    elif weight_dtype == "fp8_e4m3fn_fast":
        opciones["dtype"] = torch.float8_e4m3fn
        opciones["fp8_optimizations"] = True
    elif weight_dtype == "fp8_e5m2":
        opciones["dtype"] = torch.float8_e5m2
    return opciones


def acepta_disable_dynamic(funcion):
    """True si la función acepta disable_dynamic (por nombre o con **kwargs, como un envoltorio de otro
    custom node); False si su firma no lo admite; None si no se puede leer la firma."""
    try:
        parametros = inspect.signature(funcion).parameters.values()
    except (TypeError, ValueError):
        return None
    return any(p.name == "disable_dynamic" or p.kind == inspect.Parameter.VAR_KEYWORD for p in parametros)


def carga_dinamica_activa():
    """True si esta ComfyUI arrancó con la carga dinámica."""
    try:
        import comfy.memory_management as mm

        return bool(getattr(mm, "aimdo_enabled", False))
    except Exception:
        return False


def es_dinamico(modelo):
    """True o False según el ModelPatcher; None si no se puede saber."""
    f = getattr(modelo, "is_dynamic", None)
    if not callable(f):
        return None
    try:
        return bool(f())
    except Exception:
        return None


class RafaCargarModeloSinDinamica:
    @classmethod
    def INPUT_TYPES(cls):
        import folder_paths

        return {
            "required": {
                "unet_name": (folder_paths.get_filename_list("diffusion_models"), {
                    "tooltip": "El modelo de difusión (carpeta diffusion_models), como en Load Diffusion Model."}),
                "weight_dtype": (TIPOS_PESO, {"advanced": True}),
            }
        }

    RETURN_TYPES = ("MODEL",)
    FUNCTION = "load_unet"
    CATEGORY = "rafa"
    DESCRIPTION = AYUDA

    def load_unet(self, unet_name, weight_dtype="default"):
        import folder_paths
        import comfy.sd

        opciones = opciones_modelo(weight_dtype)
        ruta = folder_paths.get_full_path_or_raise("diffusion_models", unet_name)
        cargar = comfy.sd.load_diffusion_model
        acepta = acepta_disable_dynamic(cargar)
        pedido = False
        if acepta is False:
            modelo = cargar(ruta, model_options=opciones)
        else:
            try:
                modelo = cargar(ruta, model_options=opciones, disable_dynamic=True)
                pedido = True
            except TypeError as e:
                if "disable_dynamic" not in str(e):
                    raise
                modelo = cargar(ruta, model_options=opciones)
        clase = type(modelo).__name__
        dinamico = es_dinamico(modelo)
        if dinamico:
            logging.warning("[Rafa] %s: SIGUE con la carga dinámica (%s)%s. FreeFuse irá lento en esta ComfyUI.",
                            unet_name, clase, "" if pedido else "; esta ComfyUI no admite disable_dynamic")
        elif carga_dinamica_activa():
            logging.info("[Rafa] %s: cargado sin la carga dinámica de memoria (%s); el resto de modelos la mantiene",
                         unet_name, clase)
        else:
            logging.info("[Rafa] %s: cargado (%s); esta ComfyUI arrancó sin carga dinámica", unet_name, clase)
        return (modelo,)


NODE_CLASS_MAPPINGS = {
    "RafaCargarModeloSinDinamica": RafaCargarModeloSinDinamica,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "RafaCargarModeloSinDinamica": "Cargar modelo sin carga dinámica (Rafa)",
}
