"""
Pruebas del reintento de `SesionSAP` ante cortes de red — sin servidor.

Una sesión falsa reproduce lo que hace el servidor real: corta la conexión a
media descarga ("RemoteDisconnected"), vence la sesión (401) o contesta con un
error de permiso (-3000). Correr:

    python finanzas/erp/prueba_reintento_sap.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import requests       # noqa: E402
import sap_b1         # noqa: E402


class Resp:
    def __init__(self, status=200, valor=None, texto=''):
        self.status_code = status
        self._valor = valor
        self.text = texto

    def json(self):
        return self._valor


class SesionFalsa:
    """Responde según un guion: cada elemento es una excepción a lanzar o una
    respuesta a devolver. Registra cada GET y cada POST (login)."""

    def __init__(self, guion, conteo=None):
        self.guion = list(guion)
        self.gets, self.posts = [], []
        self.conteo = conteo

    def get(self, url, params=None, headers=None, timeout=None):
        if url.endswith('/$count'):
            return Resp(200, texto=str(self.conteo))
        self.gets.append(dict(params or {}))
        paso = self.guion.pop(0)
        if isinstance(paso, Exception):
            raise paso
        return paso

    def post(self, url, timeout=None, json=None):
        self.posts.append(url)
        return Resp(200)


def _sesion(guion, conteo=None):
    ses = object.__new__(sap_b1.SesionSAP)      # sin credenciales reales
    ses.iniciales = 'ZZ'
    ses.config = {'url': 'https://servidor.invalido/b1s/v1', 'company': 'X'}
    ses._secretos = {'user': 'u', 'password': 'p'}
    ses.timeout = 1
    ses.s = SesionFalsa(guion, conteo)
    ses.conectado = True
    ses.esperas = []
    ses._dormir = ses.esperas.append
    return ses


def corte():
    return requests.exceptions.ConnectionError(
        'RemoteDisconnected: Remote end closed connection without response')


def filas(n, desde=0):
    return Resp(200, {'value': [{'k': desde + i} for i in range(n)]})


def prueba_falla_dos_veces_y_responde():
    ses = _sesion([corte(), corte(), filas(3)])
    r = ses.get_todo('Invoices', pagina=5, verificar_total=False)
    assert [x['k'] for x in r] == [0, 1, 2]
    assert ses.esperas == [2, 5], ses.esperas
    assert len(ses.s.gets) == 3
    # se repitió la MISMA página: mismos parámetros en los tres intentos
    assert ses.s.gets[0] == ses.s.gets[1] == ses.s.gets[2]


def prueba_fallo_final_es_excepcion():
    ses = _sesion([corte(), corte(), corte(), corte()])
    try:
        ses.get_todo('Invoices', pagina=5, verificar_total=False)
    except requests.exceptions.ConnectionError:
        pass
    else:
        raise AssertionError('cuatro cortes seguidos deben terminar en excepción')
    assert ses.esperas == [2, 5, 10]
    assert len(ses.s.gets) == 4


def prueba_http_de_error_no_se_reintenta():
    ses = _sesion([Resp(403, {'error': {'code': -3000, 'message': {'value': 'x'}}})])
    try:
        ses.get_todo('ChartOfAccounts', verificar_total=False)
    except PermissionError:
        pass
    else:
        raise AssertionError('un 403 debe ser PermissionError')
    assert len(ses.s.gets) == 1 and ses.esperas == []


def prueba_sesion_vencida_hace_login():
    ses = _sesion([Resp(401, {}), filas(2)])
    r = ses.get_todo('Invoices', pagina=5, verificar_total=False)
    assert len(r) == 2
    assert len(ses.s.posts) == 1 and ses.s.posts[0].endswith('/Login')
    assert ses.conectado


def prueba_corte_en_segunda_pagina_conserva_paginacion_y_conteo():
    # página 1 completa (5), corte en la 2, luego la página 2 corta (2) = fin.
    ses = _sesion([filas(5), requests.exceptions.ReadTimeout('lento'), filas(2, 5)],
                  conteo=7)
    r = ses.get_todo('Invoices', pagina=5)
    assert [x['k'] for x in r] == list(range(7))
    assert ses.s.gets[1].get('$skip') == 5 == ses.s.gets[2].get('$skip')
    # y la verificación contra /$count sigue activa: si el servidor dice 9, falla
    ses = _sesion([filas(5), corte(), filas(2, 5)], conteo=9)
    try:
        ses.get_todo('Invoices', pagina=5)
    except RuntimeError as e:
        assert 'incompleta' in str(e)
    else:
        raise AssertionError('la verificación contra /$count se perdió')


def correr():
    casos = [prueba_falla_dos_veces_y_responde, prueba_fallo_final_es_excepcion,
             prueba_http_de_error_no_se_reintenta, prueba_sesion_vencida_hace_login,
             prueba_corte_en_segunda_pagina_conserva_paginacion_y_conteo]
    fallos = 0
    for p in casos:
        try:
            p()
            print(f'  ok     {p.__name__}')
        except Exception as e:  # noqa: BLE001
            fallos += 1
            print(f'  FALLA  {p.__name__}: {type(e).__name__}: {e}')
    print(f'\n{len(casos) - fallos} de {len(casos)}')
    return fallos == 0


if __name__ == '__main__':
    raise SystemExit(0 if correr() else 1)
