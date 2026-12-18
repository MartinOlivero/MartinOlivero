# /// script
# requires-python = ">=3.10"
# dependencies = ["fonttools", "brotli"]
# ///
"""Genera las tarjetas SVG del perfil de GitHub y el README que las muestra.

Cómo funciona (analogía): es una imprenta. Cada mañana GitHub Actions corre este
script, que pide los números frescos a la API de GitHub (contribuciones, estrellas),
"imprime" cada tarjeta como un dibujo SVG animado en versión oscura y clara, y
arma el README que las pega en orden. Si la API falla, no imprime nada nuevo:
quedan las tarjetas de ayer (mejor viejas que rotas).

Uso local:   GITHUB_TOKEN=$(gh auth token) uv run generar.py
Autochequeo: uv run generar.py --autotest
"""
import base64, io, json, os, sys, urllib.request
from datetime import date, datetime, timezone
from html import escape
from pathlib import Path

USUARIO = "MartinOlivero"
AQUI = Path(__file__).parent
CARDS = AQUI / "cards"

# Los colores SIGNIFICAN (paleta de iamautom.com): cobre = lo que se construye,
# tinta = lo que se enseña, verde = lo gratis y abierto.
TEMAS = {
    "dark": dict(bg="#0A0908", panel="#13100E", linea="#2A2420", texto="#F5F2EC",
                 suave="#A39A8F", cobre="#C87F4A", tinta="#7295B8", verde="#22A957"),
    "light": dict(bg="#F5F2EC", panel="#FBF9F5", linea="#DCD2C4", texto="#1A1614",
                  suave="#6B6259", cobre="#A8622C", tinta="#3F6690", verde="#15803D"),
}

PLUGINS = [  # orden = importancia. Las descripciones son mías; estrellas y lenguaje vienen de la API.
    ("saas-builder", "22 skills para construir un SaaS completo y seguro con tu agente: auth, pagos, RLS y deploy, con notas de apps reales en producción."),
    ("proof-first", "No le creas al agente cuando dice \"listo\". Exige una prueba observable desde afuera, en una escala de 0 a 6."),
    ("saas-legal-docs", "Escribe y audita términos y privacidad leyendo el código real. Argentina, UE, EE.UU., Brasil y Reino Unido."),
    ("landing-moment", "Landings que no parecen plantilla: un momento propio, un piso de oficio y un detector de clichés."),
    ("faceless-agent", "De un guion y tu voz grabada a un documental cinematográfico y su short vertical."),
    ("command-center", "Panel de métricas de Instagram, Facebook, YouTube y TikTok que corre en tu máquina."),
    ("iamautom-whatsapp", "Tu bot de WhatsApp con IA, gratis, publicado en Cloudflare y guiado por Claude Code."),
    ("tapemaster", "Masterizado de audio nivel podcast, local y gratis: denoise neuronal, EQ y -14 LUFS."),
]

STACK = ["Claude Code", "TypeScript", "Python", "Next.js", "Postgres", "Supabase", "n8n",
         "WhatsApp Business API", "Vercel", "Cloudflare", "Remotion", "Docker"]

LINKS = [  # (archivo, url, etiqueta, texto, color)
    ("youtube", "https://www.youtube.com/@tincho.olivero", "youtube", "@tincho.olivero", "cobre"),
    ("web", "https://iamautom.com", "web", "iamautom.com", "tinta"),
    ("comunidad", "https://chat.whatsapp.com/I37ZO1n1s5fCGt1vy7o87u", "comunidad gratis", "WhatsApp", "verde"),
]

MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


