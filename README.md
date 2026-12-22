# Cargador Rápido de Precios

Mini servidor web local (Python estándar, sin dependencias) para escanear productos con el Gadnic BAR05 desde una tablet y guardar directo en Supabase (`upsert`).

## Uso en la Raspberry Pi
```bash
cd ~/cargador-precios
 SUPABASE_SECRET_KEY="sb_secret_tu_clave_aca" python3 cargador_web.py