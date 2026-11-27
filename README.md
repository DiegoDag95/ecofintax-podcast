# EcoFinTax Podcast

Podcast automático: cada mañana revisa BOE, AEAT e ideas guardadas, Claude escribe el guion, Gemini lo revisa,
te llega por Telegram para aprobar y, al aprobar, ElevenLabs pone las voces y se publica en el feed.

- `podcast/` código · `ajustes.ini` voces, duración, modelos · `ideas.txt` temas para días sin novedades
- `docs/` web pública (GitHub Pages): `feed.xml`, `audio/`, `portada.png`
- `.github/workflows/podcast.yml` episodio del día (lun-sáb) y lectura de Telegram cada 10 min

Secretos necesarios (Settings → Secrets and variables → Actions):
`ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `ELEVENLABS_API_KEY`, `TELEGRAM_BOT_TOKEN`.