# ───────────────────────── datos ─────────────────────────
def pedir_datos():
    """Una sola consulta GraphQL: calendario de contribuciones + repos públicos."""
    q = """query($u:String!){ user(login:$u){
      contributionsCollection{ contributionCalendar{ totalContributions
        weeks{ contributionDays{ contributionCount date } } } }
      repositories(ownerAffiliations:OWNER, privacy:PUBLIC, isFork:false, first:100){
        nodes{ name stargazerCount primaryLanguage{ name } } } } }"""
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": q, "variables": {"u": USUARIO}}).encode(),
        headers={"Authorization": f"bearer {os.environ['GITHUB_TOKEN']}", "User-Agent": "perfil-generador"},
    )
    d = json.load(urllib.request.urlopen(req, timeout=30))
    if "errors" in d:
        raise RuntimeError(d["errors"])
    u = d["data"]["user"]
    cal = u["contributionsCollection"]["contributionCalendar"]
    repos = {r["name"]: r for r in u["repositories"]["nodes"]}
    semanas = [(w["contributionDays"][0]["date"], sum(x["contributionCount"] for x in w["contributionDays"]))
               for w in cal["weeks"]]
    return dict(total=cal["totalContributions"], semanas=semanas, repos=repos,
                estrellas=sum(r["stargazerCount"] for r in repos.values()))


# ───────────────────────── fuentes ─────────────────────────
FUENTES = {"G": "Gloock-400", "M": "JetBrainsMono-500", "H": "HankenGrotesk-400"}


def fuente_css(clave, texto):
    """Incrusta la fuente recortada a los caracteres que usa la tarjeta.
    Sin esto el SVG pesaría ~100 KB por tarjeta; recortada pesa 3-10 KB."""
    from fontTools import subset
    from fontTools.ttLib import TTFont
    f = TTFont(AQUI / "fonts" / f"{FUENTES[clave]}.woff2")
    s = subset.Subsetter(subset.Options())
    s.populate(text=texto + " 0123456789")
    s.subset(f)
    f.flavor = "woff2"
    b = io.BytesIO(); f.save(b)
    return f"@font-face{{font-family:{clave};src:url(data:font/woff2;base64,{base64.b64encode(b.getvalue()).decode()})}}"


# ───────────────────────── piezas ─────────────────────────
def partir(texto, ancho):
    """Corta un párrafo en renglones de ~ancho caracteres (SVG no hace saltos solo)."""
    lineas, act = [], ""
    for p in texto.split():
        if act and len(act) + 1 + len(p) > ancho:
            lineas.append(act); act = p
        else:
            act = f"{act} {p}".strip()
    return lineas + [act] if act else lineas


def txt(x, y, s, fam, tam, color, extra=""):
    return f'<text x="{x}" y="{y}" font-family="{fam}" font-size="{tam}" fill="{color}" {extra}>{escape(s)}</text>'


def parrafo(x, y, texto, ancho, tam, color, interlinea=1.45, fam="H"):
    ls = partir(texto, ancho)
    spans = "".join(f'<tspan x="{x}" dy="{0 if i == 0 else tam * interlinea}">{escape(l)}</tspan>' for i, l in enumerate(ls))
    return f'<text x="{x}" y="{y}" font-family="{fam}" font-size="{tam}" fill="{color}">{spans}</text>'


def estrella(x, y, r, color):
    import math
    pts = " ".join(f"{x + (r if i % 2 == 0 else r * .45) * math.sin(i * math.pi / 5):.1f},"
                   f"{y - (r if i % 2 == 0 else r * .45) * math.cos(i * math.pi / 5):.1f}" for i in range(10))
    return f'<polygon points="{pts}" fill="{color}"/>'


def flecha(x, y, color, tam=1):
    return (f'<path d="M{x} {y}h{22 * tam}m-{8 * tam} -{8 * tam}l{8 * tam} {8 * tam}l-{8 * tam} {8 * tam}" '
            f'fill="none" stroke="{color}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>')


