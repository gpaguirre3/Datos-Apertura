"""Divide un PDF en partes de dos hojas y nombra cada parte con el número de juicio de su primera hoja.

Si la hoja es escaneada (sin texto), el número se lee con OCR (Tesseract).
"""
import argparse
import csv
import re
import sys
from pathlib import Path

try:
    import pymupdf as fitz
except ImportError:
    import fitz

HOJAS_POR_PARTE = 2
OCR_IDIOMA = "spa"
OCR_DPI = 300
SIN_TEXTO = 20  # menos caracteres que esto: la hoja es una imagen escaneada

# Lo que va tras «procedimiento coactivo No.», «juicio No.», «proceso N°»...: así sirve para
# JC-PIC-010533-2025 o 17230-2023-01234. «Oficio No.» no está en la lista a propósito.
CON_ETIQUETA = re.compile(
    r"(?:juicio|proceso|procedimiento(?:\s+coactivo)?|causa|expediente)"
    r"\s*(?:n[°ºo]\.?|n[uú]mero|no\.)?\s*[:.]?\s*"
    r"([A-Z0-9][A-Z0-9\-\u2013\u2014._]{6,}[A-Z0-9])",
    re.IGNORECASE)
# Formato de la Función Judicial sin etiqueta delante
JUDICIAL = re.compile(r"(?<![\dA-Za-z])(\d{5})[-\s]?(\d{4})[-\s]?(\d{5})([A-Z]?)(?![\dA-Za-z])")

# Lo que el OCR suele confundir dentro de una cifra
CONFUSIONES = str.maketrans({"O": "0", "o": "0", "D": "0", "Q": "0", "I": "1", "l": "1", "|": "1"})


def _limpiar(numero):
    """Mayúsculas y, en los tramos que son números, las letras que el OCR tomó por cifras."""
    # El OCR lee a veces un guion como punto, guion largo o bajo: JC-PIC-010533.2025
    numero = re.sub(r"[\u2013\u2014._]", "-", numero)
    tramos = []
    for tramo in numero.upper().split("-"):
        cifras = sum(c.isdigit() for c in tramo)
        tramos.append(tramo.translate(CONFUSIONES) if cifras >= len(tramo) / 2 else tramo)
    return "-".join(t for t in tramos if t)


def buscar_numero(texto):
    """Número de juicio del texto de una hoja, o None si no hay ninguno."""
    for m in CON_ETIQUETA.finditer(texto):
        numero = _limpiar(m.group(1))
        if any(c.isdigit() for c in numero) and ("-" in numero or sum(c.isdigit() for c in numero) >= 10):
            judicial = JUDICIAL.fullmatch(numero)
            if judicial and 1990 <= int(judicial.group(2)) <= 2100:
                return f"{judicial.group(1)}-{judicial.group(2)}-{judicial.group(3)}{judicial.group(4)}"
            return numero
    for m in JUDICIAL.finditer(texto):
        if 1990 <= int(m.group(2)) <= 2100:  # el año en medio: así no se confunde con otros números
            return f"{m.group(1)}-{m.group(2)}-{m.group(3)}{m.group(4)}"
    return None


def _ocr(pagina):
    # get_textpage_ocr y no pdfocr_tobytes: este segundo deja un texto que luego no se puede extraer
    hoja = pagina.get_textpage_ocr(language=OCR_IDIOMA, dpi=OCR_DPI, full=True, tessdata=fitz.get_tessdata())
    return pagina.get_text(textpage=hoja)


def leer_numero(pagina, ocr=True):
    """(número o motivo de que no haya, True si se leyó con OCR)."""
    texto = pagina.get_text()
    if len(texto.strip()) >= SIN_TEXTO:
        return buscar_numero(texto) or "no encontrado", False
    if not ocr:
        return "escaneada: se leerá con OCR", False
    try:
        numero = buscar_numero(_ocr(pagina))
    except Exception as e:
        return f"no se pudo usar el OCR ({str(e).splitlines()[0]})", True
    return numero or "no encontrado con OCR", True


