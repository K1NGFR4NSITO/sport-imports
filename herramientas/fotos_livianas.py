"""Fotos livianas del catálogo de Sport Imports.

No hace falta correrlo a mano: GitHub lo corre solo cada vez que subes fotos o
cambias index.html (ver .github/workflows/fotos-livianas.yml) y guarda el
resultado con el mensaje "Fotos livianas automáticas".

Qué hace:
  1. Busca en index.html las fotos de los productos.
  2. Si una foto nueva pesa demasiado (por ejemplo, directo de la cámara), la
     achica a 1600 px en el mismo archivo.
  3. Crea su versión liviana (WebP de 600 px) en media/mini/, o la rehace si la
     foto cambió.
  4. Borra las versiones livianas de fotos que ya no se usan.
  5. Actualiza en index.html la lista de fotos que tienen versión liviana.

A mano (necesita Pillow: pip install pillow):  python3 herramientas/fotos_livianas.py
"""
import hashlib, html, json, os, re, sys
from urllib.parse import unquote
from PIL import Image, ImageOps

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(RAIZ, 'index.html')
MINI = os.path.join(RAIZ, 'media', 'mini')
REGISTRO = os.path.join(MINI, 'registro.json')

ANCHO_MINI, CALIDAD_MINI = 600, 72   # versión liviana para el catálogo
LADO_MAX = 1600                      # tamaño al que se achican las fotos muy pesadas
LIMITE_KB, LIMITE_LADO = 700, 2048   # "muy pesada": más de 700 KB o más de 2048 px
FOTO = re.compile(r'\.(jpe?g|png|webp)$', re.I)
HEIC = re.compile(r'\.hei[cf]$', re.I)
LISTA = re.compile(r'/\*MINI\*/(.*?)/\*FIN-MINI\*/', re.S)


def fotos_de_productos(pagina):
    """Nombres de las fotos tal como están escritos en index.html (sin contar los comentarios)."""
    texto = re.sub(r'<!--.*?-->', '', pagina, flags=re.S)
    vistas = [m.group(1) for m in re.finditer(r'<img\b[^>]*?\bsrc="([^"]+)"', texto)]
    vistas += [m.group(1) for m in re.finditer(r'\bdata-img="([^"]+)"', texto)]
    vistas = [html.unescape(v).strip() for v in vistas]
    return [v for v in dict.fromkeys(vistas)
            if (FOTO.search(v) or HEIC.search(v)) and not v.startswith(('http:', 'https:', '//', '/', 'media/', 'data:'))]


def en_disco(nombre):
    return os.path.join(RAIZ, *unquote(nombre).split('/'))


def ruta_mini(nombre):
    return os.path.join(MINI, *unquote(FOTO.sub('', nombre)).split('/')) + '.webp'


def huella(ruta):
    h = hashlib.sha1()
    with open(ruta, 'rb') as f:
        for bloque in iter(lambda: f.read(1 << 20), b''):
            h.update(bloque)
    return h.hexdigest()[:16]


def tiene_transparencia(im):
    return im.mode in ('RGBA', 'LA', 'PA') or (im.mode == 'P' and 'transparency' in im.info)


def perfil_de_color(im):
    """Perfil de color de la foto (por ejemplo, Display P3 del iPhone) para que los colores no cambien."""
    perfil = im.info.get('icc_profile') if im.mode in ('RGB', 'RGBA') else None
    return {'icc_profile': perfil} if perfil else {}


def achicar_si_pesa(ruta):
    """Achica en el mismo archivo una foto muy pesada. Devuelve (kb_antes, kb_despues) o None."""
    antes = os.path.getsize(ruta)
    with Image.open(ruta) as im:
        formato = im.format
        if antes <= LIMITE_KB * 1024 and max(im.size) <= LIMITE_LADO:
            return None
        # Endereza la foto según cómo se sacó; los datos de la cámara (incluida la ubicación GPS) no se guardan
        im = ImageOps.exif_transpose(im)
        im.thumbnail((LADO_MAX, LADO_MAX), Image.LANCZOS)
        perfil = perfil_de_color(im)
        tmp = ruta + '.tmp'
        if formato == 'PNG':
            im.save(tmp, 'PNG', optimize=True, **perfil)
        elif formato == 'WEBP':
            im.save(tmp, 'WEBP', quality=85, method=6, **perfil)
        else:  # JPEG (y fotos de iPhone que en realidad son MPO)
            if im.mode != 'RGB':
                im = im.convert('RGB')
            im.save(tmp, 'JPEG', quality=85, optimize=True, progressive=True, **perfil)
    despues = os.path.getsize(tmp)
    if despues >= antes:
        os.remove(tmp)
        return None
    os.replace(tmp, ruta)
    return antes // 1024, despues // 1024


