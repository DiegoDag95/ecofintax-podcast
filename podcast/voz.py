# -*- coding: utf-8 -*-
"""Transcripción de notas de voz de Telegram con Gemini."""
import base64
import time

import requests


def transcribir(c, aj, datos, mime):
    if not c.get("GEMINI_API_KEY"):
        raise RuntimeError("falta GEMINI_API_KEY")
    cuerpo = {"contents": [{"parts": [
        {"text": "Transcribe literalmente esta nota de voz en español. Devuelve solo el texto, sin comentarios."},
        {"inline_data": {"mime_type": mime, "data": base64.b64encode(datos).decode()}}]}]}
    ultimo = ""
    for modelo in (aj.get("modelos", "gemini", fallback="gemini-flash-latest"),
                   aj.get("modelos", "gemini_reserva", fallback="gemini-flash-lite-latest")):
        for intento in range(2):
            r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent",
                              headers={"x-goog-api-key": c["GEMINI_API_KEY"], "content-type": "application/json"},
                              json=cuerpo, timeout=120)
            if r.status_code == 200:
                partes = r.json()["candidates"][0]["content"].get("parts", [])
                return "".join(p.get("text", "") for p in partes).strip()
            ultimo = f"Gemini {r.status_code}"
            if r.status_code in (429, 503) and intento == 0:
                time.sleep(20)
                continue
            break
    raise RuntimeError(ultimo)