def abrir(contenido):
    doc = fitz.open(stream=contenido, filetype="pdf")
    if doc.needs_pass:
        doc.close()
        raise ValueError("el PDF tiene contraseña")
    if len(doc) == 0:
        doc.close()
        raise ValueError("el PDF no tiene hojas")
    return doc


def _rangos(total):
    for n, desde in enumerate(range(0, total, HOJAS_POR_PARTE), 1):
        hasta = min(desde + HOJAS_POR_PARTE, total) - 1
        yield n, desde, hasta, f"{desde + 1}-{hasta + 1}" if hasta > desde else f"{desde + 1}"


def leer_partes(archivo):
    """Para la vista previa: sin OCR, que con muchas hojas escaneadas la dejaría esperando."""
    with abrir(archivo.read()) as doc:
        return [(f"Parte {n}", hojas, leer_numero(doc[desde], ocr=False)[0])
                for n, desde, _, hojas in _rangos(len(doc))]


def _es_numero(valor):
    return bool(re.fullmatch(r"[\dA-Z][\dA-Z-]*", valor))


def _nombre(numero, n, hojas, usados):
    base = numero if _es_numero(numero) else f"sin_numero_parte_{n}_hojas_{hojas.replace('-', 'a')}"
    final, k = f"{base}.pdf", 2
    while final.lower() in usados:  # el mismo número en dos partes: no se pisan
        final, k = f"{base}_{k}.pdf", k + 1
    usados.add(final.lower())
    return final


def procesar(partes, salida, al_avanzar=None, cancelado=None, contenido=None, nombre_excel=None):
    salida = Path(salida)
    salida.mkdir(parents=True, exist_ok=True)
    usados = set()

    with abrir(contenido) as doc, open(salida / "resultado.csv", "w", newline="", encoding="utf-8-sig") as f:
        log = csv.writer(f)
        log.writerow(["parte", "hojas", "numero_juicio", "leido_con_ocr", "archivo", "estado", "detalle"])
        for n, desde, hasta, hojas in _rangos(len(doc)):
            numero, con_ocr, archivo = "", False, ""
            if cancelado and cancelado():
                estado, detalle = "CANCELADO", "cancelado por el usuario"
            else:
                if al_avanzar and not doc[desde].get_text().strip():
                    al_avanzar(f"Parte {n} ({hojas})", "EN PROCESO", "leyendo la hoja escaneada con OCR…", clave=n)
                numero, con_ocr = leer_numero(doc[desde])
                archivo = _nombre(numero, n, hojas, usados)
                with fitz.open() as trozo:
                    trozo.insert_pdf(doc, from_page=desde, to_page=hasta)
                    trozo.save(salida / archivo, garbage=3, deflate=True)
                if not _es_numero(numero):
                    # Se guarda igual, pero se marca para que alguien lo renombre a mano
                    estado, detalle = "INCOMPLETO", f"{archivo}: sin número de juicio ({numero}), renómbralo a mano"
                else:
                    estado = "OK"
                    detalle = f"{archivo}: hojas {hojas}" + (" · leído con OCR, compruébalo" if con_ocr else "")
            log.writerow([f"Parte {n}", hojas, numero, "si" if con_ocr else "no", archivo, estado, detalle])
            if al_avanzar:
                al_avanzar(f"Parte {n} ({hojas})", estado, detalle, clave=n)
    return salida / "resultado.csv"


def main():
    ap = argparse.ArgumentParser(description="Divide un PDF de dos en dos hojas y nombra cada parte "
                                             "con el número de juicio de su primera hoja")
    ap.add_argument("pdf", help="Archivo .pdf")
    ap.add_argument("--salida", default="juicios", help="Carpeta donde guardar las partes")
    args = ap.parse_args()

    contenido = Path(args.pdf).read_bytes()
    with abrir(contenido) as doc:
        partes = len(doc)
    if not partes:
        sys.exit("El PDF no tiene hojas.")
    print(f"Listo. Resumen en {procesar([], args.salida, contenido=contenido)}")


if __name__ == "__main__":
    main()
