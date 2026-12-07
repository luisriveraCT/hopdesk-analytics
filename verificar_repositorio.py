# -*- coding: utf-8 -*-
"""
===============================================================================
 QUE NO SE SUBA NINGÚN DATO DEL NEGOCIO AL REPOSITORIO
===============================================================================
Revisa lo que Git enviaría y se detiene si encuentra cifras reales,
credenciales o archivos que solo deberían vivir en S3.

POR QUÉ EXISTE
--------------
Porque ya pasó. El primer commit se llevó `dashboard/base_financiera.json`:
420 KB con los ingresos, los activos y los saldos de las cinco empresas. No fue
descuido al escribir el `.gitignore` — fue que ese archivo se creó DESPUÉS de
escribirlo, y nadie volvió a revisar la lista.

Se detectó antes de subirlo, por suerte. Y esa es exactamente la palabra que no
debe aparecer en un proceso: **Git no olvida**. Un archivo con cifras del
negocio que entra una vez queda en la historia y en cada copia que alguien haya
clonado; borrarlo después no lo quita de ahí.

Una lista escrita a mano envejece cada vez que alguien agrega un archivo. Una
comprobación que mira lo que de verdad se va a subir, no.

    python verificar_repositorio.py
===============================================================================
"""
import os
import re
import sys
import subprocess

sys.stdout.reconfigure(encoding='utf-8')

AQUI = os.path.dirname(os.path.abspath(__file__))

# Lo que nunca debe viajar en el repositorio, por su forma.
#
# No se buscan nombres de archivo —esa es la lista que envejece— sino el
# CONTENIDO: un archivo nuevo con cifras del ERP cae aquí aunque nadie lo haya
# previsto.
# Cada patrón exige CARGA, no solo la forma. Un documento que explica cómo se
# ve un secreto cifrado escribe `{"alg": "AES-256-GCM", "datos": "<cifrado>"}`,
# y marcarlo sería una falsa alarma — y una herramienta que siempre marca algo
# se deja de leer. Por eso se piden dígitos de verdad y bloques largos de
# base64, que es lo que distingue un ejemplo de un dato.
SENALES = [
    (r'"saldo_final":\s*-?\d', 'saldos del ERP'),
    (r'"cuenta_padre":\s*"\d', 'catálogo de cuentas del ERP'),
    (r'"activos_totales":\s*\d{7,}', 'balances reales'),
    (r'"ingresos":\s*\d{7,}', 'ingresos reales'),
    # La facturación: el resumen del tablero (clientes o proveedores con su
    # nombre, y el agregado mensual) y las cabeceras extraídas del ERP. Faltaban
    # y una copia de meta-compra.json —más de mil proveedores con sus importes— pasó
    # por "limpio".
    (r'"clientes":\s*\[\{"n":\s*"[^"]', 'catálogo de clientes o proveedores'),
    (r'"agg":\s*\[\[\d+,\s*\d+', 'agregado mensual de facturación'),
    (r'"contraparte":\s*"[^"]+",\s*"contraparte_id"', 'facturas extraídas del ERP'),
    (r'aws_secret_access_key\s*=\s*\S{20,}|AKIA[0-9A-Z]{16}',
     'credenciales de AWS'),
    (r'"datos":\s*"[A-Za-z0-9+/=]{40,}"', 'secreto cifrado de verdad'),
    (r'-----BEGIN [A-Z ]*PRIVATE KEY-----', 'llave privada'),
]

# Este archivo contiene, por definición, todos los patrones que busca. Si se
# revisara a sí mismo se denunciaría siempre.
SE_EXCLUYE = {'verificar_repositorio.py'}

# Peso a partir del cual un archivo de datos merece una mirada. El código de
# este proyecto no pasa de 400 KB por archivo.
LIMITE_KB = 500

# La excepción: la plantilla del tablero es código —HTML, estilos, JavaScript
# y los textos de los dos idiomas— y pasó de 500 KB con la vista de análisis.
# Tiene su propio tope, no uno infinito: si un día alguien le pega los datos
# dentro, salta igual. Los datos viajan en index.html, que no se versiona.
LIMITE_KB_POR_ARCHIVO = {'dashboard/plantilla.html': 900}

# Terceros que se versionan A PROPÓSITO y pesan: las librerías y las
# tipografías que la página pedía antes a cdnjs y a Google. Están aquí para
# que el navegador no dependa de nadie más, así que tienen que viajar con el
# código.
#
# Se les levanta SOLO el límite de peso, y solo a estas extensiones. Todo lo
# demás —credenciales, cadenas sospechosas— se les sigue comprobando igual:
# una excepción que apaga el guardián entero es cómo se cuela el archivo que
# no debía.
SIN_LIMITE_DE_PESO = ('dashboard/estaticos/',)
EXT_DE_TERCEROS = ('.js', '.woff2', '.woff', '.css')


def es_estatico_de_terceros(f):
    return (f.startswith(SIN_LIMITE_DE_PESO)
            and f.lower().endswith(EXT_DE_TERCEROS))


def rastreados():
    """Lo que ya está en Git MÁS lo nuevo que el próximo `git add -A` metería.

    Solo con `git ls-files` esta revisión miraba lo que ya entró, no lo que
    está por entrar: un archivo de datos recién creado y fuera del .gitignore
    pasaba sin aviso. Es exactamente como se coló base_financiera.json, y pasó
    otra vez con meta-compra.json —los proveedores y sus importes— el día que
    se agregaron las compras. `--others --exclude-standard` son los archivos
    sin rastrear que .gitignore no excluye.
    """
    r = subprocess.run(['git', 'ls-files', '--cached', '--others', '--exclude-standard'],
                       cwd=AQUI, capture_output=True, text=True)
    if r.returncode != 0:
        print('No es un repositorio de Git todavía.')
        return None
    return sorted({f for f in r.stdout.split('\n') if f.strip()})


def main():
    archivos = rastreados()
    if archivos is None:
        return 0

    print(f'Lo que Git subiría: {len(archivos)} archivo(s)\n' + '=' * 70)
    problemas = []

    for f in archivos:
        if os.path.basename(f) in SE_EXCLUYE:
            continue
        ruta = os.path.join(AQUI, f)
        if not os.path.exists(ruta):
            continue
        kb = os.path.getsize(ruta) / 1024
        if kb > LIMITE_KB_POR_ARCHIVO.get(f, LIMITE_KB) and not es_estatico_de_terceros(f):
            problemas.append((f, f'pesa {kb:.0f} KB', 'revisar si son datos'))
        try:
            texto = open(ruta, encoding='utf-8', errors='ignore').read()
        except Exception:                                    # noqa: BLE001
            continue
        for patron, que in SENALES:
            if re.search(patron, texto):
                problemas.append((f, que, f'{kb:.0f} KB'))
                break

    if not problemas:
        total = sum(os.path.getsize(os.path.join(AQUI, f)) / 1024
                    for f in archivos if os.path.exists(os.path.join(AQUI, f)))
        print(f'  limpio — solo código, {total / 1024:.1f} MB')
        print('\nOK — no hay datos del negocio en lo que se subiría.')
        return 0

    print('  ALTO: hay archivos que NO deberían subirse\n')
    for f, que, extra in problemas:
        print(f'   {f}')
        print(f'      {que}  ({extra})')
    print('\n  Git no olvida: lo que entre una vez queda en la historia y en')
    print('  cada copia clonada. Quítalos ANTES de subir:')
    print(f'      git rm --cached {problemas[0][0]}')
    print('      (agrégalo también a .gitignore)')
    return 1


if __name__ == '__main__':
    sys.exit(main())