def odometro(x, y, numero, tam, color, demora=0.2, clase="od"):
    """Número que "rueda" como el cuentakilómetros de un auto hasta llegar al valor real.
    Cada dígito es una tira 0-9 (dos vueltas) que sube y se frena en su número."""
    ancho, alto = tam * 0.6, tam * 1.15
    out, css = [], []
    for i, d in enumerate(str(numero)):
        d = int(d); fin = -(10 + d) * alto
        tira = "".join(f'<tspan x="0" y="{(k + 1) * alto - tam * .22:.1f}">{k % 10}</tspan>' for k in range(20))
        cid = f"{clase}{i}"
        out.append(f'<svg x="{x + i * ancho:.1f}" y="{y - alto + tam * .22:.1f}" width="{ancho:.1f}" height="{alto:.1f}" overflow="hidden">'
                   f'<text class="{cid}" font-family="M" font-size="{tam}" fill="{color}">{tira}</text></svg>')
        css.append(f".{cid}{{transform:translateY({fin:.1f}px);animation:{cid} {1.6 + i * .25:.2f}s cubic-bezier(.2,.8,.2,1) {demora:.2f}s both}}"
                   f"@keyframes {cid}{{from{{transform:translateY(0)}}}}")
    return "".join(out), "".join(css)


def svg(ancho, alto, t, cuerpo, css, titulo, fuentes_txt):
    """Envuelve una tarjeta: fondo, fuentes incrustadas, animaciones y accesibilidad."""
    fuentes = "".join(fuente_css(k, v) for k, v in fuentes_txt.items() if v)
    base = (f".up{{animation:up .9s cubic-bezier(.2,.8,.2,1) both}}"
            f"@keyframes up{{from{{opacity:0;transform:translateY(14px)}}}}"
            f".fade{{animation:fade 1.2s ease both}}@keyframes fade{{from{{opacity:0}}}}"
            # Quien pidió "menos movimiento" en su sistema ve la tarjeta quieta y completa.
            f"@media (prefers-reduced-motion:reduce){{*{{animation:none!important}}}}")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{ancho}" height="{alto}" viewBox="0 0 {ancho} {alto}" role="img" aria-label="{escape(titulo)}">'
            f'<title>{escape(titulo)}</title><style>{fuentes}{base}{css}</style>'
            f'<rect x=".5" y=".5" width="{ancho - 1}" height="{alto - 1}" rx="18" fill="{t["panel"]}" stroke="{t["linea"]}"/>'
            f'{cuerpo}</svg>')


def d(seg):  # atajo: demora de animación
    return f'style="animation-delay:{seg:.2f}s"'


