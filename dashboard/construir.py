# -*- coding: utf-8 -*-
"""Inyecta meta.json y el índice de chunks en plantilla.html -> index.html.
Vive en ...\\Analitica_Financiera\\dashboard\\, normalmente llamado por
refrescar.py un nivel arriba.

============================================================================
 DE DÓNDE LEE EL TABLERO SUS DATOS PESADOS
============================================================================
meta.json (chico) SIEMPRE se incrusta dentro de index.html, así el primer
render es instantáneo. Lo pesado —las facturas por año (rows-<año>.json) y
los estáticos (fuentes y librerías)— se pide aparte, con rutas RELATIVAS:

  · 'servidor' (lo que se publica): `datos/rows-2026.json`,
    `datos/estaticos/…`. Los entrega la propia app (servidor/datos.py), que
    los lee del prefijo data/ del bucket con SUS credenciales. El bucket no
    tiene que ser público y el enlace de la app sigue sirviendo igual. Es la
    misma ruta en Connect Cloud y detrás del proxy de un servidor propio.
  · 'local' (`actualizar.py --ver`): `data/…` y `estaticos/…`, servidos desde
    dashboard/ por la app en modo local.

Antes el tablero los pedía directo a la URL pública del bucket: cualquiera
con las URLs bajaba la facturación completa. Esa forma ya no existe.
============================================================================
"""
import os, json, sys
sys.stdout.reconfigure(encoding='utf-8')

HERE = os.path.dirname(os.path.abspath(__file__))

# 'servidor' (lo publicado): el tablero pide `datos/…` a la propia app, que
# los lee de S3 con sus credenciales (servidor/datos.py). El bucket ya no
# tiene que ser público. 'local': `actualizar.py --ver`, lee de dashboard/.
# La antigua lectura directa del bucket público («Opción A») ya no existe.
MODO_DATOS = 'servidor'


BITACORA_PATH = os.path.join(os.path.dirname(HERE), 'finanzas', 'datos_erp', 'bitacora.jsonl')
MAX_EVENTOS_BITACORA = 400


def leer_bitacora():
    """Los eventos de la bitácora, para el panel de Ajustes.

    Se incrusta en el HTML (no se sirve aparte) porque son pocos kilobytes y
    así el panel abre al instante y sigue funcionando sin red — igual que
    meta.json. Se recortan a los más recientes: la bitácora crece para siempre,
    y un día alguien descubriría que el index.html pesa 40 MB por un registro
    de auditoría que nadie lee completo en pantalla. El archivo .jsonl conserva
    la historia entera; esto es solo la ventana visible.

    Si el archivo no existe todavía, devuelve una lista vacía: el panel ya
    tiene un estado vacío que explica por qué. Fallar aquí dejaría sin tablero
    a quien solo quiere ver facturación."""
    try:
        with open(BITACORA_PATH, encoding='utf-8') as f:
            evs = [json.loads(l) for l in f if l.strip()]
        return evs[-MAX_EVENTOS_BITACORA:]
    except FileNotFoundError:
        return []
    except Exception as e:
        print(f'  aviso: no se pudo leer la bitácora ({e}); el panel abrirá vacío')
        return []


CONFIG_DIR = os.path.join(os.path.dirname(HERE), 'finanzas', 'datos_config', 'clientes')


def leer_config_publica():
    """La configuración del cliente SIN secretos, para el panel de Ajustes.

    La produce `finanzas/configuracion/configurar.py --publicar`, que la arma por
    lista blanca: nombra lo que sale en vez de quitar lo que no debe salir. Esa
    diferencia es la que garantiza que un campo sensible agregado mañana al
    modelo quede fuera por omisión.

    Aquí NO se filtra nada: si este archivo tuviera que limpiar el dato, habría
    dos lugares decidiendo qué es secreto y tarde o temprano discreparían.
    """
    if not os.path.isdir(CONFIG_DIR):
        return {}
    for cid in sorted(os.listdir(CONFIG_DIR)):
        ruta = os.path.join(CONFIG_DIR, cid, 'configuracion_publica.json')
        if os.path.exists(ruta):
            try:
                with open(ruta, encoding='utf-8') as f:
                    return json.load(f)
            except Exception as e:
                print(f'  aviso: no se pudo leer la configuración ({e})')
    return {}



