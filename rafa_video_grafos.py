# -*- coding: utf-8 -*-
"""Grafo de video (formato API de ComfyUI) compartido por los WF 7/8 (tools/video/wf.py) y la app (app/servidor.py).

Receta ganadora del 08/11 (visor_cara, veredicto de Rafa: k5 > k3 > k4):
  - Wan 2.2 Rapid AIO V10, 4 pasos, CFG 1, shift 8, 24 fps.
  - Video largo = N tramos encadenados por el ultimo fotograma; cada tramo usa el CLIP vision de la imagen ORIGINAL
    (ancla la identidad y evita la «cara de la nada»).
  - Entre tramos, el ultimo fotograma se refina con Krea 2 (SNOFS Turbo) + los LoRAs Krea2 de la receta, denoise 0,25
    (nodo «Refinado Krea: LoRAs de la receta (Rafa)»).
  - Se cose quitando el primer fotograma de cada tramo (repite el anterior) y MMAudio pone el audio sobre el total.

Cada texto (prompt de tramo, negativo, audio, receta) puede ser un literal o un enlace [nodo, salida].
Sin dependencias de ComfyUI: se importa en el Mac.
"""
from typing import Any, Dict, List, Optional

V10 = "wan2.2-i2v-rapid-aio-v10-nsfw.safetensors"
KREA_UNET = "snofsSexNudesAndOther_krea2TurboV14.safetensors"
KREA_CLIP = "qwen3vl_4b_fp8_scaled.safetensors"
KREA_VAE = "qwen_image_vae.safetensors"
REFINAR_DEFECTO = 0.25


def _n(g: Dict[str, Any], nid, cls: str, titulo: str, **ins) -> List[Any]:
    g[str(nid)] = {"class_type": cls, "inputs": ins, "_meta": {"title": titulo}}
    return [str(nid), 0]


def duracion(frames: int, tramos: int, fps: float = 24.0) -> float:
    return round((frames + (tramos - 1) * (frames - 1)) / fps, 3)


