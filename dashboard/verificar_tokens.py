# -*- coding: utf-8 -*-
"""Verifica que la marca del tablero salga de HopDesk (F1) y de nada más.

    python verificar_tokens.py               # la plantilla y el JSON
    python verificar_tokens.py index.html    # además, un index.html construido

1. tokens_hopdesk.json existe, es el tema marca y trae claro (y oscuro con
   roles que también están en claro).
2. Cada var(--hd-*) que usa la plantilla está en el JSON: una var() que no
   existe no avisa, la regla entera se descarta en silencio.
3. El marcador /*__TOKENS_HD__*/ está una sola vez en la plantilla.
4. No queda el índigo de antes (la marca vieja) escrito a mano.
5. En un index.html: el bloque está incrustado y el marcador ya no está.
Sale con 1 y lista lo que falla.
"""
import json, os, re, sys
sys.stdout.reconfigure(encoding='utf-8')

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
from construir import TOKENS_HOPDESK, MARCADOR_TOKENS, css_tokens_hopdesk  # noqa: E402

INDIGO = ['#4a3aa7', '#9085e9', '#ece9f8', '#23214a', 'rgba(74,58,167']
fallas = []

with open(TOKENS_HOPDESK, encoding='utf-8') as f:
    tk = json.load(f)
claro, oscuro = tk.get('claro') or {}, tk.get('oscuro') or {}
if tk.get('tema') != 'marca' or not claro:
    fallas.append('tokens_hopdesk.json no es el tema marca o no trae claro')
sobran = sorted(set(oscuro) - set(claro))
if sobran:
    fallas.append('oscuro trae roles que claro no tiene: ' + ', '.join(sobran))

with open(os.path.join(AQUI, 'plantilla.html'), encoding='utf-8') as f:
    plantilla = f.read()
usadas = sorted(set(re.findall(r'var\(--hd-([a-z0-9-]+)\)', plantilla)))
faltan = [u for u in usadas if u not in claro]
if not usadas:
    fallas.append('la plantilla no usa ninguna var(--hd-*)')
if faltan:
    fallas.append('la plantilla usa --hd-* que el JSON no trae: ' + ', '.join(faltan))
if plantilla.count(MARCADOR_TOKENS) != 1:
    fallas.append(f'el marcador {MARCADOR_TOKENS} debe estar una sola vez en la plantilla')
for c in INDIGO:
    if c.lower() in plantilla.lower():
        fallas.append(f'queda el índigo de antes escrito a mano: {c}')

if len(sys.argv) > 1:
    with open(sys.argv[1], encoding='utf-8') as f:
        index = f.read()
    if MARCADOR_TOKENS in index:
        fallas.append(f'{sys.argv[1]}: el marcador sigue ahí (no se incrustó)')
    if css_tokens_hopdesk() not in index:
        fallas.append(f'{sys.argv[1]}: no trae el bloque de tokens_hopdesk.json actual')

print(f'tokens: {len(claro)} claro, {len(oscuro)} oscuro · la plantilla usa {len(usadas)} --hd-*')
if fallas:
    print('\n'.join('FALLA: ' + x for x in fallas))
    sys.exit(1)
print('OK: la marca sale de HopDesk')