def _leer_json_crudo(nombre, aviso):
    """Devuelve la cadena JSON tal cual, sin volver a serializar: el archivo ya
    está compacto y re-serializarlo solo gastaría tiempo. Si no existe, se
    devuelve un objeto vacío y la pestaña muestra su propio mensaje — el
    tablero de facturación no debe dejar de construirse porque falte esto.
    """
    try:
        with open(os.path.join(HERE, nombre), encoding='utf-8') as f:
            return f.read()
    except FileNotFoundError:
        print(f'  aviso: {aviso}')
        return '{}'


def leer_finanzas():
    """Los estados financieros para su pestaña."""
    return _leer_json_crudo(
        'finanzas.json',
        'no hay finanzas.json; la pestaña de Estados Financieros abrirá '
        'vacía. Genera con: python exportar_finanzas.py')


def leer_entradas():
    """La hoja de captura: catálogo, lo capturado y la bitácora."""
    return _leer_json_crudo(
        'entradas.json',
        'no hay entradas.json; la hoja de captura abrirá vacía. '
        'Genera con: python exportar_entradas.py')


def leer_kpis():
    """Los indicadores para el Dashboard de Dirección y el Tablero de Finanzas."""
    return _leer_json_crudo(
        'kpis.json',
        'no hay kpis.json; las pestañas de Dirección y Finanzas abrirán '
        'vacías. Genera con: python exportar_kpis.py')