def grafo_video(g: Dict[str, Any], imagen: List[Any], prompts: List[Any], negativo: Any, audio: Any = "",
                audio_neg: Any = "", receta: Any = "", seed: int = 42, w: int = 480, h: int = 832, frames: int = 81,
                refinar: float = REFINAR_DEFECTO, clip: str = "original", prefijo: str = "video/largo",
                con_audio: bool = True, titulos_prompt: Optional[List[str]] = None) -> Dict[str, Any]:
    """Anade a g el grafo de video desde el enlace 'imagen' (IMAGE). Con un solo prompt = un clip (sin refinado)."""
    n = len(prompts)
    if n < 1:
        raise ValueError("Hace falta al menos un prompt")
    _n(g, 1, "CheckpointLoaderSimple", "Modelo: Wan 2.2 Rapid AIO V10 NSFW", ckpt_name=V10)
    _n(g, 4, "ModelSamplingSD3", "Shift 8", shift=8.0, model=["1", 0])
    _n(g, 7, "CLIPVisionLoader", "CLIP vision H", clip_name="clip_vision_h.safetensors")
    _n(g, 10, "ImageScale", "%d×%d" % (w, h), image=imagen, upscale_method="lanczos", width=w, height=h, crop="center")
    _n(g, 12, "CLIPTextEncode", "Negativo (a CFG 1 apenas actúa; sin NAG por decisión de Rafa)", text=negativo,
       clip=["1", 1])
    _n(g, 13, "CLIPVisionEncode", "CLIP vision de la imagen original (todos los tramos)", crop="center",
       clip_vision=["7", 0], image=["10", 0])
    refina = refinar > 0 and n > 1
    if refina:
        _n(g, 60, "UNETLoader", "Refinado: Krea 2 (SNOFS Turbo)", unet_name=KREA_UNET, weight_dtype="default")
        _n(g, 61, "CLIPLoader", "Refinado: encoder de Krea 2", clip_name=KREA_CLIP, type="krea2", device="default")
        _n(g, 62, "VAELoader", "Refinado: VAE de Krea 2", vae_name=KREA_VAE)
        _n(g, 63, "RafaLorasReceta", "Refinado: LoRAs Krea2 de los personajes de la receta", model=["60", 0],
           receta=receta)
        _n(g, 64, "CLIPTextEncode", "Refinado: texto (personajes de la receta)", text=["63", 1], clip=["61", 0])
        _n(g, 65, "ConditioningZeroOut", "Refinado: negativo vacío", conditioning=["64", 0])
    inicio, total = ["10", 0], None
    for i, txt in enumerate(prompts):
        b = 100 + i * 20
        tit = (titulos_prompt[i] if titulos_prompt and i < len(titulos_prompt) else "Tramo %d: prompt" % (i + 1))
        _n(g, b, "CLIPTextEncode", tit, text=txt, clip=["1", 1])
        cv = ["13", 0]
        if clip == "ultimo" and i > 0:
            cv = _n(g, b + 8, "CLIPVisionEncode", "Tramo %d: CLIP vision del último fotograma" % (i + 1),
                    crop="center", clip_vision=["7", 0], image=inicio)
        _n(g, b + 1, "WanImageToVideo", "Tramo %d" % (i + 1), width=w, height=h, length=frames, batch_size=1,
           positive=[str(b), 0], negative=["12", 0], vae=["1", 2], clip_vision_output=cv, start_image=inicio)
        _n(g, b + 2, "KSampler", "Tramo %d: 4 pasos, CFG 1" % (i + 1), seed=seed + i, steps=4, cfg=1.0,
           sampler_name="euler_ancestral", scheduler="beta", denoise=1.0, model=["4", 0], positive=[str(b + 1), 0],
           negative=[str(b + 1), 1], latent_image=[str(b + 1), 2])
        imgs = _n(g, b + 3, "VAEDecode", "Tramo %d: decodificar" % (i + 1), samples=[str(b + 2), 0], vae=["1", 2])
        if total is None:
            total = imgs
        else:
            sin1 = _n(g, b + 5, "ImageFromBatch", "Tramo %d: sin su primer fotograma (repite el anterior)" % (i + 1),
                      image=imgs, batch_index=1, length=frames - 1)
            total = _n(g, b + 6, "ImageBatch", "Coser tramo %d" % (i + 1), image1=total, image2=sin1)
        if i < n - 1:
            inicio = _n(g, b + 4, "ImageFromBatch", "Tramo %d: último fotograma" % (i + 1), image=imgs,
                        batch_index=frames - 1, length=1)
            if refina:
                lat = _n(g, b + 10, "VAEEncode", "Tramo %d: último fotograma a Krea" % (i + 1), pixels=inicio,
                         vae=["62", 0])
                _n(g, b + 11, "KSampler", "Tramo %d: refinado Krea (denoise %.2f)" % (i + 1, refinar),
                   seed=seed + i, steps=8, cfg=1.0, sampler_name="euler", scheduler="simple", denoise=refinar,
                   model=["63", 0], positive=["64", 0], negative=["65", 0], latent_image=lat)
                dec = _n(g, b + 12, "VAEDecode", "Tramo %d: refinado" % (i + 1), samples=[str(b + 11), 0],
                         vae=["62", 0])
                inicio = _n(g, b + 13, "ImageScale", "Tramo %d: refinado al tamaño del vídeo (arranque del siguiente)"
                            % (i + 1), image=dec, upscale_method="lanczos", width=w, height=h, crop="center")
    if con_audio:
        _n(g, 90, "MMAudioModelLoader", "MMAudio large 44k NSFW",
           mmaudio_model="mmaudio_large_44k_nsfw_fp16.safetensors", base_precision="fp16")
        _n(g, 91, "MMAudioFeatureUtilsLoader", "MMAudio utilidades", vae_model="mmaudio_vae_44k_fp16.safetensors",
           synchformer_model="mmaudio_synchformer_fp16.safetensors",
           clip_model="apple_DFN5B-CLIP-ViT-H-14-384_fp16.safetensors", mode="44k", precision="fp16")
        _n(g, 92, "MMAudioSampler", "Audio", mmaudio_model=["90", 0], feature_utils=["91", 0], images=total,
           duration=duracion(frames, n), steps=25, cfg=4.5, seed=seed, prompt=audio, negative_prompt=audio_neg,
           mask_away_clip=False, force_offload=True)
        _n(g, 93, "CreateVideo", "Vídeo con audio", images=total, fps=24.0, audio=["92", 0])
    else:
        _n(g, 93, "CreateVideo", "Vídeo", images=total, fps=24.0)
    _n(g, 94, "SaveVideo", "Guardar", video=["93", 0], filename_prefix=prefijo, format="mp4", codec="h264")
    return g


def enlaces_rotos(g: Dict[str, Any]) -> List[Any]:
    return [(k, i) for k, nd in g.items() for i, v in nd["inputs"].items()
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and v[0] not in g]