def hacer_mini(origen, destino):
    with Image.open(origen) as im:
        im = ImageOps.exif_transpose(im)
        perfil = perfil_de_color(im)
        im = im.convert('RGBA' if tiene_transparencia(im) else 'RGB')
        if im.width > ANCHO_MINI:
            im = im.resize((ANCHO_MINI, round(im.height * ANCHO_MINI / im.width)), Image.LANCZOS)
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        im.save(destino, 'WEBP', quality=CALIDAD_MINI, method=6, **perfil)


def main():
    with open(INDEX, encoding='utf-8', newline='') as f:   # newline='': respeta los saltos de línea del archivo
        pagina = f.read()
    if not LISTA.search(pagina):
        sys.exit('No encontré la lista /*MINI*/ … /*FIN-MINI*/ en index.html; no cambié nada.')

    registro = {}
    if os.path.isfile(REGISTRO):
        with open(REGISTRO, encoding='utf-8') as f:
            registro = json.load(f)

    nuevo_registro, con_mini, usadas = {}, [], set()
    hechas, achicadas, faltan, heic, danadas = [], [], [], [], []
    for nombre in fotos_de_productos(pagina):
        if HEIC.search(nombre):
            heic.append(nombre)
            continue
        ruta = en_disco(nombre)
        if not os.path.isfile(ruta):
            faltan.append(nombre)
            continue
        mini = ruta_mini(nombre)
        clave = mini.lower()
        if clave in usadas:   # dos fotos con el mismo nombre y distinta extensión: solo la primera tiene versión liviana
            continue
        usadas.add(clave)

        anterior = registro.get(nombre, {})
        h = huella(ruta)
        try:
            if anterior.get('huella') != h:            # foto nueva o cambiada
                cambio = achicar_si_pesa(ruta)
                if cambio:
                    achicadas.append((nombre, *cambio))
                    h = huella(ruta)
            al_dia = anterior.get('huella') == h and (os.path.isfile(mini) or anterior.get('mini') is False)
            if not al_dia:
                hacer_mini(ruta, mini)
                hechas.append(nombre)
                # solo vale la pena si pesa al menos 20 % menos que la foto original
                if os.path.getsize(mini) > os.path.getsize(ruta) * 0.8:
                    os.remove(mini)
        except Exception as e:   # foto dañada o en un formato raro: se sigue con las demás
            danadas.append((nombre, e))
            if os.path.isfile(mini):
                os.remove(mini)
            continue
        tiene = os.path.isfile(mini)
        nuevo_registro[nombre] = {'huella': h, 'mini': tiene}
        if tiene:
            con_mini.append(nombre)

    # Borrar versiones livianas que ya no corresponden a ninguna foto
    esperadas = {os.path.normcase(ruta_mini(n)) for n in con_mini}
    borradas = 0
    for carpeta, subcarpetas, archivos in os.walk(MINI, topdown=False):
        for a in archivos:
            ruta = os.path.join(carpeta, a)
            if a.lower().endswith('.webp') and os.path.normcase(ruta) not in esperadas:
                os.remove(ruta)
                borradas += 1
        if carpeta != MINI and not os.listdir(carpeta):
            os.rmdir(carpeta)

    # Lista dentro de index.html (la usa la página para pedir la versión liviana)
    lista = json.dumps(con_mini, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')
    m = LISTA.search(pagina)
    nueva_pagina = pagina[:m.start(1)] + lista + pagina[m.end(1):]
    if nueva_pagina != pagina:
        with open(INDEX, 'w', encoding='utf-8', newline='') as f:
            f.write(nueva_pagina)

    os.makedirs(MINI, exist_ok=True)
    lineas = [f' {json.dumps(n, ensure_ascii=False)}: {json.dumps(d)}' for n, d in sorted(nuevo_registro.items())]
    texto = '{\n' + ',\n'.join(lineas) + '\n}\n'   # una línea por foto
    viejo = open(REGISTRO, encoding='utf-8').read() if os.path.isfile(REGISTRO) else ''
    if texto != viejo:
        with open(REGISTRO, 'w', encoding='utf-8', newline='\n') as f:
            f.write(texto)

    print(f'Fotos de productos: {len(nuevo_registro)} · con versión liviana: {len(con_mini)}')
    print(f'Versiones livianas nuevas o rehechas: {len(hechas)} · borradas: {borradas}')
    for n, a, d in achicadas:
        print(f'Foto muy pesada achicada: {n} ({a} KB -> {d} KB)')
    for n in faltan:
        print(f'AVISO: index.html usa la foto "{n}" pero no está subida (¿el nombre está bien escrito?)')
    for n in heic:
        print(f'AVISO: "{n}" es HEIC (formato del iPhone) y no se ve en Android ni en Windows: súbela como JPG')
    for n, e in danadas:
        print(f'AVISO: no pude abrir la foto "{n}" (¿está dañada?): {e}')


if __name__ == '__main__':
    main()