def leer_indice(tipo):
    """El índice de trozos de un tipo de factura, o [] si no se ha exportado.

    Las compras son opcionales a propósito: sin su índice el tablero arranca
    igual y esconde el selector Ventas | Compras, en vez de ofrecer una vista
    vacía."""
    nombre = 'indice.json' if tipo == 'venta' else f'indice-{tipo}.json'
    try:
        with open(os.path.join(HERE, nombre), encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        if tipo == 'venta':
            raise
        print(f'  aviso: no hay {nombre}; el tablero mostrará solo ventas')
        return []


# La marca de la familia HopDesk (marino, oro, Lato, radio, sombra) sale de UN
# solo lugar: el registro de temas de HopDesk (R/tema_registro.R), que la
# exporta con scripts/generar_tokens_hda.R a tokens_hopdesk.json. Aquí se
# vuelve un bloque de variables --hd-* (claro, y su par oscuro en los mismos
# dos selectores que usa la plantilla), y la plantilla las usa por alias:
# --accent: var(--hd-primario), etc. La paleta de datos (series, escala,
# semáforo) sigue siendo de este tablero. Si falta el archivo o el marcador,
# truena: un tablero sin marca saldría con todos sus colores vacíos.
TOKENS_HOPDESK = os.path.join(HERE, 'tokens_hopdesk.json')
MARCADOR_TOKENS = '/*__TOKENS_HD__*/'


def css_tokens_hopdesk(ruta=TOKENS_HOPDESK):
    with open(ruta, encoding='utf-8') as f:
        tk = json.load(f)
    if tk.get('tema') != 'marca' or not tk.get('claro'):
        raise SystemExit(f'{ruta}: no es el tema marca de HopDesk o viene vacío')

    def bloque(valores):
        return ''.join(f'--hd-{k}:{v};' for k, v in valores.items())

    css = f'/* tokens_hopdesk.json · tema {tk["tema"]} · versión {tk.get("version")} */\n'
    css += ':root{' + bloque(tk['claro']) + '}\n'
    if tk.get('oscuro'):
        os_ = bloque(tk['oscuro'])
        css += ('@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){' + os_ + '}}\n'
                ':root[data-theme="dark"]{' + os_ + '}\n')
    return css


def incrustar_tokens_hopdesk(html):
    if html.count(MARCADOR_TOKENS) != 1:
        raise SystemExit(f'plantilla.html: el marcador {MARCADOR_TOKENS} debe estar una sola vez')
    return html.replace(MARCADOR_TOKENS, css_tokens_hopdesk())


def construir_html(chunk_urls, estaticos, out_path=None, chunk_urls_compra=None):
    """chunk_urls: lista de dicts {'archivo': <url o ruta>, 'n': <filas>}, uno
    por tipo de factura (ventas, compras).
    No le importa si 'archivo' es una ruta relativa, una URL pública de S3 o
    (a futuro, Opción B) una URL pre-firmada — ese detalle lo decide quien
    llama a esta función, no esta función."""
    with open(os.path.join(HERE, 'plantilla.html'), encoding='utf-8') as f:
        html = f.read()
    html = incrustar_tokens_hopdesk(html)
    with open(os.path.join(HERE, 'meta.json'), encoding='utf-8') as f:
        meta = f.read()
    meta_compra = _leer_json_crudo(
        'meta-compra.json', 'no hay meta-compra.json; el tablero mostrará solo '
        'ventas. Genera con: python exportar_dashboard.py')
    html = html.replace('__META_JSON__', meta)
    html = html.replace('__CHUNKS_JSON__', json.dumps(chunk_urls, ensure_ascii=False))
    html = html.replace('__META_COMPRA_JSON__', meta_compra)
    html = html.replace('__CHUNKS_COMPRA_JSON__',
                        json.dumps(chunk_urls_compra or [], ensure_ascii=False))
    # Las librerías y las fuentes. Mismo criterio que los trozos: ruta
    # relativa para verlo en esta máquina, URL del bucket para publicar.
    html = html.replace('__ESTATICOS__', estaticos)
    html = html.replace('__BITACORA_JSON__', json.dumps(leer_bitacora(), ensure_ascii=False))
    html = html.replace('__CONFIG_JSON__', json.dumps(leer_config_publica(), ensure_ascii=False))
    html = html.replace('__FINANZAS_JSON__', leer_finanzas())
    html = html.replace('__KPIS_JSON__', leer_kpis())
    html = html.replace('__ENTRADAS_JSON__', leer_entradas())
    out_path = out_path or os.path.join(HERE, 'index.html')
    with open(out_path, 'w', encoding='utf-8') as f:
        f.write(html)
    print('index.html:', round(os.path.getsize(out_path) / 1024, 1), 'KB')
    print('trozos de ventas:', len(chunk_urls), 'filas:', sum(c['n'] for c in chunk_urls))
    print('trozos de compras:', len(chunk_urls_compra or []), 'filas:',
          sum(c['n'] for c in chunk_urls_compra or []))
    return out_path


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--modo', choices=('local', 'servidor'), default=MODO_DATOS,
                    help="de dónde lee el tablero los datos pesados. "
                         "'local' para verlo en esta máquina; 'servidor' para publicar.")
    args = ap.parse_args()

    idx, idx_compra = leer_indice('venta'), leer_indice('compra')

    if args.modo == 'local':
        base, estaticos = 'data', 'estaticos'
    else:
        # Relativas: la app vive bajo un prefijo distinto en Connect y en un
        # servidor propio, y una ruta relativa sirve en los dos.
        base, estaticos = 'datos', 'datos/estaticos'
    chunks = [{'archivo': f'{base}/{c["archivo"]}', 'n': c['n']} for c in idx]
    chunks_compra = [{'archivo': f'{base}/{c["archivo"]}', 'n': c['n']} for c in idx_compra]
    if args.modo != 'local':
        # Aviso, no error: construir en modo servidor es correcto y necesario
        # para publicar. Lo que no es correcto es ABRIR ese archivo aquí
        # esperando ver los datos recién extraídos — la app los lee del
        # bucket, que tiene la generación anterior hasta que alguien suba la
        # nueva. El diccionario
        # incrustado sería el nuevo y las filas las viejas: una mezcla que no
        # falla, solo miente.
        print('AVISO: modo servidor — este index.html pide los datos a la app, que')
        print('       los lee del bucket. Para ver lo recién extraído en esta máquina usa:')
        print('           python ..\\actualizar.py --ver')

    construir_html(chunks, estaticos, chunk_urls_compra=chunks_compra)
    print(f'modo: {args.modo}')


if __name__ == '__main__':
    main()
