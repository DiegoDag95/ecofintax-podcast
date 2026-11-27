# Cola de lanzamiento

Claude deja aquí un `.json` por cada guion que habéis terminado juntos. Al subirlo, GitHub Actions:
1. Pide a Gemini que verifique cada dato contra las fuentes.
2. Si no hay avisos altos ni medios → graba las voces y publica en el feed (el archivo pasa a `cola/hecho/`).
3. Si hay avisos → no publica, guarda la revisión en el propio archivo (`"estado": "devuelto"`) y avisa por Telegram.

Formato: {"id": "...", "tema": "...", "borrador": "id-del-borrador-opcional", "urls": ["..."],
"estado": "lanzar", "guion": {"titulo": "...", "descripcion": "...", "plan": [...], "fuentes": [...],
"turnos": [{"voz": "Tony", "texto": "..."}]}}