# ───────────────────────── tarjetas ─────────────────────────
def header(t):
    W, H = 1280, 520
    # Fondo: grilla de plano (tinta) que se desvanece hacia la izquierda.
    grilla = (f'<defs><pattern id="g" width="32" height="32" patternUnits="userSpaceOnUse"><path d="M32 0H0V32" fill="none" stroke="{t["tinta"]}" stroke-opacity=".16"/></pattern>'
              f'<linearGradient id="fg" x1="0" x2="1"><stop offset=".25" stop-color="#fff" stop-opacity="0"/><stop offset="1" stop-color="#fff"/></linearGradient>'
              f'<mask id="m"><rect width="{W}" height="{H}" fill="url(#fg)"/></mask>'
              f'<radialGradient id="halo"><stop offset="0" stop-color="{t["cobre"]}" stop-opacity=".35"/><stop offset="1" stop-color="{t["cobre"]}" stop-opacity="0"/></radialGradient></defs>'
              f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="18" fill="url(#g)" mask="url(#m)"/>')

    # El "momento propio": lo que construye, dibujado. Sistemas de una empresa
    # mandando datos a un agente de IA en el centro, que devuelve trabajo hecho.
    cx, cy = 960, 260
    nodos = [("WhatsApp", 760, 110, "verde"), ("CRM", 1170, 120, "tinta"), ("n8n", 1190, 330, "tinta"),
             ("Email", 1020, 455, "tinta"), ("Datos", 770, 410, "tinta")]
    red = [f'<circle cx="{cx}" cy="{cy}" r="150" fill="url(#halo)"/>',
           f'<circle cx="{cx}" cy="{cy}" r="118" fill="none" stroke="{t["cobre"]}" stroke-opacity=".35" stroke-dasharray="2 10" class="giro"/>']
    for i, (nombre, x, y, col) in enumerate(nodos):
        pid = f"p{i}"
        red.append(f'<path id="{pid}" d="M{x} {y} Q{(x + cx) / 2 + (40 if i % 2 else -40)} {(y + cy) / 2} {cx} {cy}" fill="none" stroke="{t[col]}" stroke-opacity=".3" stroke-width="1.5"/>')
        red.append(f'<path d="M{x} {y} Q{(x + cx) / 2 + (40 if i % 2 else -40)} {(y + cy) / 2} {cx} {cy}" fill="none" stroke="{t[col]}" stroke-width="1.5" stroke-dasharray="6 300" class="trazo" {d(.4 + i * .35)}/>')
        for k, sentido in enumerate(("0;1", "1;0")):  # ida (datos) y vuelta (trabajo hecho)
            c = t[col] if k == 0 else t["cobre"]
            b = i * .5 + k * 1.3
            red.append(f'<circle r="4" fill="{c}" opacity="0"><set attributeName="opacity" to="1" begin="{b:.1f}s"/><animateMotion dur="{2.6 + i * .3:.1f}s" begin="{b:.1f}s" repeatCount="indefinite" keyPoints="{sentido}" keyTimes="0;1" calcMode="linear"><mpath href="#{pid}"/></animateMotion></circle>')
        red.append(f'<g class="up" {d(.3 + i * .12)}><rect x="{x - 52}" y="{y - 19}" width="104" height="38" rx="19" fill="{t["bg"]}" stroke="{t[col]}"/>'
                   f'<circle cx="{x - 34}" cy="{y}" r="4" fill="{t[col]}" class="late" {d(i * .4)}/>'
                   + txt(x - 22, y + 5, nombre, "M", 14, t["texto"]) + "</g>")
    red.append(f'<circle cx="{cx}" cy="{cy}" r="56" fill="{t["bg"]}" stroke="{t["cobre"]}" stroke-width="2"/>'
               f'<circle cx="{cx}" cy="{cy}" r="56" fill="none" stroke="{t["cobre"]}" class="onda"/>'
               + txt(cx, cy + 14, "IA", "G", 42, t["cobre"], 'text-anchor="middle"'))

    nombre = (txt(72, 112, "$ whoami", "M", 18, t["suave"], 'class="fade"')
              + f'<rect x="166" y="96" width="10" height="20" fill="{t["cobre"]}" class="cursor"/>'
              + f'<g class="up" {d(.15)}>' + txt(68, 225, "Martín", "G", 108, t["texto"]) + "</g>"
              + f'<g class="up" {d(.3)}>' + txt(68, 330, "Olivero", "G", 108, t["texto"]) + "</g>"
              + f'<rect x="72" y="356" width="300" height="4" rx="2" fill="{t["cobre"]}" class="raya" {d(.7)}/>'
              + f'<g class="up" {d(.9)}>' + txt(72, 410, "Consultor de IA. Construyo agentes", "H", 27, t["texto"])
              + txt(72, 446, "y automatizaciones que trabajan solos.", "H", 27, t["texto"]) + "</g>"
              + f'<g class="fade" {d(1.3)}>' + txt(72, 486, "Buenos Aires  ·  20+ años en IT y seguridad  ·  hoy, IA aplicada", "M", 15, t["suave"]) + "</g>")
    css = (".giro{transform-origin:960px 260px;animation:giro 40s linear infinite}@keyframes giro{to{transform:rotate(360deg)}}"
           ".onda{transform-origin:960px 260px;animation:onda 2.4s ease-out infinite}@keyframes onda{from{transform:scale(1);opacity:.9}to{transform:scale(1.9);opacity:0}}"
           ".trazo{animation:trazo 3s linear infinite}@keyframes trazo{from{stroke-dashoffset:306}to{stroke-dashoffset:0}}"
           ".cursor{animation:cur 1s steps(2) infinite}@keyframes cur{50%{opacity:0}}"
           ".late{animation:late 2s ease-in-out infinite}@keyframes late{50%{opacity:.2}}"
           ".raya{transform-origin:72px 0;animation:raya 1s cubic-bezier(.2,.8,.2,1) both}@keyframes raya{from{transform:scaleX(0)}}")
    usados = dict(G="MartínOliveroIA", M="$ whoami Buenos Aires · 20+ años en IT y seguridad hoy, IA aplicada WhatsAppCRMn8nEmailDatos",
                  H="Consultor de IA. Construyo agentes y automatizaciones que trabajan solos.")
    return svg(W, H, t, grilla + "".join(red) + nombre, css, "Martín Olivero: consultor de IA. Construyo agentes y automatizaciones que trabajan solos.", usados)


def about(t):
    W, H = 1280, 330
    cols = [("01 · agencia", "Construyo", "cobre", "Agentes de IA, automatizaciones y software a medida para empresas que quieren que la IA trabaje de verdad."),
            ("02 · canal", "Enseño", "tinta", "Tutoriales de IA y automatización en YouTube, en español y sin humo."),
            ("03 · open source", "Libero", "verde", "Lo que aprendo en el camino, como plugins open source para Claude Code.")]
    cuerpo = ""
    for i, (et, titulo, col, texto) in enumerate(cols):
        x = 64 + i * 400
        if i:
            cuerpo += f'<line x1="{x - 36}" y1="60" x2="{x - 36}" y2="270" stroke="{t["linea"]}"/>'
        cuerpo += (f'<g class="up" {d(.15 + i * .2)}>'
                   + f'<rect x="{x}" y="58" width="36" height="4" rx="2" fill="{t[col]}"/>'
                   + txt(x, 96, et, "M", 15, t["suave"]) + txt(x, 160, titulo, "G", 58, t[col])
                   + parrafo(x, 204, texto, 36, 19, t["texto"]) + "</g>")
    usados = dict(G="ConstruyoEnseñoLibero", M="".join(c[0] for c in cols), H="".join(c[3] for c in cols))
    return svg(W, H, t, cuerpo, "", "Construyo agentes para empresas, enseño en YouTube y libero plugins open source.", usados)


def stats(t, datos):
    W, H = 1280, 400
    num, css1 = odometro(64, 210, datos["total"], 120, t["texto"], .2, "oa")
    est, css2 = odometro(64, 330, datos["estrellas"], 48, t["cobre"], .6, "ob")
    pub = len([p for p, _ in PLUGINS if p in datos["repos"]])
    plg, css3 = odometro(300, 330, pub, 48, t["verde"], .8, "oc")
    cuerpo = (txt(64, 72, "último año", "M", 15, t["suave"]) + num
              + txt(64, 250, "contribuciones en GitHub", "H", 20, t["suave"])
              + f'<line x1="64" y1="276" x2="500" y2="276" stroke="{t["linea"]}"/>'
              + est + estrella(64 + len(str(datos["estrellas"])) * 29 + 22, 312, 12, t["cobre"])
              + txt(64, 362, "estrellas", "H", 18, t["suave"]) + plg + txt(300, 362, "plugins publicados", "H", 18, t["suave"]))
    # Una barra por semana: crecen en orden, como si el año se escribiera de nuevo.
    sem = datos["semanas"][-52:]
    tope = max(1, max(v for _, v in sem))
    x0, base, alto_max, paso = 600, 330, 230, 12
    cuerpo += txt(x0, 72, "semana a semana", "M", 15, t["suave"])
    mes_ant, ult = None, -9
    for i, (fecha, v) in enumerate(sem):
        h = max(3, v / tope * alto_max)
        op = .35 + .65 * (v / tope)
        cuerpo += (f'<rect x="{x0 + i * paso}" y="{base - h:.1f}" width="8" height="{h:.1f}" rx="2" fill="{t["cobre"]}" '
                   f'fill-opacity="{op:.2f}" class="barra" style="transform-origin:0 {base}px;animation-delay:{.3 + i * .03:.2f}s"/>')
        m = int(fecha[5:7])
        if m != mes_ant:
            if i - ult >= 3 and i < 50:  # sin esto "dic" y "ene" se pisan
                cuerpo += txt(x0 + i * paso, base + 28, MESES[m - 1], "M", 13, t["suave"])
                ult = i
            mes_ant = m
    cuerpo += f'<line x1="{x0}" y1="{base + .5}" x2="{x0 + 52 * paso}" y2="{base + .5}" stroke="{t["linea"]}"/>'
    css = css1 + css2 + css3 + ".barra{animation:barra .8s cubic-bezier(.2,.8,.2,1) both}@keyframes barra{from{transform:scaleY(0)}}"
    usados = dict(M="último año semana a semana" + "".join(MESES), H="contribuciones en GitHub estrellas plugins publicados")
    return svg(W, H, t, cuerpo, css, f'{datos["total"]} contribuciones en el último año, {datos["estrellas"]} estrellas, {pub} plugins publicados.', usados)


def stack(t):
    W, H = 1280, 96
    fila = "".join(f'<tspan fill="{t["texto"]}">{escape(s)}</tspan><tspan fill="{t["cobre"]}">   ·   </tspan>' for s in STACK)
    # La fila va dos veces seguidas y se corre la mitad: así la cinta no tiene costura.
    cuerpo = (f'<defs><clipPath id="c"><rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="18"/></clipPath>'
              f'<linearGradient id="bord" x1="0" x2="1"><stop offset="0" stop-color="{t["panel"]}"/><stop offset=".08" stop-color="{t["panel"]}" stop-opacity="0"/>'
              f'<stop offset=".92" stop-color="{t["panel"]}" stop-opacity="0"/><stop offset="1" stop-color="{t["panel"]}"/></linearGradient></defs>'
              f'<g clip-path="url(#c)"><g class="cinta"><text x="40" y="58" font-family="M" font-size="22">{fila}{fila}</text></g></g>'
              f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="18" fill="url(#bord)"/>')
    largo = sum(len(s) + 7 for s in STACK) * 22 * .6
    css = f".cinta{{animation:cinta 45s linear infinite}}@keyframes cinta{{to{{transform:translateX(-{largo:.0f}px)}}}}"
    return svg(W, H, t, cuerpo, css, "Con qué trabajo: " + ", ".join(STACK), dict(M="".join(STACK) + "·"))


def titulo_open(t):
    W, H = 1280, 150
    cuerpo = (f'<g class="up">' + txt(64, 92, "Plugins para Claude Code", "G", 56, t["texto"]) + "</g>"
              + f'<g class="fade" {d(.4)}>' + txt(64, 124, f"{len(PLUGINS)} proyectos open source  ·  lo que uso con clientes, liberado", "M", 16, t["suave"]) + "</g>"
              + f'<rect x="1100" y="62" width="116" height="40" rx="20" fill="none" stroke="{t["verde"]}"/>'
              + f'<circle cx="1122" cy="82" r="5" fill="{t["verde"]}" class="late"/>' + txt(1136, 88, "gratis", "M", 16, t["verde"]))
    usados = dict(G="Plugins para Claude Code", M=f"{len(PLUGINS)} proyectos open source · lo que uso con clientes, liberado gratis")
    return svg(W, H, t, cuerpo, ".late{animation:late 2s ease-in-out infinite}@keyframes late{50%{opacity:.2}}",
               "Plugins para Claude Code", usados)


def plugin(t, i, nombre, desc, repo):
    W, H = 630, 250
    col = "cobre" if i == 0 else "tinta"
    estrellas = repo["stargazerCount"] if repo else 0
    leng = (repo or {}).get("primaryLanguage") or {}
    leng = leng.get("name", "")
    cuerpo = (f'<defs><linearGradient id="brillo" x1="0" x2="1"><stop offset="0" stop-color="{t[col]}" stop-opacity="0"/>'
              f'<stop offset=".5" stop-color="{t[col]}"/><stop offset="1" stop-color="{t[col]}" stop-opacity="0"/></linearGradient>'
              f'<clipPath id="c"><rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="18"/></clipPath></defs>'
              # Un brillo recorre el borde de arriba cada tanto: la tarjeta "respira".
              f'<g clip-path="url(#c)"><rect x="-200" y="0" width="200" height="3" fill="url(#brillo)" class="brillo" {d(i * .7)}/></g>'
              f'<rect x="1" y="40" width="4" height="56" fill="{t[col]}" class="raya"/>'
              + f'<g class="up" {d(.1)}>' + txt(40, 62, f"{i + 1:02d}", "M", 15, t[col])
              + txt(40, 112, nombre, "G", 40, t["texto"]) + "</g>"
              + f'<g class="up" {d(.25)}>' + parrafo(40, 152, desc, 56, 17, t["suave"]) + "</g>"
              + f'<line x1="40" y1="206" x2="{W - 40}" y2="206" stroke="{t["linea"]}"/>'
              + estrella(50, 228, 9, t["cobre"]) + txt(66, 234, str(estrellas), "M", 15, t["texto"])
              + (f'<circle cx="{120}" cy="228" r="5" fill="{t["tinta"]}"/>' + txt(132, 234, leng, "M", 15, t["suave"]) if leng else "")
              + txt(W - 72, 234, "ver repo", "M", 15, t[col], 'text-anchor="end"') + flecha(W - 62, 229, t[col], .7))
    css = (".brillo{animation:brillo 6s ease-in-out infinite}@keyframes brillo{0%,60%{transform:translateX(0)}100%{transform:translateX(1030px)}}"
           ".raya{transform-origin:0 40px;animation:raya .9s cubic-bezier(.2,.8,.2,1) both}@keyframes raya{from{transform:scaleY(0)}}")
    usados = dict(G=nombre, H=desc, M=f"{i + 1:02d}{estrellas}{leng}ver repo")
    return svg(W, H, t, cuerpo, css, f"{nombre}: {desc}", usados)


def link(t, i, etiqueta, texto, col):
    W, H = 410, 130
    cuerpo = (f'<g class="up" {d(i * .15)}>' + txt(36, 52, etiqueta, "M", 14, t["suave"])
              + txt(36, 96, texto, "G", 30, t[col]) + "</g>"
              + f'<g class="empuje">' + flecha(W - 70, 78, t[col], 1.1) + "</g>")
    css = ".empuje{animation:emp 2.2s ease-in-out infinite}@keyframes emp{50%{transform:translateX(6px)}}"
    return svg(W, H, t, cuerpo, css, f"{etiqueta}: {texto}", dict(M=etiqueta, G=texto))


def footer(t, hoy):
    W, H = 1280, 90
    s = f"$ última actualización: {hoy}  ·  este perfil se genera solo, todos los días"
    cuerpo = txt(64, 53, s, "M", 15, t["suave"]) + f'<rect x="{64 + len(s) * 9 + 8}" y="40" width="9" height="17" fill="{t["cobre"]}" class="cursor"/>'
    return svg(W, H, t, cuerpo, ".cursor{animation:cur 1s steps(2) infinite}@keyframes cur{50%{opacity:0}}", s, dict(M=s))


# ───────────────────────── README ─────────────────────────
def pic(nombre, alt, ancho="100%"):
    return (f'<picture><source media="(prefers-color-scheme: dark)" srcset="cards/{nombre}-dark.svg">'
            f'<source media="(prefers-color-scheme: light)" srcset="cards/{nombre}-light.svg">'
            f'<img src="cards/{nombre}-dark.svg" alt="{escape(alt)}" width="{ancho}"></picture>')


def readme():
    filas = []
    for k in range(0, len(PLUGINS), 2):
        par = PLUGINS[k:k + 2]
        filas.append("<p>" + "\n".join(f'<a href="https://github.com/{USUARIO}/{n}">{pic(f"plugin-{k + j + 1}", f"{n}: {desc}", "49%")}</a>'
                                        for j, (n, desc) in enumerate(par)) + "</p>")
    links = "<p>" + "\n".join(f'<a href="{url}">{pic(f"link-{a}", f"{e}: {tx}", "32%")}</a>' for a, url, e, tx, _ in LINKS) + "</p>"
    return "\n".join([
        "<!-- Este archivo lo genera generar.py todos los días. Los cambios se hacen ahí, no acá. -->",
        f'<p align="center">{pic("header", "Martín Olivero: consultor de IA. Construyo agentes y automatizaciones que trabajan solos.")}</p>',
        f'<p align="center">{pic("about", "Construyo, enseño y libero")}</p>',
        f'<p align="center">{pic("stats", "Números del último año")}</p>',
        f'<p align="center">{pic("stack", "Con qué trabajo: " + ", ".join(STACK))}</p>',
        f'<p align="center">{pic("open", "Plugins para Claude Code")}</p>',
        *filas, links,
        f'<p align="center">{pic("footer", "Este perfil se genera solo")}</p>', "",
    ])


def generar(datos):
    hoy = datetime.now(timezone.utc).strftime("%d/%m/%Y")
    CARDS.mkdir(exist_ok=True)
    for modo, t in TEMAS.items():
        piezas = {"header": header(t), "about": about(t), "stats": stats(t, datos), "stack": stack(t),
                  "open": titulo_open(t), "footer": footer(t, hoy)}
        for i, (n, desc) in enumerate(PLUGINS):
            piezas[f"plugin-{i + 1}"] = plugin(t, i, n, desc, datos["repos"].get(n))
        for i, (a, _, e, tx, col) in enumerate(LINKS):
            piezas[f"link-{a}"] = link(t, i, e, tx, col)
        for n, s in piezas.items():
            (CARDS / f"{n}-{modo}.svg").write_text(s, encoding="utf-8")
    (AQUI / "README.md").write_text(readme(), encoding="utf-8")


def autotest():
    assert partir("uno dos tres cuatro", 8) == ["uno dos", "tres", "cuatro"]
    falsos = dict(total=2034, estrellas=19, repos={"saas-builder": {"stargazerCount": 17, "primaryLanguage": {"name": "Python"}}},
                  semanas=[(f"2026-{(i // 4) % 12 + 1:02d}-01", i % 9) for i in range(53)])
    import xml.dom.minidom
    for t in TEMAS.values():
        for s in (header(t), stats(t, falsos), plugin(t, 0, "saas-builder", "x", falsos["repos"]["saas-builder"]), plugin(t, 1, "otro", "y", None)):
            xml.dom.minidom.parseString(s)  # explota si el SVG está mal formado
    assert 'translateY(-1932.0px)' in odometro(0, 0, 4, 120, "#fff")[1]  # (10+4) dígitos × 138 px de alto (1,15 × 120)
    print("autotest OK")


if __name__ == "__main__":
    if "--autotest" in sys.argv:
        autotest(); sys.exit()
    try:
        datos = pedir_datos()
    except Exception as e:  # sin datos frescos no se pisa nada: quedan las tarjetas de ayer
        print(f"No pude leer la API de GitHub, dejo las tarjetas como estaban: {e}", file=sys.stderr)
        sys.exit(0)
    generar(datos)
    print(f"Listo: {datos['total']} contribuciones, {datos['estrellas']} estrellas")
