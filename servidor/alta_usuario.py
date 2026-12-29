# -*- coding: utf-8 -*-
"""
===============================================================================
 CUENTAS DE HDA DESDE LA TERMINAL (hasta que exista la pantalla de Usuarios)
===============================================================================
Lo corre el administrador en su máquina, con las credenciales de AWS que ya
usa `actualizar.py` (el almacén sale de almacen.json, igual que siempre).
Quien puede escribir en el bucket puede administrar cuentas: el permiso real
es el de AWS.

    python servidor/alta_usuario.py primer-admin luis
        La primera vez: crea la llave de HDA (config/acceso/llave.json) si no
        existe y la cuenta del administrador. Solo funciona con el padrón
        vacío. La llave nunca se imprime.

    python servidor/alta_usuario.py alta ana.lopez operador --nombre "Ana López"
        Una cuenta nueva (lector u operador). La contraseña inicial se teclea
        aquí, sin eco, y se le entrega a la persona por un canal aparte.

    python servidor/alta_usuario.py contrasena ana.lopez     contraseña nueva
    python servidor/alta_usuario.py rol ana.lopez lector     cambia el rol
    python servidor/alta_usuario.py candado ana.lopez        niega al instante
    python servidor/alta_usuario.py quitar-candado ana.lopez
    python servidor/alta_usuario.py desactivar ana.lopez
    python servidor/alta_usuario.py activar ana.lopez
    python servidor/alta_usuario.py lista                    cuentas y estado
    python servidor/alta_usuario.py correo
        La llave de Resend PROPIA de HDA (créala en Resend con permiso solo de
        envío y dominio mail.hopdesk.app). Se pide sin eco y se guarda en
        config/acceso/correo.json; nunca se imprime. Sin ella, la pantalla de
        Usuarios muestra los enlaces para mandarlos a mano.

Desde el paso 1B, lo normal es la pantalla de Usuarios del tablero
(/usuarios): invitar por correo, restablecer, rol, desactivar y candado.

Cada cambio queda en la bitácora del cliente, firmado por el usuario del
sistema operativo. Nada de lo que imprime es secreto: ni contraseñas, ni
hashes, ni la llave.

Hay un solo administrador: este script no da de alta otro ni sube a nadie a
administrador. Si algún día hace falta, se decide aparte.
===============================================================================
"""
import argparse
import getpass
import os
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
for _p in (AQUI, os.path.join(RAIZ, 'finanzas'), os.path.join(RAIZ, 'finanzas', 'configuracion')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import puerta                                                     # noqa: E402

ROLES_POR_SCRIPT = ('lector', 'operador')


def _pedir_contrasena(para: str, leer=getpass.getpass) -> str:
    for _ in range(3):
        a = leer(f'Contraseña para {para} (no se ve al teclear): ')
        problema = puerta.problema_contrasena(a)
        if problema:
            print(problema)
            continue
        if leer('Repítela: ') != a:
            print('No coinciden.')
            continue
        return a
    raise SystemExit('Sin contraseña; no se cambió nada.')


def _anotar(almacen, acto: str, detalle: dict) -> None:
    try:
        import bitacora_cambios as bc
        import repositorio as repo
        bc.registrar(almacen, repo.cliente_actual(almacen), acto,
                     f'{getpass.getuser()} (alta_usuario)', detalle, origen='cli')
    except Exception as e:                                   # noqa: BLE001
        print(f'aviso: el cambio se hizo pero no se anotó en la bitácora ({type(e).__name__})')


def _cliente_id(almacen) -> str:
    import repositorio as repo
    return repo.cliente_actual(almacen).id


def ejecutar(args, almacen, leer=getpass.getpass) -> int:
    u = puerta.normalizar_usuario(getattr(args, 'usuario', '') or '')
    if args.accion == 'correo':
        import correo
        llave = leer('Llave de Resend de HDA (re_…, no se ve al teclear): ').strip()
        try:
            correo.guardar_llave(almacen, llave)
        except ValueError as e:
            print(f'No se cambió nada: {e}')
            return 1
        print('Listo: llave de correo guardada en config/' + correo.RUTA + '.')
        return 0

    if args.accion == 'passkeys':
        import passkeys
        dominio = (args.dominio or '').strip().lower()
        if dominio == 'apagar':
            actual, v = almacen.leer(passkeys.RUTA_RP)
            if passkeys.rp_de(actual) is None:
                print('Las passkeys ya estaban apagadas.')
                return 0
            almacen.escribir(passkeys.RUTA_RP, None, v)
            _anotar(almacen, 'passkeys_config', {'activo': False})
            print('Listo: passkeys apagadas. Las guardadas se conservan; nadie entra con ellas.')
            return 0
        datos = {'rp_id': dominio}
        if args.origen:
            datos['origen'] = args.origen.strip().lower()
        rp = passkeys.rp_de(datos)
        if rp is None:
            print('Dominio u origen no válido (https://<dominio> o http://localhost; sin IP). '
                  'No se cambió nada.')
            return 1
        almacen.escribir(passkeys.RUTA_RP, rp, almacen.version(passkeys.RUTA_RP))
        _anotar(almacen, 'passkeys_config', {'activo': True, 'rp_id': rp['rp_id'], 'origen': rp['origen']})
        print(f'Listo: passkeys encendidas para {rp["origen"]}. Cambiar de dominio después '
              'deja inservibles las ya guardadas.')
        return 0

    if args.accion == 'lista':
        datos, _ = almacen.leer(puerta.RUTA_PADRON)
        for nombre, c in sorted(((datos or {}).get('usuarios') or {}).items()):
            estado = ('activa' if c.get('activo') else 'desactivada') + (
                ' · CANDADO' if c.get('candado') else '') + ('' if c.get('hash') else ' · pendiente')
            print(f'  {nombre:24} {c.get("rol", ""):14} {estado}  alta {c.get("alta", "")}')
        return 0

    if args.accion == 'primer-admin':
        datos, _ = almacen.leer(puerta.RUTA_PADRON)
        if (datos or {}).get('usuarios'):
            print('El padrón ya tiene cuentas: usa «alta». No se cambió nada.')
            return 1
        creada = puerta.crear_llave(almacen)
        print('Llave de HDA creada en config/' + puerta.RUTA_LLAVE if creada
              else 'La llave de HDA ya existía; se conserva.')
        cliente = _cliente_id(almacen)
        puerta.alta(almacen, u, 'administrador', _pedir_contrasena(u, leer), cliente,
                    getattr(args, 'nombre', '') or '')
        _anotar(almacen, 'alta_usuario', {'usuario': u, 'rol': 'administrador'})
        print(f'Listo: {u} es el administrador de HDA.')
        return 0

    if args.accion == 'alta':
        if args.rol not in ROLES_POR_SCRIPT:
            print(f'Este script solo da de alta {" u ".join(ROLES_POR_SCRIPT)}.')
            return 1
        if almacen.leer(puerta.RUTA_LLAVE)[0] is None:
            print('Todavía no hay llave: corre primero «primer-admin».')
            return 1
        puerta.alta(almacen, u, args.rol, _pedir_contrasena(u, leer), _cliente_id(almacen),
                    args.nombre or '')
        _anotar(almacen, 'alta_usuario', {'usuario': u, 'rol': args.rol})
        print(f'Listo: {u} ({args.rol}). Entrégale su contraseña por un canal aparte.')
        return 0

    if args.accion == 'contrasena':
        puerta.poner_contrasena(almacen, u, _pedir_contrasena(u, leer))
        _anotar(almacen, 'cambio_usuario', {'usuario': u, 'campo': 'contrasena'})
        print(f'Listo: contraseña nueva para {u}. Sus sesiones abiertas dejan de valer.')
        return 0

    if args.accion == 'rol':
        if args.rol not in ROLES_POR_SCRIPT:
            print(f'Este script solo pone {" u ".join(ROLES_POR_SCRIPT)}.')
            return 1
        actual = ((almacen.leer(puerta.RUTA_PADRON)[0] or {}).get('usuarios') or {}).get(u) or {}
        if actual.get('rol') == 'administrador':
            print('El administrador no se baja de rol desde aquí. No se cambió nada.')
            return 1
        puerta.poner_campo(almacen, u, 'rol', args.rol)
        _anotar(almacen, 'cambio_usuario', {'usuario': u, 'campo': 'rol', 'a': args.rol})
        print(f'Listo: {u} ahora es {args.rol}.')
        return 0

    campo, valor = {'candado': ('candado', True), 'quitar-candado': ('candado', False),
                    'desactivar': ('activo', False), 'activar': ('activo', True)}[args.accion]
    puerta.poner_campo(almacen, u, campo, valor)
    _anotar(almacen, 'cambio_usuario', {'usuario': u, 'campo': campo, 'a': valor})
    print(f'Listo: {u} · {args.accion}.')
    return 0


def analizador() -> argparse.ArgumentParser:
    a = argparse.ArgumentParser(description='Cuentas de HDA.')
    sub = a.add_subparsers(dest='accion', required=True)
    p = sub.add_parser('primer-admin')
    p.add_argument('usuario')
    p.add_argument('--nombre', default='')
    p = sub.add_parser('alta')
    p.add_argument('usuario')
    p.add_argument('rol')
    p.add_argument('--nombre', default='')
    p = sub.add_parser('rol')
    p.add_argument('usuario')
    p.add_argument('rol')
    for nombre in ('contrasena', 'candado', 'quitar-candado', 'desactivar', 'activar'):
        sub.add_parser(nombre).add_argument('usuario')
    sub.add_parser('lista')
    sub.add_parser('correo')
    p = sub.add_parser('passkeys', help='encender las passkeys en un dominio, o «apagar»')
    p.add_argument('dominio')
    p.add_argument('--origen', default='')
    return a


def main(argv=None) -> int:
    args = analizador().parse_args(argv)
    import repositorio as repo
    almacen = repo.almacen_por_defecto()
    print(f'Almacén: {repo.descripcion_almacen()}')
    try:
        return ejecutar(args, almacen)
    except puerta.ErrorCuenta as e:
        print(f'No se cambió nada: {e}')
        return 1


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
