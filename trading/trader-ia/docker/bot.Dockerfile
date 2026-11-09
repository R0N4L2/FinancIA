# Imagen de los bots y del planificador: Freqtrade oficial (con FreqAI) + dependencias de trader/.
# Las versiones son las mismas que fija uv.lock.
FROM freqtradeorg/freqtrade:2026.9_freqai

RUN pip install --user --no-cache-dir \
        "psycopg[binary]==3.3.6" \
        "arch==8.0.0" \
        "pyportfolioopt==1.6.0" \
        "httpx==0.28.1"

# El código se monta como volumen (ver compose.yaml): la imagen no lleva estrategias ni configuración,
# así un cambio de estrategia no obliga a reconstruirla.
WORKDIR /freqtrade
